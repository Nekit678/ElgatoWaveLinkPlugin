from __future__ import annotations

import asyncio
import base64
import logging
from concurrent.futures import CancelledError, Future
from dataclasses import replace
from html import escape
from math import cos, pi, sin
from threading import Timer
from typing import Any

from mirabox_sdk import (
    Controller,
    Coordinates,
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

from ..action import Action
from ..action_registry import register_action
from ..contracts import ActionDependencies, MixState, WaveLinkPort
from .channel_control import _image_data_uri, _mix_icon_svg_at, _resolved_mix_icon_name
from .mix_level_models import (
    GET_MIXES_REQUEST_CODEC,
    MIX_LEVEL_SETTINGS_CODEC,
    MIXES_MESSAGE_CODEC,
    MixesMessage,
    MixLevelSettings,
    MixLevelStyle,
    MixLevelType,
    MixOption,
)

logger = logging.getLogger(__name__)

_VOLUME_PREVIEW_SECONDS = 2.0
_UNMUTED_BORDER = "#7A7D82"
_MUTED_BORDER = "#FF3C4E"
_CONTROL_BADGES = {
    MixLevelType.MUTE: ("MUTE", "#59616E"),
    MixLevelType.SET: ("SET", "#087DEA"),
    MixLevelType.ADJUST: ("ADJ", "#7A5AF8"),
}


def _mix_icon(
    mix: MixState | None,
    color: str,
    x: float,
    y: float,
    size: float,
) -> str:
    if mix is not None:
        icon_name = _resolved_mix_icon_name(mix.image_name, mix.id, mix.name)
        icon = _mix_icon_svg_at(icon_name, color, x, y, size) if icon_name else None
        image_uri = _image_data_uri(mix.image) if icon is None else None
        if image_uri is not None:
            return (
                f'  <image xlink:href="{escape(image_uri, quote=True)}"'
                f' x="{x:g}" y="{y:g}" width="{size:g}" height="{size:g}"'
                ' preserveAspectRatio="xMidYMid meet"/>\n'
            )
        if icon is not None:
            return icon

    fallback = _mix_icon_svg_at("headphones", color, x, y, size)
    if fallback is not None:
        return fallback
    return (
        f'  <path d="M{x + size * 0.15:g} {y + size * 0.58:g}V{y + size * 0.45:g}'
        f" A{size * 0.35:g} {size * 0.35:g} 0 0 1 {x + size * 0.85:g} {y + size * 0.45:g}"
        f' V{y + size * 0.58:g}" stroke="{color}" stroke-width="4"'
        ' stroke-linecap="round" fill="none"/>\n'
    )


def _render_mix_key_image(
    mix: MixState | None,
    percentage_text: str,
    is_muted: bool,
    control_type: MixLevelType,
) -> str:
    border = _MUTED_BORDER if is_muted else _UNMUTED_BORDER
    detail_color = _MUTED_BORDER if is_muted else "#F4F5F6"
    icon = _mix_icon(mix, "#F4F5F6", 42, 24, 44)
    badge_label, badge_color = _CONTROL_BADGES[control_type]
    control_badge = (
        f'  <g data-control-type="{control_type.value}">\n'
        '    <rect x="73" y="14" width="43" height="19" rx="9.5"'
        f' fill="{badge_color}" stroke="#111318" stroke-width="2"/>\n'
        '    <text x="94.5" y="27" fill="#FFFFFF" font-family="Arial, sans-serif"'
        f' font-size="9" font-weight="700" text-anchor="middle">{badge_label}</text>\n'
        "  </g>\n"
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="128" height="128"'
        ' viewBox="0 0 128 128" fill="none">\n'
        '  <rect x="5" y="5" width="118" height="118" rx="12"'
        f' fill="#111318" fill-opacity="0.35" stroke="{border}"'
        ' stroke-width="8"/>\n'
        f"{icon}{control_badge}"
        f'  <text x="64" y="108" fill="{detail_color}" font-family="Arial, sans-serif"'
        f' font-size="20" font-weight="700" text-anchor="middle">'
        f"{escape(percentage_text)}</text>\n"
        "</svg>\n"
    )
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


def _render_mix_display_image(
    mix: MixState | None,
    level: float,
    scale_value: float,
    scale_kind: str,
    is_muted: bool,
    *,
    root_attributes: str = "",
    show_volume_marker: bool = False,
) -> str:
    name = mix.name if mix is not None else "Wave Link"
    title = name if len(name) <= 18 else f"{name[:17]}…"
    volume_value = max(0.0, min(1.0, level)) * 100
    clamped_scale = max(0.0, min(1.0, scale_value))
    scale_percentage = clamped_scale * 100
    scale_color = "#3CB85B" if scale_kind == "meter" else "#F4F5F6"
    scale_attribute = (
        'data-level-meter="true"' if scale_kind == "meter" else 'data-volume-slider="true"'
    )
    scale_opacity = "0.38" if is_muted else "1"
    border = "#D94B5F" if is_muted else "#53565B"
    icon = _mix_icon(mix, "#F4F5F6", 9, 7, 32)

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
    mute_slash = (
        '  <path d="M10 8L40 38" stroke="#D94B5F" stroke-width="3" stroke-linecap="round"/>\n'
        if is_muted
        else ""
    )
    volume_marker_attributes = (
        f' data-volume-marker="true" data-volume-value="{volume_value:g}"'
        if show_volume_marker
        else ""
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg"'
        ' xmlns:xlink="http://www.w3.org/1999/xlink" width="200" height="100"'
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
        '    <clipPath id="titleClip"><rect x="47" y="6" width="145" height="35"/></clipPath>\n'
        "  </defs>\n"
        f'  <rect x="0.75" y="0.75" width="198.5" height="98.5" rx="14"'
        f' fill="url(#cardFill)" stroke="{border}" stroke-width="1.5"/>\n'
        '  <path d="M14 1.5H186C193 1.5 198.5 7 198.5 14" stroke="#FFFFFF"'
        ' stroke-opacity="0.09" stroke-width="1.5" stroke-linecap="round"/>\n'
        f"{icon}{mute_slash}"
        f'  <text x="48" y="30" fill="#F4F5F6" font-family="Arial, sans-serif"'
        f' font-size="18" font-weight="700" clip-path="url(#titleClip)">{escape(title)}</text>\n'
        f"{''.join(ticks)}"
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
    encoded_svg = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded_svg}"


@register_action("com.nekit678.wave-link.mix-level")
class MixLevelAction(Action[MixLevelSettings, ActionDependencies]):
    """Control and display one Wave Link mix's master level."""

    settings_codec = MIX_LEVEL_SETTINGS_CODEC

    def __init__(
        self,
        action: str,
        context: str,
        settings: MixLevelSettings,
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._wave_link_service = dependencies.wave_link
        self._wave_link: WaveLinkPort | None = None
        self._controller = Controller.KEYPAD
        self._controller_override: Controller | None = None
        self._meter_mix_id: str | None = None
        self._level_meter = 0.0
        self._volume_preview_active = False
        self._volume_preview_generation = 0
        self._volume_preview_timer: Timer | None = None
        self._last_display_feedback: tuple[object, ...] | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        self._controller_override = None
        self._update_controller(self._controller_from_event(event.controller, event.coordinates))
        self._wave_link = self._wave_link_service
        self._wave_link.add_mix_listener(self._on_mixes_changed)
        if self._uses_level_meter:
            self._wave_link.add_mix_meter_listener(self._on_mix_meter_changed)
        self._apply_mixes(self._wave_link.mixes)
        self._watch(self._wave_link.refresh_mixes(), "refresh Wave Link mixes")

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        self._cancel_volume_preview()
        wave_link = self._wave_link
        if wave_link is not None:
            self._wave_link = None
            wave_link.remove_mix_listener(self._on_mixes_changed)
            if self._uses_level_meter:
                wave_link.remove_mix_meter_listener(self._on_mix_meter_changed)

    def on_key_down(self, event: KeyDownEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        if self._uses_level_meter:
            self._toggle_mute()
            return
        if self.settings.control_type is MixLevelType.SET:
            self._set_level()
        elif self.settings.control_type is MixLevelType.ADJUST:
            self._adjust_level()
        else:
            self._toggle_mute()

    def on_dial_down(self, event: DialDownEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        self._toggle_mute()

    def on_touch_tap(self, event: TouchTapEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        self._toggle_mute()

    def on_dial_rotate(self, event: DialRotateEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        if event.ticks == 0:
            return
        self._show_volume_preview()
        step = max(0.01, min(0.05, abs(self.settings.adjustment)))
        self._adjust_level(max(-1.0, min(1.0, step * event.ticks)))

    def on_did_receive_settings(self, event: DidReceiveSettingsEvent) -> None:
        if event.controller is not None:
            self._update_controller(
                self._controller_from_event(event.controller, event.coordinates)
            )
        wave_link = self._wave_link
        if wave_link is None:
            return
        self._cancel_volume_preview()
        self._apply_mixes(wave_link.mixes)
        self._watch(wave_link.refresh_mixes(), "refresh Wave Link mixes")

    def on_property_inspector_did_appear(
        self,
        _event: PropertyInspectorDidAppearEvent,
    ) -> None:
        self._send_mixes_to_property_inspector()

    def on_send_to_plugin(self, event: SendToPluginEvent) -> None:
        if event.message.name != "getMixes":
            return
        request = event.decode_message(GET_MIXES_REQUEST_CODEC)
        controller_changed = (
            request.controller is not None
            and not (
                request.controller is Controller.KEYPAD
                and self._controller is Controller.SECONDARY_SCREEN
            )
            and self._update_controller(request.controller, authoritative=True)
        )
        wave_link = self._wave_link
        if controller_changed and wave_link is not None:
            self._apply_mixes(wave_link.mixes)
        else:
            self._send_mixes_to_property_inspector()
        if wave_link is not None:
            self._watch(wave_link.refresh_mixes(), "refresh Wave Link mixes")

    def _toggle_mute(self) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, mix = selection
        self._watch(wave_link.toggle_mix_mute(mix.id), "toggle mix mute")

    def _set_level(self) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, mix = selection
        self._watch(
            wave_link.set_mix_level(
                mix.id,
                self.settings.set_level,
                self.settings.fade_seconds,
            ),
            "set mix level",
        )

    def _adjust_level(self, adjustment: float | None = None) -> None:
        selection = self._operation_selection()
        if selection is None:
            return
        wave_link, mix = selection
        amount = self.settings.adjustment if adjustment is None else adjustment
        self._watch(wave_link.adjust_mix_level(mix.id, amount), "adjust mix level")

    def _operation_selection(self) -> tuple[WaveLinkPort, MixState] | None:
        wave_link = self._wave_link
        if wave_link is None:
            self.show_alert()
            return None
        mix = self._resolve_selection(wave_link.mixes)
        if mix is None:
            self.show_alert()
            self._watch(wave_link.refresh_mixes(), "refresh Wave Link mixes")
            return None
        return wave_link, mix

    def _on_mixes_changed(self, mixes: tuple[MixState, ...]) -> None:
        if self._wave_link is not None:
            self._apply_mixes(mixes)

    def _on_mix_meter_changed(self, mix_id: str, level: float) -> None:
        if self._wave_link is None or mix_id != self._meter_mix_id:
            return
        self._level_meter = max(0.0, min(1.0, level))
        self._set_display_feedback(self._resolve_selection(self._wave_link.mixes))

    def _apply_mixes(self, mixes: tuple[MixState, ...]) -> None:
        mix = self._resolve_selection(mixes)
        if mix is None:
            self._meter_mix_id = None
            self._level_meter = 0.0
            self.set_title("")
            self.set_state(1)
            self._set_key_image(
                _render_mix_key_image(
                    None,
                    self._configured_percentage_text(None),
                    True,
                    self.settings.control_type,
                )
            )
            self._set_display_feedback(None)
            self._send_mixes_to_property_inspector(mixes)
            return

        if mix.id != self._meter_mix_id:
            self._meter_mix_id = mix.id
            self._level_meter = 0.0
        self.set_title("")
        self.set_state(int(mix.is_muted))
        self._set_key_image(
            _render_mix_key_image(
                mix,
                self._configured_percentage_text(mix),
                mix.is_muted,
                self.settings.control_type,
            )
        )
        self._set_display_feedback(mix)
        self._send_mixes_to_property_inspector(mixes)

    def _configured_percentage_text(self, mix: MixState | None) -> str:
        if self.settings.control_type is MixLevelType.SET:
            value = self.settings.set_level
        elif (
            self.settings.control_type is MixLevelType.ADJUST
            and self.settings.style is MixLevelStyle.STATIC
        ):
            value = self.settings.adjustment
            return f"{value * 100:+g}%"
        else:
            value = mix.level if mix is not None else 0.0
        return f"{value * 100:g}%"

    def _resolve_selection(self, mixes: tuple[MixState, ...]) -> MixState | None:
        if not mixes:
            return None
        mix = next((item for item in mixes if item.id == self.settings.mix_id), mixes[0])
        settings = replace(self.settings, mix_id=mix.id)
        if settings != self.settings:
            self.set_settings(settings)
        return mix

    def _set_key_image(self, image: str) -> None:
        if self._controller is Controller.KEYPAD:
            self.set_image(image)

    def _update_controller(
        self,
        controller: Controller,
        *,
        authoritative: bool = False,
    ) -> bool:
        if authoritative:
            self._controller_override = controller
        elif self._controller_override is not None:
            controller = self._controller_override
        if controller is self._controller:
            return False

        used_level_meter = self._uses_level_meter
        self._controller = controller
        uses_level_meter = self._uses_level_meter
        self._last_display_feedback = None
        wave_link = self._wave_link
        if wave_link is not None:
            if uses_level_meter and not used_level_meter:
                wave_link.add_mix_meter_listener(self._on_mix_meter_changed)
            elif used_level_meter and not uses_level_meter:
                wave_link.remove_mix_meter_listener(self._on_mix_meter_changed)
        return True

    @staticmethod
    def _controller_from_event(
        controller: Controller,
        coordinates: Coordinates,
    ) -> Controller:
        if controller is Controller.KEYPAD and coordinates.column == -1 and coordinates.row == -1:
            return Controller.SECONDARY_SCREEN
        return controller

    def _apply_event_controller(
        self,
        controller: Controller | None,
        coordinates: Coordinates,
    ) -> None:
        if controller is None:
            return
        resolved_controller = self._controller_from_event(controller, coordinates)
        if not self._update_controller(resolved_controller):
            return
        wave_link = self._wave_link
        if wave_link is not None:
            self._apply_mixes(wave_link.mixes)

    @property
    def _is_encoder(self) -> bool:
        return self._controller in {Controller.KNOB, Controller.ENCODER}

    @property
    def _is_touchbar(self) -> bool:
        return self._controller is Controller.SECONDARY_SCREEN

    @property
    def _uses_level_meter(self) -> bool:
        return self._is_encoder or self._is_touchbar

    def _show_volume_preview(self) -> None:
        if self.settings.style in {
            MixLevelStyle.LEVEL_METER,
            MixLevelStyle.VOLUME_SLIDER,
        }:
            return
        self._volume_preview_generation += 1
        generation = self._volume_preview_generation
        timer = self._volume_preview_timer
        if timer is not None:
            timer.cancel()
        self._volume_preview_active = True
        timer = Timer(
            _VOLUME_PREVIEW_SECONDS,
            self._finish_volume_preview,
            args=(generation,),
        )
        timer.daemon = True
        self._volume_preview_timer = timer
        wave_link = self._wave_link
        if wave_link is not None:
            self._set_display_feedback(self._resolve_selection(wave_link.mixes))
        timer.start()

    def _finish_volume_preview(self, generation: int | None = None) -> None:
        if generation is not None and generation != self._volume_preview_generation:
            return
        timer = self._volume_preview_timer
        self._volume_preview_timer = None
        if generation is None and timer is not None:
            timer.cancel()
        if not self._volume_preview_active:
            return
        self._volume_preview_active = False
        wave_link = self._wave_link
        if wave_link is not None:
            self._set_display_feedback(self._resolve_selection(wave_link.mixes))

    def _cancel_volume_preview(self) -> None:
        self._volume_preview_generation += 1
        timer = self._volume_preview_timer
        self._volume_preview_timer = None
        if timer is not None:
            timer.cancel()
        self._volume_preview_active = False

    def _encoder_scale_kind(self) -> str:
        if self.settings.style is MixLevelStyle.LEVEL_METER:
            return "meter"
        if self.settings.style is MixLevelStyle.VOLUME_SLIDER:
            return "volume"
        return "volume" if self._volume_preview_active else "meter"

    def _set_display_feedback(self, mix: MixState | None) -> None:
        if not self._uses_level_meter:
            return
        level = mix.level if mix is not None else 0.0
        is_muted = mix.is_muted if mix is not None else True
        common_feedback_key = (
            mix,
            round(level, 2),
            is_muted,
        )
        if self._is_encoder:
            scale_kind = self._encoder_scale_kind()
            scale_value = level if scale_kind == "volume" else self._level_meter
            feedback_key = (*common_feedback_key, scale_kind, round(scale_value, 2))
            image_data = _render_mix_display_image(
                mix,
                level,
                scale_value,
                scale_kind,
                is_muted,
            )
        else:
            if self.settings.style is MixLevelStyle.LEVEL_METER:
                scale_mode = "meter"
                scale_kind = "meter"
                scale_value = self._level_meter
            elif self.settings.style is MixLevelStyle.VOLUME_SLIDER:
                scale_mode = "volume"
                scale_kind = "volume"
                scale_value = level
            else:
                scale_mode = "combined"
                scale_kind = "meter"
                scale_value = self._level_meter
            feedback_key = (
                *common_feedback_key,
                round(self._level_meter, 2),
                self.settings.style,
            )
            image_data = _render_mix_display_image(
                mix,
                level,
                scale_value,
                scale_kind,
                is_muted,
                root_attributes=f' data-touchbar="true" data-scale-mode="{scale_mode}"',
                show_volume_marker=scale_mode == "combined",
            )
        if feedback_key == self._last_display_feedback:
            return
        self._last_display_feedback = feedback_key
        self.set_image(image_data)

    def _send_mixes_to_property_inspector(
        self,
        mixes: tuple[MixState, ...] | None = None,
    ) -> None:
        if mixes is None:
            wave_link = self._wave_link
            mixes = wave_link.mixes if wave_link is not None else ()
        self.send_typed_to_property_inspector(
            MixesMessage(
                mixes=tuple(MixOption(id=mix.id, name=mix.name) for mix in mixes),
                selected_mix_id=self.settings.mix_id or "",
            ),
            MIXES_MESSAGE_CODEC,
        )

    def _watch(self, future: Future[Any], operation: str) -> None:
        def completed(result: Future[Any]) -> None:
            try:
                result.result()
            except (CancelledError, asyncio.CancelledError):
                return
            except Exception as exc:
                logger.warning("Failed to %s: %s", operation, exc)
                self.show_alert()

        future.add_done_callback(completed)
