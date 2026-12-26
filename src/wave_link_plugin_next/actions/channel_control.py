"""Stream Dock Channel Level action."""

from __future__ import annotations

from dataclasses import replace

from mirabox_sdk import Controller, JsonObject, SendToPluginEvent

from ..action_registry import register_action
from ..application.selection import ChannelSelection, select_channel
from ..domain.models import ALL_MIX_ID, ChannelState, LevelControlType
from ..presentation.feedback import LevelDisplayTarget, channel_target
from ..presentation.inspector import channels_message
from .channel_control_models import (
    CHANNEL_CONTROL_SETTINGS_CODEC,
    CHANNELS_MESSAGE_CODEC,
    GET_CHANNELS_REQUEST_CODEC,
    ChannelControlSettings,
)
from .level_control import LevelControlAction


@register_action(
    "com.nekit678.wave-link.channel-control", settings_codec=CHANNEL_CONTROL_SETTINGS_CODEC
)
class ChannelControlAction(
    LevelControlAction[ChannelControlSettings, ChannelState, ChannelSelection]
):
    """Control the whole channel or its contribution to one mix."""

    _request_name = "getChannels"

    def _items(self) -> tuple[ChannelState, ...]:
        return self._wave_link.channels

    def _refresh(self) -> None:
        self._watch(self._wave_link.refresh_channels(), "refresh Wave Link channels")

    def _listen(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_channel_listener(self._on_channels_changed)
        else:
            self._wave_link.remove_channel_listener(self._on_channels_changed)

    def _listen_meters(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_channel_meter_listener(self._on_channel_meter_changed)
        else:
            self._wave_link.remove_channel_meter_listener(self._on_channel_meter_changed)

    def _on_channels_changed(self, channels: tuple[ChannelState, ...]) -> None:
        self._items_changed(channels)

    def _on_channel_meter_changed(self, channel_id: str, mix_id: str | None, level: float) -> None:
        self._meter_changed((channel_id, mix_id), level)

    def _resolve_selection(self, items: tuple[ChannelState, ...]) -> ChannelSelection:
        settings = self.settings
        selected = select_channel(items, settings.channel_id, settings.mix_id)
        if selected.channel_id != settings.channel_id or selected.mix_id != settings.mix_id:
            self.set_settings(
                replace(settings, channel_id=selected.channel_id, mix_id=selected.mix_id)
            )
        return selected

    def _display_target(self, selection: ChannelSelection) -> LevelDisplayTarget:
        return channel_target(
            selection.channel, selection.channel_mix, all_mixes=selection.mix_id == ALL_MIX_ID
        )

    def _execute(
        self, selection: ChannelSelection, mode: LevelControlType, adjustment: float
    ) -> None:
        channel = selection.channel_id
        mix = selection.mix_id
        assert channel is not None and mix is not None
        service = self._wave_link
        if mix == ALL_MIX_ID:
            if mode is LevelControlType.MUTE:
                self._watch(service.toggle_channel_mute(channel), "toggle channel mute")
            elif mode is LevelControlType.SET:
                self._watch(
                    service.set_channel_level(
                        channel, self.settings.set_level, self.settings.fade_seconds
                    ),
                    "set channel level",
                )
            else:
                self._watch(
                    service.adjust_channel_level(channel, adjustment), "adjust channel level"
                )
        elif mode is LevelControlType.MUTE:
            self._watch(service.toggle_channel_mix_mute(channel, mix), "toggle channel mix mute")
        elif mode is LevelControlType.SET:
            self._watch(
                service.set_channel_mix_level(
                    channel, mix, self.settings.set_level, self.settings.fade_seconds
                ),
                "set channel mix level",
            )
        else:
            self._watch(
                service.adjust_channel_mix_level(channel, mix, adjustment),
                "adjust channel mix level",
            )

    def _requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_CHANNELS_REQUEST_CODEC).controller

    def _inspector_payload(self, items: tuple[ChannelState, ...]) -> JsonObject:
        message = channels_message(items, self.settings.channel_id, self.settings.mix_id)
        return CHANNELS_MESSAGE_CODEC.encode(message)
