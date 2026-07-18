from __future__ import annotations

import logging
from typing import Any

from . import actions as _actions  # noqa: F401
from .action import Action
from .action_registry import create_action
from .contracts import (
    ActionDependencies,
    StreamDockConnection,
    StreamDockListener,
    WaveLinkPort,
)

logger = logging.getLogger(__name__)

_CONTEXT_EVENTS = {
    "keyDown": "on_key_down",
    "keyUp": "on_key_up",
    "dialDown": "on_dial_down",
    "dialUp": "on_dial_up",
    "dialRotate": "on_dial_rotate",
    "propertyInspectorDidAppear": "on_property_inspector_did_appear",
    "propertyInspectorDidDisappear": "on_property_inspector_did_disappear",
    "sendToPlugin": "on_send_to_plugin",
}

_GLOBAL_EVENTS = {
    "deviceDidConnect": "on_device_did_connect",
    "deviceDidDisconnect": "on_device_did_disconnect",
    "applicationDidLaunch": "on_application_did_launch",
    "applicationDidTerminate": "on_application_did_terminate",
    "systemDidWakeUp": "on_system_did_wake_up",
}


class Plugin(StreamDockListener):
    """Coordinate plugin lifecycle and dispatch Stream Dock events to actions."""

    def __init__(
        self,
        plugin_uuid: str,
        register_event: str,
        info: dict[str, Any],
        *,
        stream_dock: StreamDockConnection,
        wave_link: WaveLinkPort,
    ) -> None:
        self.actions: dict[str, Action] = {}
        self.global_settings: dict[str, Any] = {}
        self.plugin_uuid = plugin_uuid
        self.register_event = register_event
        self.info = info
        self.stream_dock = stream_dock
        self.wave_link = wave_link
        self._action_dependencies = ActionDependencies(stream_dock, wave_link)
        self._stopped = False
        self.stream_dock.set_listener(self)

    def run(self) -> None:
        logger.info("Starting Wave Link plugin")
        self.wave_link.start()
        self.stream_dock.run_forever()

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        for action in tuple(self.actions.values()):
            callback = getattr(action, "on_will_disappear", None)
            if callback is not None:
                callback()
        self.actions.clear()
        self.wave_link.stop()
        self.stream_dock.close()
        logger.info("Wave Link plugin stopped")

    def on_stream_dock_connected(self) -> None:
        self.stream_dock.send({"event": self.register_event, "uuid": self.plugin_uuid})
        self.get_global_settings()

    def on_stream_dock_event(self, data: dict[str, Any]) -> None:
        event = data.get("event")
        if not isinstance(event, str):
            logger.warning("Ignoring Stream Dock message without an event")
            return

        try:
            self._dispatch(event, data)
        except Exception:
            logger.exception("Failed to process Stream Dock event %s", event)

    def _dispatch(self, event: str, data: dict[str, Any]) -> None:
        context = data.get("context")
        payload = data.get("payload")
        if not isinstance(payload, dict):
            payload = {}

        if event == "willAppear" and isinstance(context, str):
            self._create_action(data, context, payload)
            return

        if event == "willDisappear" and isinstance(context, str):
            action = self.actions.pop(context, None)
            if action is not None:
                callback = getattr(action, "on_will_disappear", None)
                if callback is not None:
                    callback()
            return

        if event == "didReceiveGlobalSettings":
            settings = payload.get("settings") or {}
            if not isinstance(settings, dict):
                settings = {}
            self.global_settings = settings
            for action in self.actions.values():
                callback = getattr(action, "on_did_receive_global_settings", None)
                if callback is not None:
                    callback(settings)
            return

        if not isinstance(context, str):
            self._dispatch_global_event(event, data)
            return

        action = self.actions.get(context)
        if action is None:
            return

        if event == "didReceiveSettings":
            settings = payload.get("settings") or {}
            if not isinstance(settings, dict):
                settings = {}
            action.settings = settings
            callback = getattr(action, "on_did_receive_settings", None)
            if callback is not None:
                callback(settings)
            return

        handler_name = _CONTEXT_EVENTS.get(event)
        if handler_name is not None:
            callback = getattr(action, handler_name, None)
            if callback is not None:
                callback(payload)
            return

        self._dispatch_global_event(event, data)

    def _create_action(
        self,
        data: dict[str, Any],
        context: str,
        payload: dict[str, Any],
    ) -> None:
        if context in self.actions:
            return

        action_uuid = data.get("action")
        if not isinstance(action_uuid, str):
            logger.error("Cannot create action without a UUID")
            return

        action = create_action(
            action_uuid,
            context,
            self._settings_from_payload(payload),
            self._action_dependencies,
        )
        if action is None:
            logger.error("Unknown action UUID: %s", action_uuid)
            return
        self.actions[context] = action
        callback = getattr(action, "on_will_appear", None)
        if callback is not None:
            callback(payload)

    @staticmethod
    def _settings_from_payload(payload: dict[str, Any]) -> dict[str, Any]:
        settings = payload.get("settings") or {}
        return settings if isinstance(settings, dict) else {}

    def _dispatch_global_event(self, event: str, data: dict[str, Any]) -> None:
        handler_name = _GLOBAL_EVENTS.get(event)
        if handler_name is None:
            return
        for action in self.actions.values():
            callback = getattr(action, handler_name, None)
            if callback is not None:
                callback(data)

    def set_global_settings(self, settings: dict[str, Any]) -> None:
        self.global_settings = settings
        self.stream_dock.send(
            {
                "event": "setGlobalSettings",
                "context": self.plugin_uuid,
                "payload": settings,
            }
        )

    def get_global_settings(self) -> None:
        self.stream_dock.send(
            {
                "event": "getGlobalSettings",
                "context": self.plugin_uuid,
            }
        )
