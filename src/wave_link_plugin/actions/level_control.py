"""Stream Dock lifecycle and interaction shared by the three level controls."""

from __future__ import annotations

import asyncio
import logging
from abc import abstractmethod
from collections.abc import Iterator
from concurrent.futures import CancelledError, Future
from contextlib import contextmanager
from threading import RLock, Timer
from typing import Generic, TypeVar

from mirabox_sdk import (
    Action,
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    DidReceiveSettingsEvent,
    JsonObject,
    KeyDownEvent,
    OutboundCommandBusClosedError,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    SendToPluginEvent,
    TouchTapEvent,
    WillAppearEvent,
    WillDisappearEvent,
)

from ..application.selection import ChannelSelection, MixSelection, OutputSelection
from ..contracts import ActionDependencies
from ..domain.models import LevelControlType
from ..presentation.feedback import (
    LevelControlStyle,
    LevelDisplayTarget,
    MeterKey,
    display_feedback,
    key_feedback,
)
from ..presentation.rendering import render_display_image, render_key_image
from .level_control_models import LevelControlSettings

_VOLUME_PREVIEW_SECONDS = 2.0
_ENCODERS = {Controller.KNOB, Controller.ENCODER}
_Settings = TypeVar("_Settings", bound=LevelControlSettings)
_Item = TypeVar("_Item")
_Selection = TypeVar("_Selection", bound=ChannelSelection | MixSelection | OutputSelection)
_Result = TypeVar("_Result")


def _controller_for(controller: Controller, coordinates: Coordinates) -> Controller:
    # Stream Dock reports virtual Touch Bar keys as keypads outside the grid.
    if controller is Controller.KEYPAD and coordinates == Coordinates(-1, -1):
        return Controller.SECONDARY_SCREEN
    return controller


class LevelControlAction(
    Action[_Settings, ActionDependencies], Generic[_Settings, _Item, _Selection]
):
    """Own subscriptions, settings and the last feedback for one visible context."""

    _request_name: str

    def __init__(
        self,
        action: str,
        context: str,
        settings: _Settings,
        dependencies: ActionDependencies,
    ) -> None:
        super().__init__(action, context, settings, dependencies)
        self._wave_link = dependencies.wave_link
        self._logger = logging.getLogger(type(self).__module__)
        # Service callbacks and timers can overlap SDK events. Adding a listener
        # can also replay the current snapshot synchronously on this same thread.
        self._lock = RLock()
        self._visible = False
        self._controller = Controller.KEYPAD
        self._controller_override: Controller | None = None
        self._target: LevelDisplayTarget | None = None
        self._level_meter = 0.0
        self._preview_timer: Timer | None = None
        self._preview_generation = 0
        self._last_state: int | None = None
        self._last_feedback: tuple[object, ...] | None = None
        self._last_image: str | None = None
        self._inspector_visible = False
        self._last_inspector_payload: JsonObject | None = None

    def on_will_appear(self, event: WillAppearEvent) -> None:
        with self._lock:
            if self._visible:
                self.on_will_disappear()
            self._controller_override = None
            self._controller = _controller_for(event.controller, event.coordinates)
            self._visible = True
            self._last_state = None
            self._last_feedback = None
            self._last_image = None
            self.set_title("")
            self._listen(True)
            if self._uses_meter:
                self._listen_meters(True)
            self._apply_items(self._items())
            self._refresh()

    def on_will_disappear(self, _event: WillDisappearEvent | None = None) -> None:
        with self._lock:
            if not self._visible:
                return
            self._visible = False
            self._cancel_volume_preview()
            self._inspector_visible = False
            self._last_inspector_payload = None
            self._target = None
            self._listen(False)
            if self._uses_meter:
                self._listen_meters(False)

    def update_settings_from_wire(self, settings: JsonObject) -> None:
        with self._lock:
            super().update_settings_from_wire(settings)

    def on_did_receive_settings(self, event: DidReceiveSettingsEvent) -> None:
        with self._lock:
            if not self._visible:
                return
            self._cancel_volume_preview()
            if event.controller is not None:
                self._update_controller(_controller_for(event.controller, event.coordinates))
            self._apply_items(self._items())
            self._refresh()

    def on_key_down(self, event: KeyDownEvent) -> None:
        with self._lock:
            self._apply_controller(event.controller, event.coordinates)
            mode = LevelControlType.MUTE if self._uses_meter else self.settings.control_type
            self._operate(mode)

    def on_dial_down(self, event: DialDownEvent) -> None:
        with self._lock:
            self._apply_controller(event.controller, event.coordinates)
            self._operate(LevelControlType.MUTE)

    def on_touch_tap(self, event: TouchTapEvent) -> None:
        with self._lock:
            self._apply_controller(event.controller, event.coordinates)
            self._operate(LevelControlType.MUTE)

    def on_dial_rotate(self, event: DialRotateEvent) -> None:
        with self._lock:
            self._apply_controller(event.controller, event.coordinates)
            if not event.ticks:
                return
            step = max(0.01, min(0.05, abs(self.settings.adjustment)))
            ticks = max(-100, min(100, event.ticks))
            self._operate(LevelControlType.ADJUST, max(-1.0, min(1.0, step * ticks)))

    def _operate(self, mode: LevelControlType, adjustment: float | None = None) -> None:
        if not self._visible:
            return
        selection = self._resolve_selection(self._items())
        if not selection.available:
            self.show_alert()
            self._refresh()
            return
        if adjustment is not None:
            self._show_volume_preview()
        amount = self.settings.adjustment if adjustment is None else adjustment
        self._execute(selection, mode, amount)

    def _watch(self, future: Future[_Result], operation: str) -> None:
        def completed(result: Future[_Result]) -> None:
            try:
                result.result()
            except (CancelledError, asyncio.CancelledError):
                return
            except Exception as exc:
                self._logger.warning("Failed to %s: %s", operation, exc)
                with self._background_update():
                    if self._visible:
                        self.show_alert()

        future.add_done_callback(completed)

    @contextmanager
    def _background_update(self) -> Iterator[None]:
        # The SDK may close its outbound queue just before releasing the action.
        with self._lock:
            try:
                yield
            except OutboundCommandBusClosedError:
                self._logger.debug("Skipping feedback during Stream Dock shutdown")

    @property
    def _uses_meter(self) -> bool:
        return self._controller in _ENCODERS or self._controller is Controller.SECONDARY_SCREEN

    def _apply_controller(self, controller: Controller | None, coordinates: Coordinates) -> None:
        if controller is not None and self._visible:
            if self._update_controller(_controller_for(controller, coordinates)):
                self._apply_items(self._items())

    def _update_controller(self, controller: Controller) -> bool:
        controller = self._controller_override or controller
        if controller is self._controller:
            return False
        used_meter = self._uses_meter
        self._controller = controller
        self._cancel_volume_preview()
        self._last_feedback = None
        self._last_image = None
        if self._uses_meter != used_meter:
            self._level_meter = 0.0
            self._listen_meters(self._uses_meter)
        return True

    def _items_changed(self, items: tuple[_Item, ...]) -> None:
        with self._background_update():
            if self._visible:
                self._apply_items(items)

    def _apply_items(self, items: tuple[_Item, ...], *, force_inspector: bool = False) -> None:
        target = self._display_target(self._resolve_selection(items))
        if self._target is None or self._target.meter_source != target.meter_source:
            self._level_meter = 0.0
        self._target = target
        if self._last_state != target.state:
            self.set_state(target.state)
            self._last_state = target.state
        self._render()
        self._sync_inspector(items, force=force_inspector)

    def _meter_changed(self, key: MeterKey, level: float) -> None:
        with self._background_update():
            if self._uses_meter and self._target is not None and key == self._target.meter_key:
                self._level_meter = level
                self._render()

    def _render(self) -> None:
        target = self._target
        if target is None:
            return
        if self._controller is Controller.KEYPAD:
            key = key_feedback(
                target,
                control_type=self.settings.control_type,
                set_level=self.settings.set_level,
                adjustment=self.settings.adjustment,
                style=self.settings.style,
            )
            cache_key = key.cache_key
            if cache_key == self._last_feedback:
                return
            image = render_key_image(key)
        elif self._uses_meter:
            display = display_feedback(
                target,
                style=self.settings.style,
                level_meter=self._level_meter,
                volume_preview=self._preview_timer is not None,
                touchbar=self._controller is Controller.SECONDARY_SCREEN,
            )
            cache_key = display.cache_key
            if cache_key == self._last_feedback:
                return
            image = render_display_image(display)
        else:
            return
        if image != self._last_image:
            self.set_image(image)
            self._last_image = image
        self._last_feedback = cache_key

    def _show_volume_preview(self) -> None:
        if self._controller not in _ENCODERS or self.settings.style in {
            LevelControlStyle.LEVEL_METER,
            LevelControlStyle.VOLUME_SLIDER,
        }:
            return
        self._cancel_volume_preview()
        timer = Timer(
            _VOLUME_PREVIEW_SECONDS, self._finish_volume_preview, args=(self._preview_generation,)
        )
        timer.daemon = True
        self._preview_timer = timer
        timer.start()
        self._render()

    def _finish_volume_preview(self, generation: int | None = None) -> None:
        with self._background_update():
            if generation is not None and generation != self._preview_generation:
                return
            self._cancel_volume_preview()
            self._render()

    def _cancel_volume_preview(self) -> None:
        self._preview_generation += 1
        if self._preview_timer is not None:
            self._preview_timer.cancel()
            self._preview_timer = None

    def on_property_inspector_did_appear(self, _event: PropertyInspectorDidAppearEvent) -> None:
        with self._lock:
            self._inspector_visible = True
            self._sync_inspector(self._items(), force=True)

    def on_property_inspector_did_disappear(
        self, _event: PropertyInspectorDidDisappearEvent
    ) -> None:
        with self._lock:
            self._inspector_visible = False
            self._last_inspector_payload = None

    def on_send_to_plugin(self, event: SendToPluginEvent) -> None:
        with self._lock:
            if not self._visible or event.message.name != self._request_name:
                return
            requested = self._requested_controller(event)
            if requested is not None and not (
                requested is Controller.KEYPAD and self._controller is Controller.SECONDARY_SCREEN
            ):
                self._controller_override = requested
                self._update_controller(requested)
            self._apply_items(self._items(), force_inspector=True)
            self._refresh()

    def _sync_inspector(self, items: tuple[_Item, ...], *, force: bool = False) -> None:
        if not self._visible or not self._inspector_visible:
            return
        payload = self._inspector_payload(items)
        if force or payload != self._last_inspector_payload:
            self.send_to_property_inspector(payload)
            self._last_inspector_payload = payload

    @abstractmethod
    def _items(self) -> tuple[_Item, ...]: ...

    @abstractmethod
    def _refresh(self) -> None: ...

    @abstractmethod
    def _listen(self, enabled: bool) -> None: ...

    @abstractmethod
    def _listen_meters(self, enabled: bool) -> None: ...

    @abstractmethod
    def _resolve_selection(self, items: tuple[_Item, ...]) -> _Selection: ...

    @abstractmethod
    def _display_target(self, selection: _Selection) -> LevelDisplayTarget: ...

    @abstractmethod
    def _execute(
        self, selection: _Selection, mode: LevelControlType, adjustment: float
    ) -> None: ...

    @abstractmethod
    def _requested_controller(self, event: SendToPluginEvent) -> Controller | None: ...

    @abstractmethod
    def _inspector_payload(self, items: tuple[_Item, ...]) -> JsonObject: ...
