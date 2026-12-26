"""Render Stream Dock key and display SVGs using bundled icons and validated rasters."""

from __future__ import annotations

import base64
import binascii
import logging
import re
import sys
from functools import lru_cache
from html import escape
from math import cos, isfinite, pi, sin
from pathlib import Path

from ..domain.models import ALL_MIX_ID, LevelControlType
from .feedback import DisplayFeedback, KeyFeedback, LevelDisplayTarget, MixIcon

logger = logging.getLogger(__name__)

_MAX_IMAGE_BYTES = 512 * 1024
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_UNMUTED_BORDER = "#7A7D82"
_MUTED_BORDER = "#FF3C4E"
_CONTROL_BADGES = {
    LevelControlType.MUTE: ("MUTE", "#59616E"),
    LevelControlType.SET: ("SET", "#087DEA"),
    LevelControlType.ADJUST: ("ADJ", "#7A5AF8"),
}
_MIX_ICON_FILES = {
    "mixes": "mixes.svg",
    ALL_MIX_ID: "all.svg",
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
def mix_icon_svg_at(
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
    except (OSError, UnicodeError):
        logger.warning("Wave Link mix icon asset is unreadable: %s", filename)
        return None

    svg = svg.replace('fill="white"', f'fill="{escape(color)}"')
    root_end = svg.find(">")
    body_end = svg.rfind("</svg>")
    view_box_start = svg.find('viewBox="', 0, root_end) + len('viewBox="')
    view_box_end = svg.find('"', view_box_start, root_end)
    if root_end < 0 or body_end < root_end or view_box_start < len('viewBox="') or view_box_end < 0:
        logger.warning("Wave Link mix icon asset is invalid: %s", filename)
        return None

    view_box = svg[view_box_start:view_box_end]
    body = svg[root_end + 1 : body_end].strip()
    try:
        min_x, min_y, width, height = (float(value) for value in view_box.split())
    except ValueError:
        logger.warning("Wave Link mix icon viewBox is invalid: %s", filename)
        return None
    if not all(isfinite(n) for n in (min_x, min_y, width, height)) or width <= 0 or height <= 0:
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


def resolved_mix_icon_name(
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


def image_data_uri(image: str | None) -> str | None:
    if not isinstance(image, str):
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
    if len(encoded) > (_MAX_IMAGE_BYTES * 4 // 3) + 4:
        return None

    try:
        decoded = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not decoded or len(decoded) > _MAX_IMAGE_BYTES:
        return None

    media_type = _image_media_type(decoded)
    if media_type is None:
        return None
    return f"data:{media_type};base64,{encoded}"


def _speaker_icon_svg(x: float, y: float, size: float, color: str) -> str:
    scale = size / 32
    return (
        f'  <g transform="translate({x:g} {y:g}) scale({scale:g})"'
        f' fill="none" data-output-icon="speaker">\n'
        f'    <path d="M2 11H9L18 4V28L9 21H2V11Z" fill="{color}"/>\n'
        f'    <path d="M22 11C27 15 27 18 22 22" stroke="{color}" stroke-width="3"'
        ' stroke-linecap="round"/>\n'
        "  </g>\n"
    )


def _raster_image(
    image: str | None, x: float, y: float, size: float, *, rounded: bool = False
) -> str | None:
    uri = image_data_uri(image)
    if uri is None:
        return None
    radius = ' rx="5"' if rounded else ""
    return (
        f'  <image xlink:href="{escape(uri)}" x="{x:g}" y="{y:g}"'
        f' width="{size:g}" height="{size:g}"{radius}'
        ' preserveAspectRatio="xMidYMid meet"/>\n'
    )


def _mix_image(mix: MixIcon | None, color: str, x: float, y: float, size: float) -> str | None:
    if mix is None:
        return None
    name = resolved_mix_icon_name(mix.image_name, mix.id, mix.name)
    icon = mix_icon_svg_at(name, color, x, y, size) if name else None
    return icon or _raster_image(mix.image, x, y, size)


def _master_mix_icon(mix: MixIcon | None, x: float, y: float, size: float) -> str:
    color = "#F4F5F6"
    icon = _mix_image(mix, color, x, y, size)
    if icon:
        return icon
    fallback = mix_icon_svg_at("headphones", color, x, y, size)
    if fallback is not None:
        return fallback
    return (
        f'  <path d="M{x + size * 0.15:g} {y + size * 0.58:g}V{y + size * 0.45:g}'
        f" A{size * 0.35:g} {size * 0.35:g} 0 0 1 {x + size * 0.85:g} {y + size * 0.45:g}"
        f' V{y + size * 0.58:g}" stroke="{color}" stroke-width="4"'
        ' stroke-linecap="round" fill="none"/>\n'
    )


def _key_icons(target: LevelDisplayTarget) -> tuple[str, str]:
    if target.kind == "output":
        return _speaker_icon_svg(39, 25, 50, "#F4F5F6"), ""
    if target.kind == "mix":
        return _master_mix_icon(target.mix_icon, 42, 24, 44), ""

    channel = _raster_image(target.channel_image, 37, 20, 54) or (
        '  <path d="M42 43H54L70 30V76L54 63H42V43Z" fill="#E8EAED"/>\n'
        '  <path d="M79 42C87 50 87 59 79 67" stroke="#E8EAED"'
        ' stroke-width="5" stroke-linecap="round"/>\n'
    )
    color = _MUTED_BORDER if target.is_muted else "#C7C9CC"
    mix = _mix_image(target.mix_icon, color, 21, 85, 28) or (
        '  <path d="M22 101V97C22 89 28 84 35 84C42 84 48 89 48 97V101"'
        f' stroke="{color}" stroke-width="4" stroke-linecap="round"/>\n'
        f'  <path d="M22 98V108M48 98V108" stroke="{color}"'
        ' stroke-width="5" stroke-linecap="round"/>\n'
    )
    return channel, mix


def _display_icons(target: LevelDisplayTarget) -> tuple[str, str]:
    if target.kind == "output":
        return _speaker_icon_svg(9, 7, 32, "#F4F5F6"), ""
    if target.kind == "mix":
        return _master_mix_icon(target.mix_icon, 9, 7, 32), ""

    channel = _raster_image(target.channel_image, 9, 7, 32, rounded=True) or (
        '  <rect x="9" y="7" width="32" height="32" rx="5" fill="#D83A9D"/>\n'
        '  <path d="M22 29V17.5L33 15.5V26" stroke="#17191D"'
        ' stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>\n'
        '  <circle cx="19.5" cy="30" r="3.6" fill="#17191D"/>\n'
        '  <circle cx="30.5" cy="27" r="3.6" fill="#17191D"/>\n'
    )
    color = "#D94B5F" if target.is_muted else "#D9DADD"
    mix = _mix_image(target.mix_icon, color, 161, 8, 30)
    return channel, mix or mix_icon_svg_at("mixes", color, 161, 8, 30) or ""


def _unavailable_attribute(target: LevelDisplayTarget) -> str:
    if target.unavailable is None:
        return ""
    return f' data-{target.unavailable}-unavailable="true"'


def render_key_image(feedback: KeyFeedback) -> str:
    """Return a base64-encoded 128 × 128 SVG data URI."""
    target = feedback.target
    primary_icon, secondary_icon = _key_icons(target)
    if target.unavailable is not None:
        primary_icon = (
            f'  <g transform="translate(19.2 4) scale(0.7)">{primary_icon}</g>\n'
            "  <g>\n"
            '    <rect x="14" y="60" width="100" height="20" rx="5" fill="#FFC24B"/>\n'
            '    <text x="64" y="75" fill="#111318" font-family="Arial, sans-serif"'
            ' font-size="14" font-weight="700" text-anchor="middle">Unavailable</text>\n'
            "  </g>\n"
        )
    root_attributes = _unavailable_attribute(target)
    control_type = feedback.control_type
    channel = target.kind == "channel"
    percentage_x = 106 if channel else 64
    percentage_anchor = "end" if channel else "middle"
    unmuted_detail_color = "#C7C9CC" if channel else "#F4F5F6"
    border = _MUTED_BORDER if target.is_muted else _UNMUTED_BORDER
    detail_color = _MUTED_BORDER if target.is_muted else unmuted_detail_color
    badge_label, badge_color = _CONTROL_BADGES[control_type]
    control_badge = (
        f'  <g data-control-type="{control_type.value}">\n'
        '    <rect x="73" y="14" width="43" height="19" rx="9.5"'
        f' fill="{badge_color}" stroke="#111318" stroke-width="2"/>\n'
        '    <text x="94.5" y="27" fill="#FFFFFF" font-family="Arial, sans-serif"'
        f' font-size="9" font-weight="700" text-anchor="middle">{badge_label}</text>\n'
        "  </g>\n"
    )
    xlink = ' xmlns:xlink="http://www.w3.org/1999/xlink"' if target.kind != "output" else ""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg"{xlink} width="128" height="128"'
        f' viewBox="0 0 128 128" fill="none"{root_attributes}>\n'
        '  <rect x="5" y="5" width="118" height="118" rx="12"'
        f' fill="#111318" fill-opacity="0.35" stroke="{border}"'
        ' stroke-width="8"/>\n'
        f"{primary_icon}{control_badge}{secondary_icon}"
        f'  <text x="{percentage_x:g}" y="108" fill="{detail_color}"'
        ' font-family="Arial, sans-serif" font-size="20" font-weight="700"'
        f' text-anchor="{percentage_anchor}">{escape(feedback.percentage_text)}</text>\n'
        "</svg>\n"
    )
    return _svg_data_uri(svg)


def render_display_image(feedback: DisplayFeedback) -> str:
    """Return a base64-encoded 200 × 100 encoder or Touch Bar SVG data URI."""
    target = feedback.target
    leading_icon, trailing_icon = _display_icons(target)
    title = escape(_INVALID_XML_CHARS.sub("\ufffd", feedback.title))
    title_clip_width = 108 if target.kind == "channel" else 145
    mute_slash = ""
    if target.is_muted:
        path = "M162 9L190 37" if target.kind == "channel" else "M10 8L40 38"
        mute_slash = (
            f'  <path d="{path}" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        )
    root_attributes = ""
    if feedback.touchbar_mode is not None:
        root_attributes = f' data-touchbar="true" data-scale-mode="{feedback.touchbar_mode}"'
    root_attributes += _unavailable_attribute(target)
    volume_value = target.level * 100
    scale_kind = feedback.scale_kind
    scale_value = feedback.scale_value
    scale_percentage = scale_value * 100
    scale_color = "#3CB85B" if scale_kind == "meter" else "#F4F5F6"
    scale_attribute = (
        'data-level-meter="true"' if scale_kind == "meter" else 'data-volume-slider="true"'
    )
    scale_opacity = "0.38" if target.is_muted else "1"
    border = "#D94B5F" if target.is_muted else "#53565B"

    dial_center_x = 79.5
    dial_center_y = 105.0
    ticks: list[str] = []
    for index in range(7):
        angle = (210 + index * 20) * pi / 180
        inner_radius = 49 if index in {0, 3, 6} else 52
        outer_radius = 57
        ticks.append(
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
    visible_arc_length = arc_length * scale_value
    volume_marker_attributes = (
        f' data-volume-marker="true" data-volume-value="{volume_value:g}"'
        if feedback.touchbar_mode == "combined"
        else ""
    )
    xlink = ' xmlns:xlink="http://www.w3.org/1999/xlink"' if target.kind != "output" else ""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg"{xlink} width="200" height="100"'
        f' viewBox="0 0 200 100" fill="none"{root_attributes}>\n'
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
        f'    <clipPath id="titleClip"><rect x="47" y="6" width="{title_clip_width:g}"'
        ' height="35"/></clipPath>\n'
        "  </defs>\n"
        f'  <rect x="0.75" y="0.75" width="198.5" height="98.5" rx="14"'
        f' fill="url(#cardFill)" stroke="{border}" stroke-width="1.5"/>\n'
        '  <path d="M14 1.5H186C193 1.5 198.5 7 198.5 14" stroke="#FFFFFF"'
        ' stroke-opacity="0.09" stroke-width="1.5" stroke-linecap="round"/>\n'
        f"{leading_icon}"
        f'  <text x="48" y="30" fill="#F4F5F6" font-family="Arial, sans-serif"'
        ' font-size="18" font-weight="700" clip-path="url(#titleClip)">'
        f"{title}</text>\n"
        f"{trailing_icon}{mute_slash}{''.join(ticks)}"
        f'  <circle cx="{dial_center_x:g}" cy="{dial_center_y:g}" r="42.9"'
        ' fill="url(#dialFill)" stroke="#050505" stroke-opacity="0.55" stroke-width="4"/>\n'
        f'  <path d="{arc_path}" stroke="#050607" stroke-opacity="0.58"'
        ' stroke-width="4.4" stroke-linecap="round" fill="none"/>\n'
        f'  <path {scale_attribute} data-scale-kind="{scale_kind}"'
        f' data-scale-value="{scale_percentage:g}" d="{arc_path}"'
        f' stroke="{scale_color}" stroke-width="4.4" stroke-linecap="round"'
        f' stroke-dasharray="{visible_arc_length:g} {arc_length:g}"'
        f' opacity="{scale_opacity}" fill="none"/>\n'
        f"  <path{volume_marker_attributes}"
        f' d="M{dial_center_x:g} {dial_center_y:g}L{needle_x:g} {needle_y:g}"'
        ' stroke="#A9ADB2" stroke-width="2.3" stroke-linecap="round"/>\n'
        f'  <text x="185" y="71" fill="#F4F5F6" font-family="Arial, sans-serif"'
        f' font-size="31" font-weight="700" text-anchor="end">{target.volume_percent}</text>\n'
        '  <text x="185" y="91" fill="#D9DADD" font-family="Arial, sans-serif"'
        ' font-size="17" font-weight="700" text-anchor="end">%</text>\n'
        "</svg>\n"
    )
    return _svg_data_uri(svg)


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


def _svg_data_uri(svg: str) -> str:
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"
