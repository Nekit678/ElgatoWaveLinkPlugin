"""Stream Dock Mix Level action."""

from __future__ import annotations

from dataclasses import replace

from mirabox_sdk import Controller, JsonObject, SendToPluginEvent

from ..action_registry import register_action
from ..application.selection import MixSelection, select_mix
from ..domain.models import LevelControlType, MixState
from ..presentation.feedback import LevelDisplayTarget, mix_target
from ..presentation.inspector import mixes_message
from .level_control import LevelControlAction
from .mix_level_models import (
    GET_MIXES_REQUEST_CODEC,
    MIX_LEVEL_SETTINGS_CODEC,
    MIXES_MESSAGE_CODEC,
    MixLevelSettings,
)


@register_action("com.nekit678.wave-link.mix-level", settings_codec=MIX_LEVEL_SETTINGS_CODEC)
class MixLevelAction(LevelControlAction[MixLevelSettings, MixState, MixSelection]):
    """Control the master level of one Wave Link mix."""

    _request_name = "getMixes"

    def _items(self) -> tuple[MixState, ...]:
        return self._wave_link.mixes

    def _refresh(self) -> None:
        self._watch(self._wave_link.refresh_mixes(), "refresh Wave Link mixes")

    def _listen(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_mix_listener(self._on_mixes_changed)
        else:
            self._wave_link.remove_mix_listener(self._on_mixes_changed)

    def _listen_meters(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_mix_meter_listener(self._on_mix_meter_changed)
        else:
            self._wave_link.remove_mix_meter_listener(self._on_mix_meter_changed)

    def _on_mixes_changed(self, mixes: tuple[MixState, ...]) -> None:
        self._items_changed(mixes)

    def _on_mix_meter_changed(self, mix_id: str, level: float) -> None:
        self._meter_changed(mix_id, level)

    def _resolve_selection(self, items: tuple[MixState, ...]) -> MixSelection:
        selected = select_mix(items, self.settings.mix_id)
        if selected.mix_id != self.settings.mix_id:
            self.set_settings(replace(self.settings, mix_id=selected.mix_id))
        return selected

    def _display_target(self, selection: MixSelection) -> LevelDisplayTarget:
        return mix_target(selection.mix)

    def _execute(self, selection: MixSelection, mode: LevelControlType, adjustment: float) -> None:
        mix = selection.mix_id
        assert mix is not None
        service = self._wave_link
        if mode is LevelControlType.MUTE:
            self._watch(service.toggle_mix_mute(mix), "toggle mix mute")
        elif mode is LevelControlType.SET:
            self._watch(
                service.set_mix_level(mix, self.settings.set_level, self.settings.fade_seconds),
                "set mix level",
            )
        else:
            self._watch(service.adjust_mix_level(mix, adjustment), "adjust mix level")

    def _requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_MIXES_REQUEST_CODEC).controller

    def _inspector_payload(self, items: tuple[MixState, ...]) -> JsonObject:
        return MIXES_MESSAGE_CODEC.encode(mixes_message(items, self.settings.mix_id))
