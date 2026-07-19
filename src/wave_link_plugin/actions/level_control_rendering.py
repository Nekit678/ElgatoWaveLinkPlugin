"""Shared SVG and image helpers for Wave Link level-control actions."""

from __future__ import annotations

import base64
import binascii
import logging
import sys
from functools import lru_cache
from html import escape
from math import cos, pi, sin
from pathlib import Path

from .level_control_models import LevelControlType

logger = logging.getLogger(__name__)

_MAX_IMAGE_BYTES = 512 * 1024
_UNMUTED_BORDER = "#7A7D82"
_MUTED_BORDER = "#FF3C4E"
_CONTROL_BADGES = {
    LevelControlType.MUTE: ("MUTE", "#59616E"),
    LevelControlType.SET: ("SET", "#087DEA"),
    LevelControlType.ADJUST: ("ADJ", "#7A5AF8"),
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


def render_level_key_image(
    primary_icon: str,
    percentage_text: str,
    is_muted: bool,
    control_type: LevelControlType,
    *,
    secondary_icon: str = "",
    root_attributes: str = "",
    use_xlink: bool = False,
    percentage_x: float = 64,
    percentage_anchor: str = "middle",
    unmuted_detail_color: str = "#F4F5F6",
) -> str:
    border = _MUTED_BORDER if is_muted else _UNMUTED_BORDER
    detail_color = _MUTED_BORDER if is_muted else unmuted_detail_color
    badge_label, badge_color = _CONTROL_BADGES[control_type]
    control_badge = (
        f'  <g data-control-type="{control_type.value}">\n'
        '    <rect x="73" y="14" width="43" height="19" rx="9.5"'
        f' fill="{badge_color}" stroke="#111318" stroke-width="2"/>\n'
        '    <text x="94.5" y="27" fill="#FFFFFF" font-family="Arial, sans-serif"'
        f' font-size="9" font-weight="700" text-anchor="middle">{badge_label}</text>\n'
        "  </g>\n"
    )
    xlink = ' xmlns:xlink="http://www.w3.org/1999/xlink"' if use_xlink else ""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg"{xlink} width="128" height="128"'
        f' viewBox="0 0 128 128" fill="none"{root_attributes}>\n'
        '  <rect x="5" y="5" width="118" height="118" rx="12"'
        f' fill="#111318" fill-opacity="0.35" stroke="{border}"'
        ' stroke-width="8"/>\n'
        f"{primary_icon}{control_badge}{secondary_icon}"
        f'  <text x="{percentage_x:g}" y="108" fill="{detail_color}"'
        ' font-family="Arial, sans-serif" font-size="20" font-weight="700"'
        f' text-anchor="{percentage_anchor}">{escape(percentage_text)}</text>\n'
        "</svg>\n"
    )
    return _svg_data_uri(svg)


def render_level_display_image(
    title: str,
    leading_icon: str,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
    *,
    trailing_icon: str = "",
    mute_slash: str = "",
    title_clip_width: float = 145,
    root_attributes: str = "",
    show_volume_marker: bool = False,
    use_xlink: bool = False,
) -> str:
    volume_value = max(0.0, min(1.0, level)) * 100
    clamped_scale = max(0.0, min(1.0, scale_value))
    scale_percentage = clamped_scale * 100
    scale_color = "#3CB85B" if scale_kind == "meter" else "#F4F5F6"
    scale_attribute = (
        'data-level-meter="true"' if scale_kind == "meter" else 'data-volume-slider="true"'
    )
    scale_opacity = "0.38" if is_muted else "1"
    border = "#D94B5F" if is_muted else "#53565B"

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
    visible_arc_length = arc_length * clamped_scale
    volume_marker_attributes = (
        f' data-volume-marker="true" data-volume-value="{volume_value:g}"'
        if show_volume_marker
        else ""
    )
    xlink = ' xmlns:xlink="http://www.w3.org/1999/xlink"' if use_xlink else ""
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
        f' font-size="18" font-weight="700" clip-path="url(#titleClip)">{escape(title)}</text>\n'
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
        f' font-size="31" font-weight="700" text-anchor="end">{int(volume_value + 0.5)}</text>\n'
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
