from __future__ import annotations

import base64
import binascii
import logging
import sys
from concurrent.futures import CancelledError, Future
from dataclasses import replace
from functools import lru_cache
from html import escape
from math import cos, pi, sin
from pathlib import Path
from threading import Timer
from typing import Any

from ..action import Action
from ..action_registry import register_action
from ..contracts import ActionDependencies, ChannelMixState, ChannelState, WaveLinkPort
from ..mirabox_sdk import (
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    DidReceiveSettingsEvent,
    KeyDownEvent,
    PropertyInspectorDidAppearEvent,
    SendToPluginEvent,
    TouchTapEvent,
    WillAppearEvent,
    WillDisappearEvent,
)
from .channel_control_models import (
    ALL_MIX_ID,
    CHANNEL_CONTROL_SETTINGS_CODEC,
    CHANNELS_MESSAGE_CODEC,
    GET_CHANNELS_REQUEST_CODEC,
    ChannelControlSettings,
    ChannelControlStyle,
    ChannelControlType,
    ChannelOption,
    ChannelsMessage,
    MixOption,
)

logger = logging.getLogger(__name__)

_MAX_CHANNEL_IMAGE_BYTES = 512 * 1024
_VOLUME_PREVIEW_SECONDS = 2.0
_UNMUTED_BORDER = "#7A7D82"
_MUTED_BORDER = "#FF3C4E"
_CONTROL_BADGES = {
    ChannelControlType.MUTE: ("MUTE", "#59616E"),
    ChannelControlType.SET: ("SET", "#087DEA"),
    ChannelControlType.ADJUST: ("ADJ", "#7A5AF8"),
}
_MIX_ICON_FILES = {
    "mixes": "mixes.svg",
    "all": "all.svg",
    "crown": "crown.svg",
    "face-satisfied": "facesatisfied.svg",
    "game": "game.svg",
    "group": "group.svg",
    "headphones": "headphones.svg",
    "heart": "heart.svg",
    "lens": "lens.svg",
    "logo-obs": "logoobs.svg",
    "logo-tiktok": "logotiktok.svg",
    "logo-twitch": "logotwitch.svg",
    "logo-youtube": "logoyoutube.svg",
    "person": "person.svg",
    "podcast": "podcast.svg",
    "number1": "square1.svg",
    "number2": "square2.svg",
    "number3": "square3.svg",
    "number4": "square4.svg",
    "number5": "square5.svg",
    "star": "star.svg",
    "stream": "stream.svg",
}


def _plugin_bundle_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3] / "com.nekit678.wave-link.sdPlugin"


@lru_cache(maxsize=len(_MIX_ICON_FILES) * 12)
def _mix_icon_svg_at(
    image_name: str,
    color: str,
    x: float,
    y: float,
    size: float,
) -> str | None:
    filename = _MIX_ICON_FILES.get(image_name)
    if filename is None:
        return None

    try:
        svg = (_plugin_bundle_directory() / "assets" / "mix-icons" / filename).read_text(
            encoding="utf-8"
        )
    except OSError:
        logger.warning("Wave Link mix icon asset is missing: %s", filename)
        return None

    svg = svg.replace('fill="white"', f'fill="{color}"')
    root_end = svg.find(">")
    body_end = svg.rfind("</svg>")
    view_box_start = svg.find('viewBox="', 0, root_end) + len('viewBox="')
    view_box_end = svg.find('"', view_box_start, root_end)
    if root_end < 0 or body_end < root_end or view_box_start < len('viewBox="') or view_box_end < 0:
        logger.warning("Wave Link mix icon asset is invalid: %s", filename)
        return None

    view_box = escape(svg[view_box_start:view_box_end], quote=True)
    body = svg[root_end + 1 : body_end].strip()
    try:
        min_x, min_y, width, height = (float(value) for value in view_box.split())
    except ValueError:
        logger.warning("Wave Link mix icon viewBox is invalid: %s", filename)
        return None
    if width <= 0 or height <= 0:
        logger.warning("Wave Link mix icon viewBox is invalid: %s", filename)
        return None

    scale = min(size / width, size / height)
    translate_x = x + (size - width * scale) / 2 - min_x * scale
    translate_y = y + (size - height * scale) / 2 - min_y * scale
    return (
        f'  <g transform="translate({translate_x:g} {translate_y:g}) scale({scale:g})">\n'
        f"{body}\n"
        "  </g>\n"
    )


def _mix_icon_svg(image_name: str, color: str) -> str | None:
    return _mix_icon_svg_at(image_name, color, 21, 85, 28)


def _resolved_mix_icon_name(
    image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
) -> str | None:
    if isinstance(image_name, str) and image_name in _MIX_ICON_FILES:
        return image_name

    identity = f"{mix_id or ''} {mix_name or ''}".casefold()
    if "stream" in identity:
        return "stream"
    if "monitor" in identity or "local" in identity or "headphone" in identity:
        return "headphones"
    return None


def _image_media_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    return None


def _image_data_uri(image: str | None) -> str | None:
    if not isinstance(image, str) or not image.strip():
        return None

    encoded = image.strip()
    if encoded.startswith("data:"):
        try:
            header, encoded = encoded.split(",", 1)
        except ValueError:
            return None
        if not header.lower().endswith(";base64"):
            return None

    encoded = "".join(encoded.split())
    if len(encoded) > (_MAX_CHANNEL_IMAGE_BYTES * 4 // 3) + 4:
        return None

    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not decoded or len(decoded) > _MAX_CHANNEL_IMAGE_BYTES:
        return None

    media_type = _image_media_type(decoded)
    if media_type is None:
        return None
    return f"data:{media_type};base64,{encoded}"


def _render_channel_mix_image(
    channel_image: str | None,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    is_muted: bool,
    percentage_text: str | None = None,
    control_type: ChannelControlType = ChannelControlType.MUTE,
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <path d="M42 43H54L70 30V76L54 63H42V43Z" fill="#E8EAED"/>\n'
            '  <path d="M79 42C87 50 87 59 79 67" stroke="#E8EAED"'
            ' stroke-width="5" stroke-linecap="round"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="37" y="20" width="54" height="54"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    badge_label, badge_color = _CONTROL_BADGES[control_type]
    control_badge = (
        f'  <g data-control-type="{control_type.value}">\n'
        '    <rect x="73" y="14" width="43" height="19" rx="9.5"'
        f' fill="{badge_color}" stroke="#111318" stroke-width="2"/>\n'
        '    <text x="94.5" y="27" fill="#FFFFFF" font-family="Arial, sans-serif"'
        f' font-size="9" font-weight="700" text-anchor="middle">{badge_label}</text>\n'
        "  </g>\n"
    )

    border = _MUTED_BORDER if is_muted else _UNMUTED_BORDER
    detail_color = _MUTED_BORDER if is_muted else "#C7C9CC"
    icon_name = _resolved_mix_icon_name(mix_image_name, mix_id, mix_name)
    mix_icon = _mix_icon_svg(icon_name, detail_color) if icon_name else None
    mix_image_uri = _image_data_uri(mix_image) if mix_icon is None else None
    if mix_icon is None:
        if mix_image_uri is None:
            mix_icon = (
                f'  <path d="M22 101V97C22 89 28 84 35 84C42 84 48 89 48 97V101"'
                f' stroke="{detail_color}" stroke-width="4" stroke-linecap="round"/>\n'
                f'  <path d="M22 98V108M48 98V108" stroke="{detail_color}"'
                ' stroke-width="5" stroke-linecap="round"/>\n'
            )
        else:
            mix_icon = (
                f'  <image xlink:href="{escape(mix_image_uri, quote=True)}"'
                ' x="21" y="85" width="28" height="28"'
                ' preserveAspectRatio="xMidYMid meet"/>\n'
            )

    if percentage_text is None:
        percentage_text = f"{int(max(0.0, min(1.0, level)) * 100 + 0.5)}%"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="128" height="128"'
        ' viewBox="0 0 128 128" fill="none">\n'
        '  <rect x="5" y="5" width="118" height="118" rx="12"'
        f' fill="#111318" fill-opacity="0.35" stroke="{border}"'
        ' stroke-width="8"/>\n'
        f"{channel_icon}{control_badge}{mix_icon}"
        f'  <text x="106" y="107" fill="{detail_color}" font-family="Arial, sans-serif"'
        f' font-size="20" font-weight="700" text-anchor="end">'
        f"{escape(percentage_text)}</text>\n"
        "</svg>\n"
    )
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


def _render_encoder_image(
    channel_image: str | None,
    channel_name: str,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <rect x="9" y="7" width="32" height="32" rx="5" fill="#D83A9D"/>\n'
            '  <path d="M22 29V17.5L33 15.5V26" stroke="#17191D"'
            ' stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>\n'
            '  <circle cx="19.5" cy="30" r="3.6" fill="#17191D"/>\n'
            '  <circle cx="30.5" cy="27" r="3.6" fill="#17191D"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="9" y="7" width="32" height="32" rx="5"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    volume_value = max(0.0, min(1.0, level)) * 100
    clamped_scale = max(0.0, min(1.0, scale_value))
    scale_percentage = clamped_scale * 100
    scale_color = "#3CB85B" if scale_kind == "meter" else "#F4F5F6"
    scale_attribute = (
        'data-level-meter="true"' if scale_kind == "meter" else 'data-volume-slider="true"'
    )
    scale_opacity = "0.38" if is_muted else "1"
    border = "#D94B5F" if is_muted else "#53565B"
    title = channel_name if len(channel_name) <= 16 else f"{channel_name[:15]}…"

    detail_color = "#D94B5F" if is_muted else "#D9DADD"
    icon_name = _resolved_mix_icon_name(mix_image_name, mix_id, mix_name)
    mix_icon = (
        _mix_icon_svg_at(icon_name, detail_color, 161, 8, 30) if icon_name is not None else None
    )
    mix_image_uri = _image_data_uri(mix_image) if mix_icon is None else None
    if mix_icon is None and mix_image_uri is not None:
        mix_icon = (
            f'  <image xlink:href="{escape(mix_image_uri, quote=True)}"'
            ' x="161" y="8" width="30" height="30"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )
    if mix_icon is None:
        mix_icon = _mix_icon_svg_at("mixes", detail_color, 161, 8, 30) or ""

    dial_center_x = 79.5
    dial_center_y = 105.0
    tick_paths: list[str] = []
    for index in range(7):
        angle = (210 + index * 20) * pi / 180
        inner_radius = 49 if index in {0, 3, 6} else 52
        outer_radius = 57
        tick_paths.append(
            '  <path d="M'
            f"{dial_center_x + inner_radius * cos(angle):g} "
            f"{dial_center_y + inner_radius * sin(angle):g}L"
            f"{dial_center_x + outer_radius * cos(angle):g} "
            f"{dial_center_y + outer_radius * sin(angle):g}"
            '" stroke="#FFFFFF" stroke-opacity="0.28" stroke-width="2"'
            ' stroke-linecap="round"/>\n'
        )

    needle_angle = (210 + 120 * volume_value / 100) * pi / 180
    needle_x = dial_center_x + 34 * cos(needle_angle)
    needle_y = dial_center_y + 34 * sin(needle_angle)
    arc_path = "M32.7346 78A54 54 0 0 1 126.265 78"
    arc_length = 36 * pi
    visible_arc_length = arc_length * clamped_scale

    mute_slash = (
        '  <path d="M162 9L190 37" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100"'
        ' viewBox="0 0 200 100" fill="none">\n'
        "  <defs>\n"
        '    <linearGradient id="cardFill" x1="200" y1="50" x2="0" y2="50"'
        ' gradientUnits="userSpaceOnUse">\n'
        '      <stop stop-color="#383838"/>\n'
        '      <stop offset="1" stop-color="#292929"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="dialFill" x1="79.5" y1="65" x2="79.5" y2="105"'
        ' gradientUnits="userSpaceOnUse">\n'
        '      <stop stop-color="#FFFFFF" stop-opacity="0.12"/>\n'
        '      <stop offset="1" stop-color="#FFFFFF" stop-opacity="0.02"/>\n'
        "    </linearGradient>\n"
        '    <clipPath id="titleClip"><rect x="47" y="6" width="108" height="35"/></clipPath>\n'
        "  </defs>\n"
        f'  <rect x="0.75" y="0.75" width="198.5" height="98.5" rx="14"'
        f' fill="url(#cardFill)" stroke="{border}" stroke-width="1.5"/>\n'
        '  <path d="M14 1.5H186C193 1.5 198.5 7 198.5 14" stroke="#FFFFFF"'
        ' stroke-opacity="0.09" stroke-width="1.5" stroke-linecap="round"/>\n'
        f"{channel_icon}"
        f'  <text x="48" y="30" fill="#F4F5F6" font-family="Arial, sans-serif"'
        f' font-size="18" font-weight="700" clip-path="url(#titleClip)">{escape(title)}</text>\n'
        f"{mix_icon}{mute_slash}{''.join(tick_paths)}"
        f'  <circle cx="{dial_center_x:g}" cy="{dial_center_y:g}" r="42.9"'
        ' fill="url(#dialFill)" stroke="#050505" stroke-opacity="0.55" stroke-width="4"/>\n'
        f'  <path d="{arc_path}" stroke="#050607" stroke-opacity="0.58"'
        ' stroke-width="4.4" stroke-linecap="round" fill="none"/>\n'
        f'  <path {scale_attribute} data-scale-kind="{scale_kind}"'
        f' data-scale-value="{scale_percentage:g}" d="{arc_path}"'
        f' stroke="{scale_color}" stroke-width="4.4" stroke-linecap="round"'
        f' stroke-dasharray="{visible_arc_length:g} {arc_length:g}"'
        f' opacity="{scale_opacity}" fill="none"/>\n'
        f'  <path d="M{dial_center_x:g} {dial_center_y:g}L{needle_x:g} {needle_y:g}"'
        ' stroke="#A9ADB2" stroke-width="2.3" stroke-linecap="round"/>\n'
        f'  <text x="185" y="71" fill="#F4F5F6" font-family="Arial, sans-serif"'
        f' font-size="31" font-weight="700" text-anchor="end">{int(volume_value + 0.5)}</text>\n'
        '  <text x="185" y="91" fill="#D9DADD" font-family="Arial, sans-serif"'
        ' font-size="17" font-weight="700" text-anchor="end">%</text>\n'
        "</svg>\n"
    )
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


def _render_touchbar_image(
    channel_image: str | None,
    channel_name: str,
    mix_image: str | None,
    mix_image_name: str | None,
    mix_id: str | None,
    mix_name: str | None,
    level: float,
    level_meter: float,
    is_muted: bool,
    style: ChannelControlStyle,
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <rect x="9" y="8" width="32" height="32" rx="5" fill="#D83A9D"/>\n'
            '  <path d="M21 32V19L34 17V29" stroke="#17191D" stroke-width="2.5"'
            ' stroke-linecap="round" stroke-linejoin="round"/>\n'
            '  <circle cx="18" cy="33" r="4" fill="#17191D"/>\n'
            '  <circle cx="31" cy="30" r="4" fill="#17191D"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="9" y="8" width="32" height="32" rx="5"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    detail_color = "#D94B5F" if is_muted else "#D9DADD"
    icon_name = _resolved_mix_icon_name(mix_image_name, mix_id, mix_name)
    mix_icon = (
        _mix_icon_svg_at(icon_name, detail_color, 166, 8, 25) if icon_name is not None else None
    )
    mix_image_uri = _image_data_uri(mix_image) if mix_icon is None else None
    if mix_icon is None and mix_image_uri is not None:
        mix_icon = (
            f'  <image xlink:href="{escape(mix_image_uri, quote=True)}"'
            ' x="166" y="8" width="25" height="25"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )
    if mix_icon is None:
        mix_icon = _mix_icon_svg_at("mixes", detail_color, 166, 8, 25) or ""

    volume_value = max(0.0, min(1.0, level))
    meter_value = max(0.0, min(1.0, level_meter))
    track_x = 12.0
    track_width = 124.0
    if style is ChannelControlStyle.LEVEL_METER:
        scale_mode = "meter"
        scale_label = "LEVEL"
    elif style is ChannelControlStyle.VOLUME_SLIDER:
        scale_mode = "volume"
        scale_label = "VOLUME"
    else:
        scale_mode = "combined"
        scale_label = "LEVEL · VOLUME"

    active_opacity = "0.38" if is_muted else "1"
    meter_bar = ""
    volume_bar = ""
    volume_marker = ""
    if scale_mode in {"meter", "combined"}:
        meter_bar = (
            f'  <rect data-level-meter="true" data-scale-value="{meter_value * 100:g}"'
            f' x="{track_x:g}" y="58" width="{track_width * meter_value:g}" height="8"'
            f' rx="4" fill="#3CB85B" opacity="{active_opacity}"/>\n'
        )
    if scale_mode == "volume":
        volume_bar = (
            f'  <rect data-volume-slider="true" data-scale-value="{volume_value * 100:g}"'
            f' x="{track_x:g}" y="58" width="{track_width * volume_value:g}" height="8"'
            f' rx="4" fill="#F4F5F6" opacity="{active_opacity}"/>\n'
        )
    elif scale_mode == "combined":
        marker_x = track_x + (track_width - 4) * volume_value
        volume_marker = (
            f'  <rect data-volume-marker="true" data-volume-value="{volume_value * 100:g}"'
            f' x="{marker_x:g}" y="53" width="4" height="18" rx="2"'
            f' fill="#F4F5F6" stroke="#202226" stroke-width="1" opacity="{active_opacity}"/>\n'
        )

    border = "#D94B5F" if is_muted else "#53565B"
    title = channel_name if len(channel_name) <= 13 else f"{channel_name[:12]}…"
    subtitle = mix_name or "Mix unavailable"
    subtitle = subtitle if len(subtitle) <= 17 else f"{subtitle[:16]}…"
    mute_badge = (
        '  <g data-muted="true">\n'
        '    <text x="136" y="50" fill="#FF8E9A" font-family="Arial, sans-serif"'
        ' font-size="8" font-weight="700" text-anchor="end">MUTED</text>\n'
        "  </g>\n"
        if is_muted
        else ""
    )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100"'
        f' viewBox="0 0 200 100" fill="none" data-touchbar="true"'
        f' data-scale-mode="{scale_mode}">\n'
        "  <defs>\n"
        '    <linearGradient id="touchbarFill" x1="200" y1="50" x2="0" y2="50"'
        ' gradientUnits="userSpaceOnUse">\n'
        '      <stop stop-color="#383838"/>\n'
        '      <stop offset="1" stop-color="#292929"/>\n'
        "    </linearGradient>\n"
        '    <clipPath id="touchbarTitleClip">'
        '<rect x="47" y="7" width="112" height="34"/></clipPath>\n'
        '    <clipPath id="touchbarMixClip">'
        '<rect x="12" y="74" width="124" height="20"/></clipPath>\n'
        "  </defs>\n"
        f'  <rect x="0.75" y="0.75" width="198.5" height="98.5" rx="12"'
        f' fill="url(#touchbarFill)" stroke="{border}" stroke-width="1.5"/>\n'
        '  <path d="M13 1.5H187C193.5 1.5 198.5 6.5 198.5 13" stroke="#FFFFFF"'
        ' stroke-opacity="0.09" stroke-width="1.5" stroke-linecap="round"/>\n'
        f"{channel_icon}"
        f'  <text x="47" y="31" fill="#F4F5F6" font-family="Arial, sans-serif"'
        ' font-size="19" font-weight="700" clip-path="url(#touchbarTitleClip)">'
        f"{escape(title)}</text>\n"
        f"{mix_icon}"
        f'  <text x="12" y="89" fill="{detail_color}" font-family="Arial, sans-serif"'
        ' font-size="11" font-weight="600" clip-path="url(#touchbarMixClip)">'
        f"{escape(subtitle)}</text>\n"
        f'  <text x="{track_x:g}" y="50" fill="#BFC2C6" font-family="Arial, sans-serif"'
        f' font-size="8" font-weight="700" letter-spacing="0.7">{scale_label}</text>\n'
        f'  <rect x="{track_x:g}" y="58" width="{track_width:g}" height="8" rx="4"'
        ' fill="#090A0C" fill-opacity="0.65"/>\n'
        f"{meter_bar}{volume_bar}{volume_marker}{mute_badge}"
        f'  <text x="190" y="80" fill="#F4F5F6" font-family="Arial, sans-serif"'
        ' font-size="31" font-weight="700" text-anchor="end">'
        f"{int(volume_value * 100 + 0.5)}</text>\n"
        '  <text x="191" y="94" fill="#D9DADD" font-family="Arial, sans-serif"'
        ' font-size="13" font-weight="700" text-anchor="end">%</text>\n'
        "</svg>\n"
    )
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


@register_action("com.nekit678.wave-link.channel-control")
class ChannelControlAction(Action[ChannelControlSettings, ActionDependencies]):
    """Control and display one Wave Link channel's state within a mix."""

    settings_codec = CHANNEL_CONTROL_SETTINGS_CODEC

    def __init__(
        self,
        action: str,
        context: str,
        settings: ChannelControlSettings,
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._wave_link_service = dependencies.wave_link
        self._wave_link: WaveLinkPort | None = None
        self._controller = Controller.KEYPAD
        self._controller_override: Controller | None = None
        self._meter_channel_id: str | None = None
        self._meter_mix_id: str | None = None
        self._level_meter = 0.0
        self._volume_preview_active = False
        self._volume_preview_generation = 0
        self._volume_preview_timer: Timer | None = None
        self._last_display_feedback: tuple[object, ...] | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        self._controller_override = None
        self._update_controller(self._controller_from_event(event.controller, event.coordinates))
        self._wave_link = self._wave_link_service
        self._wave_link.add_channel_listener(self._on_channels_changed)
        if self._uses_level_meter:
            self._wave_link.add_channel_meter_listener(self._on_channel_meter_changed)
        self._apply_channels(self._wave_link.channels)
        self._watch(self._wave_link.refresh_channels(), "refresh Wave Link channels")

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        self._cancel_volume_preview()
        wave_link = self._wave_link
        if wave_link is not None:
            self._wave_link = None
            wave_link.remove_channel_listener(self._on_channels_changed)
            if self._uses_level_meter:
                wave_link.remove_channel_meter_listener(self._on_channel_meter_changed)

    def on_key_down(self, event: KeyDownEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        if self._uses_level_meter:
            self._toggle_mute()
            return
        if self.settings.control_type is ChannelControlType.SET:
            self._set_level()
        elif self.settings.control_type is ChannelControlType.ADJUST:
            self._adjust_level()
        else:
            self._toggle_mute()

    def on_dial_down(self, event: DialDownEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        self._toggle_mute()

    def on_touch_tap(self, event: TouchTapEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        self._toggle_mute()

    def on_dial_rotate(self, event: DialRotateEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        if event.ticks == 0:
            return
        self._show_volume_preview()
        step = max(0.01, min(0.05, abs(self.settings.adjustment)))
        self._adjust_level(max(-1.0, min(1.0, step * event.ticks)))

    def on_did_receive_settings(self, event: DidReceiveSettingsEvent) -> None:
        if event.controller is not None:
            self._update_controller(
                self._controller_from_event(event.controller, event.coordinates)
            )
        wave_link = self._wave_link
        if wave_link is None:
            return
        self._cancel_volume_preview()
        self._apply_channels(wave_link.channels)
        self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")

    def on_property_inspector_did_appear(
        self,
        _event: PropertyInspectorDidAppearEvent,
    ) -> None:
        self._send_channels_to_property_inspector()

    def on_send_to_plugin(self, event: SendToPluginEvent) -> None:
        if event.message.name != "getChannels":
            return
        request = event.decode_message(GET_CHANNELS_REQUEST_CODEC)
        controller_changed = (
            request.controller is not None
            and not (
                request.controller is Controller.KEYPAD
                and self._controller is Controller.SECONDARY_SCREEN
            )
            and self._update_controller(
                request.controller,
                authoritative=True,
            )
        )
        wave_link = self._wave_link
        if controller_changed and wave_link is not None:
            self._apply_channels(wave_link.channels)
        else:
            self._send_channels_to_property_inspector()
        if wave_link is not None:
            self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")

    def _toggle_mute(self) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, channel, channel_mix = selection
        if channel_mix is None:
            self._watch(
                wave_link.toggle_channel_mute(channel.id),
                "toggle channel mute",
            )
            return
        self._watch(
            wave_link.toggle_channel_mix_mute(channel.id, channel_mix.id),
            "toggle channel mix mute",
        )

    def _set_level(self) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, channel, channel_mix = selection
        if channel_mix is None:
            self._watch(
                wave_link.set_channel_level(
                    channel.id,
                    self.settings.set_level,
                    self.settings.fade_seconds,
                ),
                "set channel level",
            )
            return
        self._watch(
            wave_link.set_channel_mix_level(
                channel.id,
                channel_mix.id,
                self.settings.set_level,
                self.settings.fade_seconds,
            ),
            "set channel mix level",
        )

    def _adjust_level(self, adjustment: float | None = None) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, channel, channel_mix = selection
        amount = self.settings.adjustment if adjustment is None else adjustment
        if channel_mix is None:
            self._watch(
                wave_link.adjust_channel_level(
                    channel.id,
                    amount,
                ),
                "adjust channel level",
            )
            return
        self._watch(
            wave_link.adjust_channel_mix_level(
                channel.id,
                channel_mix.id,
                amount,
            ),
            "adjust channel mix level",
        )

    def _operation_selection(
        self,
    ) -> tuple[WaveLinkPort, ChannelState, ChannelMixState | None] | None:
        wave_link = self._wave_link
        if wave_link is None:
            self.show_alert()
            return None

        channel, channel_mix = self._resolve_selection(wave_link.channels)
        if channel is None or (channel_mix is None and self.settings.mix_id != ALL_MIX_ID):
            self.show_alert()
            self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")
            return None
        return wave_link, channel, channel_mix

    def _on_channels_changed(self, channels: tuple[ChannelState, ...]) -> None:
        if self._wave_link is None:
            return
        self._apply_channels(channels)

    def _on_channel_meter_changed(
        self,
        channel_id: str,
        mix_id: str | None,
        level: float,
    ) -> None:
        if (
            self._wave_link is None
            or channel_id != self._meter_channel_id
            or mix_id != self._meter_mix_id
        ):
            return
        self._level_meter = max(0.0, min(1.0, level))
        channel, channel_mix = self._resolve_selection(self._wave_link.channels)
        self._set_display_feedback(channel, channel_mix)

    def _apply_channels(self, channels: tuple[ChannelState, ...]) -> None:
        channel, channel_mix = self._resolve_selection(channels)
        if channel is None:
            self._meter_channel_id = None
            self._meter_mix_id = None
            self._level_meter = 0.0
            self.set_title("")
            self.set_state(1)
            self._set_key_image(
                _render_channel_mix_image(
                    None,
                    None,
                    None,
                    None,
                    None,
                    0.0,
                    True,
                    self._configured_percentage_text(),
                    self.settings.control_type,
                )
            )
            self._set_display_feedback(None, None)
            self._send_channels_to_property_inspector(channels)
            return

        meter_mix_id = (
            channel_mix.id
            if self.settings.mix_id != ALL_MIX_ID and channel_mix is not None
            else None
        )
        if (channel.id, meter_mix_id) != (self._meter_channel_id, self._meter_mix_id):
            self._meter_channel_id = channel.id
            self._meter_mix_id = meter_mix_id
            self._level_meter = 0.0

        self.set_title("")
        if self.settings.mix_id == ALL_MIX_ID:
            self.set_state(int(channel.is_muted))
            self._set_key_image(
                _render_channel_mix_image(
                    channel.image,
                    None,
                    ALL_MIX_ID,
                    ALL_MIX_ID,
                    "All",
                    channel.level,
                    channel.is_muted,
                    self._configured_percentage_text(),
                    self.settings.control_type,
                )
            )
        elif channel_mix is None:
            self.set_state(1)
            self._set_key_image(
                _render_channel_mix_image(
                    channel.image,
                    None,
                    None,
                    None,
                    None,
                    0.0,
                    True,
                    self._configured_percentage_text(),
                    self.settings.control_type,
                )
            )
        else:
            self.set_state(int(channel_mix.is_muted))
            self._set_key_image(
                _render_channel_mix_image(
                    channel.image,
                    channel_mix.image,
                    channel_mix.image_name,
                    channel_mix.id,
                    channel_mix.name,
                    channel_mix.level,
                    channel_mix.is_muted,
                    self._configured_percentage_text(),
                    self.settings.control_type,
                )
            )
        self._set_display_feedback(channel, channel_mix)
        self._send_channels_to_property_inspector(channels)

    def _configured_percentage_text(self) -> str | None:
        if self.settings.control_type is ChannelControlType.SET:
            return f"{self.settings.set_level * 100:g}%"
        if (
            self.settings.control_type is ChannelControlType.ADJUST
            and self.settings.style is ChannelControlStyle.STATIC
        ):
            return f"{self.settings.adjustment * 100:g}%"
        return None

    def _resolve_selection(
        self,
        channels: tuple[ChannelState, ...],
    ) -> tuple[ChannelState | None, ChannelMixState | None]:
        if not channels:
            return None, None

        channel_id = self.settings.channel_id
        channel = next(
            (item for item in channels if item.id == channel_id),
            channels[0],
        )
        mix_id = self.settings.mix_id
        if mix_id == ALL_MIX_ID:
            channel_mix = None
            selected_mix_id = ALL_MIX_ID
        else:
            channel_mix = next(
                (item for item in channel.mixes if item.id == mix_id),
                channel.mixes[0] if channel.mixes else None,
            )
            selected_mix_id = channel_mix.id if channel_mix is not None else None

        settings = replace(
            self.settings,
            channel_id=channel.id,
            mix_id=selected_mix_id,
        )
        if settings != self.settings:
            self.set_settings(settings)
        return channel, channel_mix

    def _set_key_image(self, image: str) -> None:
        if self._controller is Controller.KEYPAD:
            self.set_image(image)

    def _update_controller(
        self,
        controller: Controller,
        *,
        authoritative: bool = False,
    ) -> bool:
        if authoritative:
            self._controller_override = controller
        elif self._controller_override is not None:
            controller = self._controller_override
        if controller is self._controller:
            return False

        used_level_meter = self._uses_level_meter
        self._controller = controller
        uses_level_meter = self._uses_level_meter
        self._last_display_feedback = None

        wave_link = self._wave_link
        if wave_link is not None:
            if uses_level_meter and not used_level_meter:
                wave_link.add_channel_meter_listener(self._on_channel_meter_changed)
            elif used_level_meter and not uses_level_meter:
                wave_link.remove_channel_meter_listener(self._on_channel_meter_changed)
        return True

    @staticmethod
    def _controller_from_event(
        controller: Controller,
        coordinates: Coordinates,
    ) -> Controller:
        if controller is Controller.KEYPAD and coordinates.column == -1 and coordinates.row == -1:
            return Controller.SECONDARY_SCREEN
        return controller

    def _apply_event_controller(
        self,
        controller: Controller | None,
        coordinates: Coordinates,
    ) -> None:
        if controller is None:
            return
        resolved_controller = self._controller_from_event(controller, coordinates)
        if not self._update_controller(resolved_controller):
            return
        wave_link = self._wave_link
        if wave_link is not None:
            self._apply_channels(wave_link.channels)

    @property
    def _is_encoder(self) -> bool:
        return self._controller in {Controller.KNOB, Controller.ENCODER}

    @property
    def _is_touchbar(self) -> bool:
        return self._controller is Controller.SECONDARY_SCREEN

    @property
    def _uses_level_meter(self) -> bool:
        return self._is_encoder or self._is_touchbar

    def _show_volume_preview(self) -> None:
        if self.settings.style in {
            ChannelControlStyle.LEVEL_METER,
            ChannelControlStyle.VOLUME_SLIDER,
        }:
            return

        self._volume_preview_generation += 1
        generation = self._volume_preview_generation
        timer = self._volume_preview_timer
        if timer is not None:
            timer.cancel()

        self._volume_preview_active = True
        timer = Timer(
            _VOLUME_PREVIEW_SECONDS,
            self._finish_volume_preview,
            args=(generation,),
        )
        timer.daemon = True
        self._volume_preview_timer = timer

        wave_link = self._wave_link
        if wave_link is not None:
            channel, channel_mix = self._resolve_selection(wave_link.channels)
            self._set_display_feedback(channel, channel_mix)
        timer.start()

    def _finish_volume_preview(self, generation: int | None = None) -> None:
        if generation is not None and generation != self._volume_preview_generation:
            return

        timer = self._volume_preview_timer
        self._volume_preview_timer = None
        if generation is None and timer is not None:
            timer.cancel()
        if not self._volume_preview_active:
            return

        self._volume_preview_active = False
        wave_link = self._wave_link
        if wave_link is not None:
            channel, channel_mix = self._resolve_selection(wave_link.channels)
            self._set_display_feedback(channel, channel_mix)

    def _cancel_volume_preview(self) -> None:
        self._volume_preview_generation += 1
        timer = self._volume_preview_timer
        self._volume_preview_timer = None
        if timer is not None:
            timer.cancel()
        self._volume_preview_active = False

    def _encoder_scale_kind(self) -> str:
        if self.settings.style is ChannelControlStyle.LEVEL_METER:
            return "meter"
        if self.settings.style is ChannelControlStyle.VOLUME_SLIDER:
            return "volume"
        return "volume" if self._volume_preview_active else "meter"

    def _set_display_feedback(
        self,
        channel: ChannelState | None,
        channel_mix: ChannelMixState | None,
    ) -> None:
        if not self._uses_level_meter:
            return
        if channel is None:
            name = "Wave Link"
            image = None
            mix_image = None
            mix_image_name = None
            mix_id = None
            mix_name = None
            level = 0.0
            is_muted = True
        elif self.settings.mix_id == ALL_MIX_ID:
            name = channel.name
            image = channel.image
            mix_image = None
            mix_image_name = ALL_MIX_ID
            mix_id = ALL_MIX_ID
            mix_name = "All"
            level = channel.level
            is_muted = channel.is_muted
        elif channel_mix is None:
            name = channel.name
            image = channel.image
            mix_image = None
            mix_image_name = None
            mix_id = None
            mix_name = None
            level = 0.0
            is_muted = True
        else:
            name = channel.name
            image = channel.image
            mix_image = channel_mix.image
            mix_image_name = channel_mix.image_name
            mix_id = channel_mix.id
            mix_name = channel_mix.name
            level = channel_mix.level
            is_muted = channel_mix.is_muted

        common_feedback_key = (
            image,
            name,
            mix_image,
            mix_image_name,
            mix_id,
            mix_name,
            round(level, 2),
            is_muted,
        )

        if self._is_encoder:
            scale_kind = self._encoder_scale_kind()
            scale_value = level if scale_kind == "volume" else self._level_meter
            feedback_key = (
                *common_feedback_key,
                scale_kind,
                round(scale_value, 2),
            )
            image_data = _render_encoder_image(
                image,
                name,
                mix_image,
                mix_image_name,
                mix_id,
                mix_name,
                level,
                scale_value,
                scale_kind,
                is_muted,
            )
        else:
            feedback_key = (
                *common_feedback_key,
                round(self._level_meter, 2),
                self.settings.style,
            )
            image_data = _render_touchbar_image(
                image,
                name,
                mix_image,
                mix_image_name,
                mix_id,
                mix_name,
                level,
                self._level_meter,
                is_muted,
                self.settings.style,
            )

        if feedback_key == self._last_display_feedback:
            return
        self._last_display_feedback = feedback_key
        self.set_image(image_data)

    def _send_channels_to_property_inspector(
        self,
        channels: tuple[ChannelState, ...] | None = None,
    ) -> None:
        if channels is None:
            wave_link = self._wave_link
            channels = wave_link.channels if wave_link is not None else ()
        self.send_typed_to_property_inspector(
            ChannelsMessage(
                channels=tuple(
                    ChannelOption(
                        id=channel.id,
                        name=channel.name,
                        mixes=(
                            MixOption(id=ALL_MIX_ID, name="All"),
                            *(
                                MixOption(id=channel_mix.id, name=channel_mix.name)
                                for channel_mix in channel.mixes
                            ),
                        ),
                    )
                    for channel in channels
                ),
                selected_channel_id=self.settings.channel_id or "",
                selected_mix_id=self.settings.mix_id or "",
            ),
            CHANNELS_MESSAGE_CODEC,
        )

    def _watch(self, future: Future[Any], operation: str) -> None:
        def completed(result: Future[Any]) -> None:
            try:
                result.result()
            except CancelledError:
                return
            except Exception as exc:
                logger.warning("Failed to %s: %s", operation, exc)
                self.show_alert()

        future.add_done_callback(completed)
