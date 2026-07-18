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
from typing import Any

from ..action import Action
from ..action_registry import register_action
from ..contracts import ActionDependencies, ChannelMixState, ChannelState, WaveLinkPort
from ..mirabox_sdk import (
    Controller,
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


@lru_cache(maxsize=len(_MIX_ICON_FILES) * 2)
def _mix_icon_svg(image_name: str, color: str) -> str | None:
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

    scale = min(28 / width, 28 / height)
    translate_x = 21 + (28 - width * scale) / 2 - min_x * scale
    translate_y = 85 + (28 - height * scale) / 2 - min_y * scale
    return (
        f'  <g transform="translate({translate_x:g} {translate_y:g}) scale({scale:g})">\n'
        f"{body}\n"
        "  </g>\n"
    )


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


def _encoder_style_visibility(style: ChannelControlStyle) -> tuple[bool, bool]:
    if style is ChannelControlStyle.LEVEL_METER:
        return True, False
    if style is ChannelControlStyle.VOLUME_SLIDER:
        return False, True
    return True, True


def _render_encoder_image(
    channel_image: str | None,
    channel_name: str,
    level: float,
    level_meter: float,
    is_muted: bool,
    style: ChannelControlStyle,
) -> str:
    channel_image_uri = _image_data_uri(channel_image)
    if channel_image_uri is None:
        channel_icon = (
            '  <rect x="10" y="10" width="30" height="30" rx="4" fill="#D83A9D"/>\n'
            '  <path d="M22 29.5V18.5L32 16.5V26.5" stroke="#17191D"'
            ' stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>\n'
            '  <circle cx="19.5" cy="30" r="3.5" fill="#17191D"/>\n'
            '  <circle cx="29.5" cy="27" r="3.5" fill="#17191D"/>\n'
        )
    else:
        channel_icon = (
            f'  <image xlink:href="{escape(channel_image_uri, quote=True)}"'
            ' x="10" y="10" width="30" height="30" rx="4"'
            ' preserveAspectRatio="xMidYMid meet"/>\n'
        )

    show_meter, show_volume = _encoder_style_visibility(style)
    meter_value = max(0.0, min(1.0, level_meter)) * 100
    volume_value = max(0.0, min(1.0, level)) * 100
    needle_angle = pi + pi * volume_value / 100
    needle_x = 82 + 18 * cos(needle_angle)
    needle_y = 96 + 18 * sin(needle_angle)
    muted_opacity = "0.35" if is_muted else "1"
    border = "#E6475B" if is_muted else "#4A4D52"
    title = channel_name if len(channel_name) <= 15 else f"{channel_name[:14]}…"

    meter_arc = ""
    if show_meter:
        meter_arc = (
            '  <path d="M27 96A55 55 0 0 1 137 96" pathLength="100"'
            ' stroke="#2E3338" stroke-width="5" fill="none"/>\n'
            '  <path data-level-meter="true" d="M27 96A55 55 0 0 1 137 96"'
            f' pathLength="100" stroke="#38B566" stroke-width="5" opacity="{muted_opacity}"'
            f' stroke-dasharray="{meter_value:g} 100" fill="none"/>\n'
        )

    volume_arc = ""
    if show_volume:
        volume_arc = (
            '  <path d="M37 96A45 45 0 0 1 127 96" pathLength="100"'
            ' stroke="#34383D" stroke-width="5" fill="none"/>\n'
            '  <path data-volume-slider="true" d="M37 96A45 45 0 0 1 127 96"'
            f' pathLength="100" stroke="#F1F2F4" stroke-width="5" opacity="{muted_opacity}"'
            f' stroke-dasharray="{volume_value:g} 100" fill="none"/>\n'
        )

    mute_slash = (
        '  <path d="M166 12L188 36" stroke="#E6475B" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100"'
        ' viewBox="0 0 200 100" fill="none">\n'
        f'  <rect x="1.5" y="1.5" width="197" height="97" rx="12" fill="#17191D"'
        f' stroke="{border}" stroke-width="3"/>\n'
        f"{channel_icon}"
        f'  <text x="47" y="31" fill="#F1F2F4" font-family="Arial, sans-serif"'
        f' font-size="18" font-weight="700">{escape(title)}</text>\n'
        '  <path d="M169 27V22C169 16 173 12 178 12C183 12 187 16 187 22V27"'
        ' stroke="#D5D7DA" stroke-width="2.5" stroke-linecap="round"/>\n'
        '  <path d="M169 25V32M187 25V32" stroke="#D5D7DA" stroke-width="3"'
        ' stroke-linecap="round"/>\n'
        f"{mute_slash}{meter_arc}{volume_arc}"
        f'  <path d="M82 96L{needle_x:g} {needle_y:g}" stroke="#9A9EA4" stroke-width="2"'
        ' stroke-linecap="round"/>\n'
        f'  <text x="181" y="70" fill="#F1F2F4" font-family="Arial, sans-serif"'
        f' font-size="31" font-weight="700" text-anchor="end">{int(volume_value + 0.5)}</text>\n'
        '  <text x="181" y="91" fill="#D5D7DA" font-family="Arial, sans-serif"'
        ' font-size="18" font-weight="700" text-anchor="end">%</text>\n'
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
        self._meter_channel_id: str | None = None
        self._level_meter = 0.0
        self._last_encoder_feedback: tuple[object, ...] | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        self._controller = event.controller
        self._wave_link = self._wave_link_service
        self._wave_link.add_channel_listener(self._on_channels_changed)
        if self._is_encoder:
            self._wave_link.add_channel_meter_listener(self._on_channel_meter_changed)
        self._apply_channels(self._wave_link.channels)
        self._watch(self._wave_link.refresh_channels(), "refresh Wave Link channels")

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        wave_link = self._wave_link
        if wave_link is not None:
            self._wave_link = None
            wave_link.remove_channel_listener(self._on_channels_changed)
            if self._is_encoder:
                wave_link.remove_channel_meter_listener(self._on_channel_meter_changed)

    def on_key_down(self, _event: KeyDownEvent) -> None:
        if self.settings.control_type is ChannelControlType.SET:
            self._set_level()
        elif self.settings.control_type is ChannelControlType.ADJUST:
            self._adjust_level()
        else:
            self._toggle_mute()

    def on_dial_down(self, _event: DialDownEvent) -> None:
        self._toggle_mute()

    def on_touch_tap(self, _event: TouchTapEvent) -> None:
        self._toggle_mute()

    def on_dial_rotate(self, event: DialRotateEvent) -> None:
        if event.ticks == 0:
            return
        step = max(0.01, min(0.05, abs(self.settings.adjustment)))
        self._adjust_level(max(-1.0, min(1.0, step * event.ticks)))

    def on_did_receive_settings(self, _event: DidReceiveSettingsEvent) -> None:
        wave_link = self._wave_link
        if wave_link is None:
            return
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
        event.decode_message(GET_CHANNELS_REQUEST_CODEC)
        self._send_channels_to_property_inspector()
        wave_link = self._wave_link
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

    def _on_channel_meter_changed(self, channel_id: str, level: float) -> None:
        if self._wave_link is None or channel_id != self._meter_channel_id:
            return
        self._level_meter = max(0.0, min(1.0, level))
        channel, channel_mix = self._resolve_selection(self._wave_link.channels)
        self._set_encoder_feedback(channel, channel_mix)

    def _apply_channels(self, channels: tuple[ChannelState, ...]) -> None:
        channel, channel_mix = self._resolve_selection(channels)
        if channel is None:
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
            self._set_encoder_feedback(None, None)
            self._send_channels_to_property_inspector(channels)
            return

        if channel.id != self._meter_channel_id:
            self._meter_channel_id = channel.id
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
        self._set_encoder_feedback(channel, channel_mix)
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

    @property
    def _is_encoder(self) -> bool:
        return self._controller in {Controller.KNOB, Controller.ENCODER}

    def _set_encoder_feedback(
        self,
        channel: ChannelState | None,
        channel_mix: ChannelMixState | None,
    ) -> None:
        if not self._is_encoder:
            return
        if channel is None:
            name = "Wave Link"
            image = None
            level = 0.0
            is_muted = True
        elif self.settings.mix_id == ALL_MIX_ID:
            name = channel.name
            image = channel.image
            level = channel.level
            is_muted = channel.is_muted
        elif channel_mix is None:
            name = channel.name
            image = channel.image
            level = 0.0
            is_muted = True
        else:
            name = channel.name
            image = channel.image
            level = channel_mix.level
            is_muted = channel_mix.is_muted

        feedback_key = (
            image,
            name,
            round(level, 2),
            round(self._level_meter, 2),
            is_muted,
            self.settings.style,
        )
        if feedback_key == self._last_encoder_feedback:
            return
        self._last_encoder_feedback = feedback_key
        self.set_image(
            _render_encoder_image(
                image,
                name,
                level,
                self._level_meter,
                is_muted,
                self.settings.style,
            )
        )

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
