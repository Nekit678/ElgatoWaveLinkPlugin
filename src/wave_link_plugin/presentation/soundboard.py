"""Soundboard key artwork and playback feedback."""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from math import isfinite, pi

from ..domain.models import UNCATEGORIZED, SoundboardState, SoundCategoryState, SoundState
from .rendering import _INVALID_XML_CHARS, _svg_data_uri, image_data_uri

_WAVEFORM = (
    '  <path d="M44 46V56M54 38V64M64 30V72M74 42V60M84 47V55"'
    ' stroke="#F4F5F6" stroke-width="6" stroke-linecap="round"/>\n'
)
_SHUFFLE = (
    '  <path data-shuffle="true" d="M49 43C67 43 61 63 79 63M75 59L79 63L75 67'
    ' M49 63Q57 63 61 56M67 50Q71 43 79 43M75 39L79 43L75 47"'
    ' stroke="#FFFFFF" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round"/>\n'
)
# Qt 5 ignores clipPath on bitmaps. Cover the four corners before drawing the rim.
_COVER_CORNERS = (
    '  <path fill="#2C2C2C" d="M4 4H25A21 21 0 0 0 4 25Z M124 4V25A21 21 0 0 0 103 4Z'
    ' M124 124H103A21 21 0 0 0 124 103Z M4 124V103A21 21 0 0 0 25 124Z"/>\n'
)
_WARNING = (
    '  <path d="M64 31V56M64 69V70" stroke="#FFC24B" stroke-width="8" stroke-linecap="round"/>\n'
)


@dataclass(frozen=True, slots=True)
class SoundboardFeedback:
    label: str
    image: str | None = None
    playing: bool = False
    progress: float | None = None
    shuffle: bool = False
    available: bool = True
    is_user_image: bool = False


def soundboard_feedback(
    board: SoundboardState,
    sound: SoundState | None,
    category: SoundCategoryState | None,
    *,
    category_id: str,
    shuffle: bool,
    available: bool,
) -> SoundboardFeedback:
    if not available:
        labels = {"loading": "Loading…", "unsupported": "Wave Link 3.5", "error": "Load error"}
        fallback = "No sounds" if not board.sounds else "Unavailable"
        return SoundboardFeedback(labels.get(board.status, fallback), available=False)
    if sound is not None:
        progress = round(sound.progress, 2) if sound.progress is not None else None
        return SoundboardFeedback(
            sound.name,
            sound.image,
            sound.is_playing,
            progress,
            shuffle,
            is_user_image=sound.is_user_image,
        )
    label = "Uncategorized" if category_id == UNCATEGORIZED else "All sounds"
    return SoundboardFeedback(category.name if category else label, shuffle=True)


def _key_artwork(artwork: str, *, cover: bool, shuffle: bool) -> str:
    layout = (
        'x="5" y="5" width="118" height="118" preserveAspectRatio="xMidYMid slice"'
        if cover
        else 'x="29" y="18" width="70" height="70" preserveAspectRatio="xMidYMid meet"'
    )
    icon = f'  <image xlink:href="{escape(artwork)}" {layout}/>\n'
    if cover:
        icon += _COVER_CORNERS
    if shuffle:
        icon += (
            '  <circle cx="104" cy="24" r="14" fill="#232323" fill-opacity="0.85"/>\n'
            f'  <g transform="translate(104 24) scale(0.53) translate(-64 -53)">{_SHUFFLE}</g>\n'
        )
    return icon


def _key_label(label: str, *, cover: bool) -> str:
    title = label if len(label) <= 13 else f"{label[:8].rstrip()}…"
    font_size = 16 if len(title) <= 10 else 13
    title = escape(_INVALID_XML_CHARS.sub("\ufffd", title))
    attributes = (
        'x="64" y="106" font-family="Segoe UI, Arial, sans-serif"'
        f' font-size="{font_size}" font-weight="700" text-anchor="middle"'
    )
    outline = ""
    if cover:
        # Qt 5 draws a hairline for text strokes, even over very bright artwork.
        outline = (
            f'  <defs><text id="shadow" fill="#000000" {attributes}>{title}</text></defs>\n'
            '  <use xlink:href="#shadow" x="-1.5"/><use xlink:href="#shadow" x="1.5"/>\n'
            '  <use xlink:href="#shadow" y="-1.5"/><use xlink:href="#shadow" y="1.5"/>\n'
        )
    return f'{outline}  <text fill="#FFFFFF" {attributes}>{title}</text>\n'


def render_soundboard_image(feedback: SoundboardFeedback) -> str:
    """Return a 128 × 128 key with a clockwise ring for active playback."""
    playing = feedback.available and feedback.playing
    progress = feedback.progress
    border = "#3CB85B" if playing else "#464646"
    artwork = image_data_uri(feedback.image) if feedback.available else None
    cover = artwork is not None and feedback.is_user_image
    if not feedback.available:
        icon = _WARNING
    elif artwork:
        icon = _key_artwork(artwork, cover=cover, shuffle=feedback.shuffle)
    else:
        icon = _SHUFFLE if feedback.shuffle else _WAVEFORM

    ring = ""
    if playing and progress is not None and isfinite(progress):
        length = 2 * pi * 37
        played = length * max(0.0, min(1.0, progress))
        ring = (
            '  <circle cx="64" cy="53" r="37" stroke="#000000" stroke-opacity="0.4"'
            ' stroke-width="5"/>\n'
            '  <circle cx="64" cy="53" r="37" stroke="#3CB85B" stroke-width="5"'
            f' stroke-dasharray="{played:g} {length:g}" transform="rotate(-90 64 53)"/>\n'
        )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
        ' width="128" height="128" viewBox="0 0 128 128" fill="none">\n'
        '  <defs><linearGradient id="face" x1="0" x2="1" y1="0" y2="0">'
        '  <stop stop-color="#2D2D2D" offset="0"/><stop stop-color="#383838" offset="1"/>'
        "  </linearGradient></defs>\n"
        '  <rect x="2.5" y="2.5" width="123" height="123" rx="22.5" fill="url(#face)"/>\n'
        f"{icon}{ring}"
        '  <rect x="2.5" y="2.5" width="123" height="123" rx="22.5"'
        f' stroke="{border}" stroke-width="5"/>\n'
        f"{_key_label(feedback.label, cover=cover)}"
        "</svg>\n"
    )
    return _svg_data_uri(svg)
