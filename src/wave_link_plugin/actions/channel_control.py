from __future__ import annotations

import logging
from concurrent.futures import CancelledError, Future
from typing import Any

from ..action import Action
from ..action_registry import register_action
from ..contracts import ActionDependencies, ChannelState

logger = logging.getLogger(__name__)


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
            self.set_title("Wave Link")
            self.set_state(0)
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

        self.set_title(selected.name)
        self.set_state(int(selected.is_muted))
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
