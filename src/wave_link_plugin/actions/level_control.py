"""Shared behavior for channel, mix, and output level actions."""

from __future__ import annotations

import asyncio
import logging
from abc import abstractmethod
from concurrent.futures import CancelledError, Future
from dataclasses import dataclass
from threading import Lock, Timer
from typing import Any, Generic, TypeVar

from mirabox_sdk import (
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    DidReceiveSettingsEvent,
    JsonObject,
    KeyDownEvent,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    SendToPluginEvent,
    TouchTapEvent,
    WillAppearEvent,
    WillDisappearEvent,
)

from ..action import Action
from ..contracts import ActionDependencies, WaveLinkPort
from .level_control_models import LevelControlSettings, LevelControlStyle, LevelControlType

_VOLUME_PREVIEW_SECONDS = 2.0

SettingsT = TypeVar("SettingsT", bound=LevelControlSettings)
ItemT = TypeVar("ItemT")
SelectionT = TypeVar("SelectionT")


@dataclass(frozen=True, slots=True)
class LevelDisplayTarget:
    """Normalized state used by the common key and encoder behavior."""

    level: float
    is_muted: bool
    meter_key: object | None
    cache_key: tuple[object, ...]


class LevelControlAction(
    Action[SettingsT, ActionDependencies],
    Generic[SettingsT, ItemT, SelectionT],
):
    """Template method implementation shared by all level-control actions."""

    _request_name: str
    _refresh_operation: str
    _logger: logging.Logger

    def __init__(
        self,
        action: str,
        context: str,
        settings: SettingsT,
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._wave_link_service = dependencies.wave_link
        self._wave_link: WaveLinkPort | None = None
        self._controller = Controller.KEYPAD
        self._controller_override: Controller | None = None
        self._meter_key: object | None = None
        self._level_meter = 0.0
        self._volume_preview_active = False
        self._volume_preview_generation = 0
        self._volume_preview_timer: Timer | None = None
        self._last_title: str | None = None
        self._last_state: int | None = None
        self._last_key_feedback: tuple[object, ...] | None = None
        self._last_key_image: str | None = None
        self._last_display_feedback: tuple[object, ...] | None = None
        self._property_inspector_lock = Lock()
        self._property_inspector_visible = False
        self._last_property_inspector_payload: JsonObject | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        self._controller_override = None
        self._reset_feedback_cache()
        self._update_controller(self._controller_from_event(event.controller, event.coordinates))
        self._wave_link = self._wave_link_service
        self._add_item_listener(self._wave_link)
        if self._uses_level_meter:
            self._add_meter_listener(self._wave_link)
        self._apply_items(self._items(self._wave_link))
        self._watch(self._refresh_items(self._wave_link), self._refresh_operation)

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        self._cancel_volume_preview()
        self._set_property_inspector_visible(False)
        wave_link = self._wave_link
        if wave_link is None:
            return
        self._wave_link = None
        self._remove_item_listener(wave_link)
        if self._uses_level_meter:
            self._remove_meter_listener(wave_link)

    def on_key_down(self, event: KeyDownEvent) -> None:
        self._apply_event_controller(event.controller, event.coordinates)
        if self._uses_level_meter:
            self._toggle_mute()
            return
        if self.settings.control_type is LevelControlType.SET:
            self._set_level()
        elif self.settings.control_type is LevelControlType.ADJUST:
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
        self._apply_items(self._items(wave_link))
        self._watch(self._refresh_items(wave_link), self._refresh_operation)

    def on_property_inspector_did_appear(
        self,
        _event: PropertyInspectorDidAppearEvent,
    ) -> None:
        self._set_property_inspector_visible(True)
        self._sync_property_inspector()

    def on_property_inspector_did_disappear(
        self,
        _event: PropertyInspectorDidDisappearEvent,
    ) -> None:
        self._set_property_inspector_visible(False)

    def on_send_to_plugin(self, event: SendToPluginEvent) -> None:
        if event.message.name != self._request_name:
            return
        requested_controller = self._decode_requested_controller(event)
        controller_changed = (
            requested_controller is not None
            and not (
                requested_controller is Controller.KEYPAD
                and self._controller is Controller.SECONDARY_SCREEN
            )
            and self._update_controller(requested_controller, authoritative=True)
        )
        wave_link = self._wave_link
        # The inspector may have connected after the initial list was sent.
        if controller_changed and wave_link is not None:
            self._apply_items(self._items(wave_link), force_inspector_update=True)
        else:
            self._sync_property_inspector(force=True)
        if wave_link is not None:
            self._watch(self._refresh_items(wave_link), self._refresh_operation)

    def _toggle_mute(self) -> None:
        operation = self._operation_selection()
        if operation is None:
            return
        wave_link, selection = operation
        future, description = self._toggle_mute_operation(wave_link, selection)
        self._watch(future, description)

    def _set_level(self) -> None:
        operation = self._operation_selection()
        if operation is None:
            return
        wave_link, selection = operation
        future, description = self._set_level_operation(wave_link, selection)
        self._watch(future, description)

    def _adjust_level(self, adjustment: float | None = None) -> None:
        operation = self._operation_selection()
        if operation is None:
            return
        wave_link, selection = operation
        amount = self.settings.adjustment if adjustment is None else adjustment
        future, description = self._adjust_level_operation(wave_link, selection, amount)
        self._watch(future, description)

    def _operation_selection(self) -> tuple[WaveLinkPort, SelectionT] | None:
        wave_link = self._wave_link
        if wave_link is None:
            self.show_alert()
            return None
        selection = self._resolve_selection(self._items(wave_link))
        if self._is_operable(selection):
            return wave_link, selection
        self.show_alert()
        self._watch(self._refresh_items(wave_link), self._refresh_operation)
        return None

    def _items_changed(self, items: tuple[ItemT, ...]) -> None:
        if self._wave_link is not None:
            self._apply_items(items)

    def _meter_changed(self, meter_key: object, level: float) -> None:
        wave_link = self._wave_link
        if wave_link is None or meter_key != self._meter_key:
            return
        self._level_meter = max(0.0, min(1.0, level))
        self._set_display_feedback(self._resolve_selection(self._items(wave_link)))

    def _apply_items(
        self, items: tuple[ItemT, ...], *, force_inspector_update: bool = False
    ) -> None:
        selection = self._resolve_selection(items)
        target = self._display_target(selection)
        if target.meter_key != self._meter_key:
            self._meter_key = target.meter_key
            self._level_meter = 0.0
        if self._last_title != "":
            self.set_title("")
            self._last_title = ""
        state = int(target.is_muted)
        if self._last_state != state:
            self.set_state(state)
            self._last_state = state
        self._set_key_image(selection, target)
        self._set_display_feedback(selection)
        self._sync_property_inspector(items, force=force_inspector_update)

    def _set_key_image(self, selection: SelectionT, target: LevelDisplayTarget) -> None:
        if self._controller is not Controller.KEYPAD:
            return
        feedback = (
            target.cache_key,
            target.level,
            target.is_muted,
            self.settings.control_type,
            self.settings.set_level,
            self.settings.adjustment,
            self.settings.style,
        )
        if feedback == self._last_key_feedback:
            return
        image = self._render_key_image(selection, target)
        if image != self._last_key_image:
            self.set_image(image)
        self._last_key_feedback = feedback
        self._last_key_image = image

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
        self._last_key_feedback = None
        self._last_key_image = None
        self._last_display_feedback = None
        wave_link = self._wave_link
        if wave_link is not None:
            if uses_level_meter and not used_level_meter:
                self._add_meter_listener(wave_link)
            elif used_level_meter and not uses_level_meter:
                self._remove_meter_listener(wave_link)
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
            self._apply_items(self._items(wave_link))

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
            LevelControlStyle.LEVEL_METER,
            LevelControlStyle.VOLUME_SLIDER,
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
        self._refresh_display_feedback()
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
        self._refresh_display_feedback()

    def _cancel_volume_preview(self) -> None:
        self._volume_preview_generation += 1
        timer = self._volume_preview_timer
        self._volume_preview_timer = None
        if timer is not None:
            timer.cancel()
        self._volume_preview_active = False

    def _refresh_display_feedback(self) -> None:
        wave_link = self._wave_link
        if wave_link is not None:
            self._set_display_feedback(self._resolve_selection(self._items(wave_link)))

    def _encoder_scale_kind(self) -> str:
        if self.settings.style is LevelControlStyle.LEVEL_METER:
            return "meter"
        if self.settings.style is LevelControlStyle.VOLUME_SLIDER:
            return "volume"
        return "volume" if self._volume_preview_active else "meter"

    def _set_display_feedback(self, selection: SelectionT) -> None:
        if not self._uses_level_meter:
            return
        target = self._display_target(selection)
        common_feedback_key = (
            *target.cache_key,
            round(target.level, 2),
            target.is_muted,
        )
        if self._is_encoder:
            scale_kind = self._encoder_scale_kind()
            scale_value = target.level if scale_kind == "volume" else self._level_meter
            feedback_key = (*common_feedback_key, scale_kind, round(scale_value, 2))
            root_attributes = ""
            show_volume_marker = False
        else:
            if self.settings.style is LevelControlStyle.LEVEL_METER:
                scale_mode = "meter"
                scale_kind = "meter"
                scale_value = self._level_meter
            elif self.settings.style is LevelControlStyle.VOLUME_SLIDER:
                scale_mode = "volume"
                scale_kind = "volume"
                scale_value = target.level
            else:
                scale_mode = "combined"
                scale_kind = "meter"
                scale_value = self._level_meter
            feedback_key = (
                *common_feedback_key,
                round(self._level_meter, 2),
                self.settings.style,
            )
            root_attributes = f' data-touchbar="true" data-scale-mode="{scale_mode}"'
            show_volume_marker = scale_mode == "combined"
        if feedback_key == self._last_display_feedback:
            return
        image_data = self._render_display_image(
            selection,
            target,
            scale_value,
            scale_kind,
            root_attributes=root_attributes,
            show_volume_marker=show_volume_marker,
        )
        self.set_image(image_data)
        self._last_display_feedback = feedback_key

    def _reset_feedback_cache(self) -> None:
        self._last_title = None
        self._last_state = None
        self._last_key_feedback = None
        self._last_key_image = None
        self._last_display_feedback = None

    def _set_property_inspector_visible(self, visible: bool) -> None:
        with self._property_inspector_lock:
            self._property_inspector_visible = visible
            self._last_property_inspector_payload = None

    def _sync_property_inspector(
        self,
        items: tuple[ItemT, ...] | None = None,
        *,
        force: bool = False,
    ) -> None:
        # Wave Link callbacks can run while Stream Dock is sending the initial list.
        with self._property_inspector_lock:
            if not self._property_inspector_visible:
                return
            if items is None:
                wave_link = self._wave_link
                items = self._items(wave_link) if wave_link is not None else ()
            wire_payload = self._property_inspector_payload(items)
            if not force and wire_payload == self._last_property_inspector_payload:
                return
            self.send_to_property_inspector(wire_payload)
            self._last_property_inspector_payload = wire_payload

    def _watch(self, future: Future[Any], operation: str) -> None:
        def completed(result: Future[Any]) -> None:
            try:
                result.result()
            except (CancelledError, asyncio.CancelledError):
                return
            except Exception as exc:
                self._logger.warning("Failed to %s: %s", operation, exc)
                self.show_alert()

        future.add_done_callback(completed)

    @abstractmethod
    def _items(self, wave_link: WaveLinkPort) -> tuple[ItemT, ...]: ...

    @abstractmethod
    def _refresh_items(self, wave_link: WaveLinkPort) -> Future[tuple[ItemT, ...]]: ...

    @abstractmethod
    def _add_item_listener(self, wave_link: WaveLinkPort) -> None: ...

    @abstractmethod
    def _remove_item_listener(self, wave_link: WaveLinkPort) -> None: ...

    @abstractmethod
    def _add_meter_listener(self, wave_link: WaveLinkPort) -> None: ...

    @abstractmethod
    def _remove_meter_listener(self, wave_link: WaveLinkPort) -> None: ...

    @abstractmethod
    def _decode_requested_controller(self, event: SendToPluginEvent) -> Controller | None: ...

    @abstractmethod
    def _resolve_selection(self, items: tuple[ItemT, ...]) -> SelectionT: ...

    @abstractmethod
    def _is_operable(self, selection: SelectionT) -> bool: ...

    @abstractmethod
    def _display_target(self, selection: SelectionT) -> LevelDisplayTarget: ...

    @abstractmethod
    def _render_key_image(
        self,
        selection: SelectionT,
        target: LevelDisplayTarget,
    ) -> str: ...

    @abstractmethod
    def _render_display_image(
        self,
        selection: SelectionT,
        target: LevelDisplayTarget,
        scale_value: float,
        scale_kind: str,
        *,
        root_attributes: str = "",
        show_volume_marker: bool = False,
    ) -> str: ...

    @abstractmethod
    def _property_inspector_payload(self, items: tuple[ItemT, ...]) -> JsonObject: ...

    @abstractmethod
    def _toggle_mute_operation(
        self,
        wave_link: WaveLinkPort,
        selection: SelectionT,
    ) -> tuple[Future[Any], str]: ...

    @abstractmethod
    def _set_level_operation(
        self,
        wave_link: WaveLinkPort,
        selection: SelectionT,
    ) -> tuple[Future[Any], str]: ...

    @abstractmethod
    def _adjust_level_operation(
        self,
        wave_link: WaveLinkPort,
        selection: SelectionT,
        adjustment: float,
    ) -> tuple[Future[Any], str]: ...
