from __future__ import annotations

import base64
import binascii
import logging
from concurrent.futures import CancelledError, Future
from html import escape
from typing import Any

from ..action import Action
from ..action_registry import register_action
from ..contracts import ActionDependencies, ChannelState

logger = logging.getLogger(__name__)

_MAX_CHANNEL_IMAGE_BYTES = 512 * 1024
_UNMUTED_BORDER = "#7A7D82"
_MUTED_BORDER = "#FF3C4E"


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


def _channel_image_data_uri(image: str | None) -> str | None:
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


def _render_channel_image(image: str | None, is_muted: bool) -> str:
    image_uri = _channel_image_data_uri(image)
    if image_uri is None:
        status_mark = (
            '  <path d="M78 52L98 76M98 52L78 76" stroke="#E8EAED"'
            ' stroke-width="7" stroke-linecap="round"/>\n'
            if is_muted
            else (
                '  <path d="M78 51C86 59 86 70 78 78" stroke="#E8EAED"'
                ' stroke-width="6" stroke-linecap="round"/>\n'
                '  <path d="M89 42C102 55 102 74 89 87" stroke="#E8EAED"'
                ' stroke-width="6" stroke-linecap="round"/>\n'
            )
        )
        icon = f'  <path d="M34 53H49L68 38V90L49 75H34V53Z" fill="#E8EAED"/>\n{status_mark}'
    else:
        icon = (
            f'  <image xlink:href="{escape(image_uri, quote=True)}" x="22" y="22" width="84" '
            'height="84" preserveAspectRatio="xMidYMid meet"/>\n'
        )

    border = _MUTED_BORDER if is_muted else _UNMUTED_BORDER
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="128" height="128"'
        ' viewBox="0 0 128 128" fill="none">\n'
        '  <rect x="5" y="5" width="118" height="118" rx="12"'
        f' fill="#111318" fill-opacity="0.35" stroke="{border}"'
        ' stroke-width="8"/>\n'
        f"{icon}</svg>\n"
    )
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


@register_action("com.nekit678.wave-link.channel-control")
class ChannelControlAction(Action):
    """Toggle and display the global mute state of one Wave Link channel."""

    def __init__(
        self,
        action: str,
        context: str,
        settings: dict[str, Any],
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._wave_link_service = dependencies.wave_link

    def on_will_appear(self, _payload: dict[str, Any]) -> None:
        self._wave_link = self._wave_link_service
        self._wave_link.add_channel_listener(self._on_channels_changed)
        self._apply_channels(self._wave_link.channels)
        self._watch(self._wave_link.refresh_channels(), "refresh Wave Link channels")

    def on_will_disappear(self) -> None:
        wave_link = getattr(self, "_wave_link", None)
        if wave_link is not None:
            self._wave_link = None
            wave_link.remove_channel_listener(self._on_channels_changed)

    def on_key_down(self, _payload: dict[str, Any]) -> None:
        self._toggle_mute()

    def on_dial_down(self, _payload: dict[str, Any]) -> None:
        self._toggle_mute()

    def on_did_receive_settings(self, _settings: dict[str, Any]) -> None:
        wave_link = getattr(self, "_wave_link", None)
        if wave_link is None:
            return
        self._apply_channels(wave_link.channels)
        self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")

    def on_property_inspector_did_appear(self, _payload: dict[str, Any]) -> None:
        self._send_channels_to_property_inspector()

    def on_send_to_plugin(self, payload: dict[str, Any]) -> None:
        if payload.get("event") != "getChannels":
            return
        self._send_channels_to_property_inspector()
        wave_link = getattr(self, "_wave_link", None)
        if wave_link is not None:
            self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")

    def _toggle_mute(self) -> None:
        wave_link = getattr(self, "_wave_link", None)
        if wave_link is None:
            self.show_alert()
            return

        channel_id = self.settings.get("channelId")
        if not isinstance(channel_id, str) or not channel_id:
            self._apply_channels(wave_link.channels)
            channel_id = self.settings.get("channelId")
        if not isinstance(channel_id, str) or not channel_id:
            self.show_alert()
            self._watch(wave_link.refresh_channels(), "refresh Wave Link channels")
            return

        self._watch(wave_link.toggle_channel_mute(channel_id), "toggle channel mute")

    def _on_channels_changed(self, channels: tuple[ChannelState, ...]) -> None:
        if getattr(self, "_wave_link", None) is None:
            return
        self._apply_channels(channels)

    def _apply_channels(self, channels: tuple[ChannelState, ...]) -> None:
        if not channels:
            self.set_title("")
            self.set_state(1)
            self.set_image(_render_channel_image(None, True))
            self._send_channels_to_property_inspector(channels)
            return

        channel_id = self.settings.get("channelId")
        selected = next(
            (
                channel
                for channel in channels
                if isinstance(channel_id, str) and channel.id == channel_id
            ),
            None,
        )
        if selected is None:
            selected = channels[0]
            self.set_settings({**self.settings, "channelId": selected.id})

        self.set_title("")
        self.set_state(int(selected.is_muted))
        self.set_image(_render_channel_image(selected.image, selected.is_muted))
        self._send_channels_to_property_inspector(channels)

    def _send_channels_to_property_inspector(
        self,
        channels: tuple[ChannelState, ...] | None = None,
    ) -> None:
        if channels is None:
            wave_link = getattr(self, "_wave_link", None)
            channels = wave_link.channels if wave_link is not None else ()
        self.send_to_property_inspector(
            {
                "event": "channels",
                "channels": [{"id": channel.id, "name": channel.name} for channel in channels],
                "selectedChannelId": self.settings.get("channelId", ""),
            }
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
