"""Serialize SDK callbacks and Wave Link updates for one visible action."""

from __future__ import annotations

import asyncio
import logging
from abc import abstractmethod
from collections.abc import Callable, Iterator
from concurrent.futures import CancelledError, Future
from contextlib import contextmanager
from threading import RLock
from typing import Generic, TypeVar

from mirabox_sdk import (
    Action,
    JsonObject,
    OutboundCommandBusClosedError,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
)

from ..contracts import ActionDependencies

_Settings = TypeVar("_Settings")
_Snapshot = TypeVar("_Snapshot")
_Result = TypeVar("_Result")


class WaveLinkAction(Action[_Settings, ActionDependencies], Generic[_Settings, _Snapshot]):
    """Share command completion and Property Inspector delivery across action types."""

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
        self._inspector_visible = False
        self._last_inspector_payload: JsonObject | None = None

    def update_settings_from_wire(self, settings: JsonObject) -> None:
        with self._lock:
            super().update_settings_from_wire(settings)

    def _watch(
        self,
        future: Future[_Result],
        operation: str,
        on_success: Callable[[_Result], None] | None = None,
    ) -> None:
        def completed(result: Future[_Result]) -> None:
            try:
                value = result.result()
            except (CancelledError, asyncio.CancelledError):
                return
            except Exception as exc:
                self._logger.warning("Failed to %s: %s", operation, exc)
                with self._background_update():
                    if self._visible:
                        self.show_alert()
                return
            if on_success is not None:
                with self._background_update():
                    if self._visible:
                        on_success(value)

        future.add_done_callback(completed)

    @contextmanager
    def _background_update(self) -> Iterator[None]:
        # The SDK may close its outbound queue just before releasing the action.
        with self._lock:
            try:
                yield
            except OutboundCommandBusClosedError:
                self._logger.debug("Skipping feedback during Stream Dock shutdown")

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

    def _sync_inspector(self, items: _Snapshot, *, force: bool = False) -> None:
        if not self._visible or not self._inspector_visible:
            return
        payload = self._inspector_payload(items)
        if force or payload != self._last_inspector_payload:
            self.send_to_property_inspector(payload)
            self._last_inspector_payload = payload

    @abstractmethod
    def _items(self) -> _Snapshot: ...

    @abstractmethod
    def _inspector_payload(self, items: _Snapshot) -> JsonObject: ...
