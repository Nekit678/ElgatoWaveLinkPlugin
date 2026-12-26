"""Stream Dock Output Level action."""

from __future__ import annotations

from dataclasses import replace

from mirabox_sdk import Controller, JsonObject, SendToPluginEvent

from ..action_registry import register_action
from ..application.selection import OutputSelection, select_output
from ..domain.models import LevelControlType, OutputState
from ..presentation.feedback import LevelDisplayTarget, output_target
from ..presentation.inspector import outputs_message
from .level_control import LevelControlAction
from .output_level_models import (
    GET_OUTPUTS_REQUEST_CODEC,
    OUTPUT_LEVEL_SETTINGS_CODEC,
    OUTPUTS_MESSAGE_CODEC,
    OutputLevelSettings,
)


@register_action("com.nekit678.wave-link.output-level", settings_codec=OUTPUT_LEVEL_SETTINGS_CODEC)
class OutputLevelAction(LevelControlAction[OutputLevelSettings, OutputState, OutputSelection]):
    """Control one physical output identified by both device and output IDs."""

    _request_name = "getOutputs"

    def _items(self) -> tuple[OutputState, ...]:
        return self._wave_link.outputs

    def _refresh(self) -> None:
        self._watch(self._wave_link.refresh_outputs(), "refresh Wave Link outputs")

    def _listen(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_output_listener(self._on_outputs_changed)
        else:
            self._wave_link.remove_output_listener(self._on_outputs_changed)

    def _listen_meters(self, enabled: bool) -> None:
        if enabled:
            self._wave_link.add_output_meter_listener(self._on_output_meter_changed)
        else:
            self._wave_link.remove_output_meter_listener(self._on_output_meter_changed)

    def _on_outputs_changed(self, outputs: tuple[OutputState, ...]) -> None:
        self._items_changed(outputs)

    def _on_output_meter_changed(self, output_id: str, level: float) -> None:
        self._meter_changed(output_id, level)

    def _resolve_selection(self, items: tuple[OutputState, ...]) -> OutputSelection:
        settings = self.settings
        selected = select_output(items, settings.device_id, settings.output_id)
        if selected.device_id != settings.device_id or selected.output_id != settings.output_id:
            self.set_settings(
                replace(settings, device_id=selected.device_id, output_id=selected.output_id)
            )
        return selected

    def _display_target(self, selection: OutputSelection) -> LevelDisplayTarget:
        return output_target(selection.output)

    def _execute(
        self, selection: OutputSelection, mode: LevelControlType, adjustment: float
    ) -> None:
        device = selection.device_id
        output = selection.output_id
        assert device is not None and output is not None
        service = self._wave_link
        if mode is LevelControlType.MUTE:
            self._watch(service.toggle_output_mute(device, output), "toggle output mute")
        elif mode is LevelControlType.SET:
            self._watch(
                service.set_output_level(
                    device, output, self.settings.set_level, self.settings.fade_seconds
                ),
                "set output level",
            )
        else:
            self._watch(
                service.adjust_output_level(device, output, adjustment), "adjust output level"
            )

    def _requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_OUTPUTS_REQUEST_CODEC).controller

    def _inspector_payload(self, items: tuple[OutputState, ...]) -> JsonObject:
        message = outputs_message(items, self.settings.device_id, self.settings.output_id)
        return OUTPUTS_MESSAGE_CODEC.encode(message)
