from __future__ import annotations

import logging
from concurrent.futures import Future
from dataclasses import replace
from typing import Any

from mirabox_sdk import Controller, SendToPluginEvent

from ..action_registry import register_action
from ..contracts import OutputState, WaveLinkPort
from .level_control import LevelControlAction, LevelDisplayTarget
from .level_control_rendering import render_level_display_image, render_level_key_image
from .output_level_models import (
    GET_OUTPUTS_REQUEST_CODEC,
    OUTPUT_LEVEL_SETTINGS_CODEC,
    OUTPUTS_MESSAGE_CODEC,
    OutputLevelSettings,
    OutputLevelStyle,
    OutputLevelType,
    OutputOption,
    OutputsMessage,
)

logger = logging.getLogger(__name__)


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


def _render_output_key_image(
    output: OutputState | None,
    percentage_text: str,
    is_muted: bool,
    control_type: OutputLevelType,
) -> str:
    unavailable = ' data-output-unavailable="true"' if output is None else ""
    return render_level_key_image(
        _speaker_icon_svg(39, 25, 50, "#F4F5F6"),
        percentage_text,
        is_muted,
        control_type,
        root_attributes=unavailable,
    )


def _render_output_display_image(
    output: OutputState | None,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
    *,
    root_attributes: str = "",
    show_volume_marker: bool = False,
) -> str:
    name = output.name if output is not None else "Output unavailable"
    title = name if len(name) <= 18 else f"{name[:17]}…"
    mute_slash = (
        '  <path d="M10 8L40 38" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    unavailable = ' data-output-unavailable="true"' if output is None else ""
    return render_level_display_image(
        title,
        _speaker_icon_svg(9, 7, 32, "#F4F5F6"),
        level,
        scale_value,
        scale_kind,
        is_muted,
        mute_slash=mute_slash,
        root_attributes=f"{root_attributes}{unavailable}",
        show_volume_marker=show_volume_marker,
    )


@register_action("com.nekit678.wave-link.output-level")
class OutputLevelAction(LevelControlAction[OutputLevelSettings, OutputState, OutputState | None]):
    """Control and display one physical Wave Link output."""

    settings_codec = OUTPUT_LEVEL_SETTINGS_CODEC
    _request_name = "getOutputs"
    _refresh_operation = "refresh Wave Link outputs"
    _logger = logger

    def _items(self, wave_link: WaveLinkPort) -> tuple[OutputState, ...]:
        return wave_link.outputs

    def _refresh_items(self, wave_link: WaveLinkPort) -> Future[tuple[OutputState, ...]]:
        return wave_link.refresh_outputs()

    def _add_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_output_listener(self._on_outputs_changed)

    def _remove_item_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_output_listener(self._on_outputs_changed)

    def _add_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.add_output_meter_listener(self._on_output_meter_changed)

    def _remove_meter_listener(self, wave_link: WaveLinkPort) -> None:
        wave_link.remove_output_meter_listener(self._on_output_meter_changed)

    def _decode_requested_controller(self, event: SendToPluginEvent) -> Controller | None:
        return event.decode_message(GET_OUTPUTS_REQUEST_CODEC).controller

    def _on_outputs_changed(self, outputs: tuple[OutputState, ...]) -> None:
        self._items_changed(outputs)

    def _on_output_meter_changed(self, output_id: str, level: float) -> None:
        self._meter_changed(output_id, level)

    def _resolve_selection(self, outputs: tuple[OutputState, ...]) -> OutputState | None:
        if not outputs:
            return None
        if self.settings.device_id is not None and self.settings.output_id is not None:
            return next(
                (
                    item
                    for item in outputs
                    if item.device_id == self.settings.device_id
                    and item.output_id == self.settings.output_id
                ),
                None,
            )

        output = next(
            (
                item
                for item in outputs
                if (
                    self.settings.device_id is not None
                    and item.device_id == self.settings.device_id
                )
                or (
                    self.settings.output_id is not None
                    and item.output_id == self.settings.output_id
                )
            ),
            outputs[0],
        )
        self.set_settings(
            replace(
                self.settings,
                device_id=output.device_id,
                output_id=output.output_id,
            )
        )
        return output

    def _is_operable(self, output: OutputState | None) -> bool:
        return output is not None

    def _display_target(self, output: OutputState | None) -> LevelDisplayTarget:
        if output is None:
            return LevelDisplayTarget(0.0, True, None, (None,))
        return LevelDisplayTarget(
            output.level,
            output.is_muted,
            output.output_id,
            (output.device_id, output.output_id, output.name),
        )

    def _render_key_image(
        self,
        output: OutputState | None,
        target: LevelDisplayTarget,
    ) -> str:
        return _render_output_key_image(
            output,
            self._configured_percentage_text(output),
            target.is_muted,
            self.settings.control_type,
        )

    def _render_display_image(
        self,
        output: OutputState | None,
        target: LevelDisplayTarget,
        scale_value: float,
        scale_kind: str,
        *,
        root_attributes: str = "",
        show_volume_marker: bool = False,
    ) -> str:
        return _render_output_display_image(
            output,
            target.level,
            scale_value,
            scale_kind,
            target.is_muted,
            root_attributes=root_attributes,
            show_volume_marker=show_volume_marker,
        )

    def _configured_percentage_text(self, output: OutputState | None) -> str:
        if self.settings.control_type is OutputLevelType.SET:
            value = self.settings.set_level
        elif (
            self.settings.control_type is OutputLevelType.ADJUST
            and self.settings.style is OutputLevelStyle.STATIC
        ):
            return f"{self.settings.adjustment * 100:+g}%"
        else:
            value = output.level if output is not None else 0.0
        return f"{value * 100:g}%"

    def _toggle_mute_operation(
        self,
        wave_link: WaveLinkPort,
        output: OutputState | None,
    ) -> tuple[Future[Any], str]:
        assert output is not None
        return (
            wave_link.toggle_output_mute(output.device_id, output.output_id),
            "toggle output mute",
        )

    def _set_level_operation(
        self,
        wave_link: WaveLinkPort,
        output: OutputState | None,
    ) -> tuple[Future[Any], str]:
        assert output is not None
        return (
            wave_link.set_output_level(
                output.device_id,
                output.output_id,
                self.settings.set_level,
                self.settings.fade_seconds,
            ),
            "set output level",
        )

    def _adjust_level_operation(
        self,
        wave_link: WaveLinkPort,
        output: OutputState | None,
        adjustment: float,
    ) -> tuple[Future[Any], str]:
        assert output is not None
        return (
            wave_link.adjust_output_level(output.device_id, output.output_id, adjustment),
            "adjust output level",
        )

    def _send_items_to_property_inspector(
        self,
        outputs: tuple[OutputState, ...] | None = None,
    ) -> None:
        if outputs is None:
            wave_link = self._wave_link
            outputs = wave_link.outputs if wave_link is not None else ()
        self._send_property_inspector_message(
            OutputsMessage(
                outputs=tuple(
                    OutputOption(
                        device_id=output.device_id,
                        output_id=output.output_id,
                        name=output.name,
                    )
                    for output in outputs
                ),
                selected_device_id=self.settings.device_id or "",
                selected_output_id=self.settings.output_id or "",
            ),
            OUTPUTS_MESSAGE_CODEC,
        )
