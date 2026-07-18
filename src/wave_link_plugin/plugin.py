from __future__ import annotations

import logging
from typing import Any

from . import actions as _actions  # noqa: F401
from .action import Action
from .action_registry import create_action
from .contracts import (
    ActionDependencies,
    WaveLinkPort,
)
from .mirabox_sdk import (
    ActionEvent,
    ApplicationDidLaunchEvent,
    ApplicationDidTerminateEvent,
    DeviceDidConnectEvent,
    DeviceDidDisconnectEvent,
    DialDownEvent,
    DialRotateEvent,
    DialUpEvent,
    DidReceiveGlobalSettingsEvent,
    DidReceiveSettingsEvent,
    GetGlobalSettingsCommand,
    JsonCodecDecodeError,
    JsonObject,
    KeyDownEvent,
    KeyUpEvent,
    PluginLaunchArguments,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    RegisterPluginCommand,
    SendToPluginEvent,
    SetGlobalSettingsCommand,
    StreamDockConnection,
    StreamDockEvent,
    StreamDockListener,
    SystemDidWakeUpEvent,
    TitleParametersDidChangeEvent,
    TouchTapEvent,
    WillAppearEvent,
    WillDisappearEvent,
)

logger = logging.getLogger(__name__)


class Plugin(StreamDockListener):
    """Coordinate plugin lifecycle and dispatch Stream Dock events to actions."""

    def __init__(
        self,
        launch_arguments: PluginLaunchArguments,
        *,
        stream_dock: StreamDockConnection,
        wave_link: WaveLinkPort,
    ) -> None:
        self.actions: dict[str, Action[Any]] = {}
        self.global_settings: JsonObject = {}
        self.launch_arguments = launch_arguments
        self.plugin_uuid = launch_arguments.plugin_uuid
        self.register_event = launch_arguments.register_event
        self.info = launch_arguments.info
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
            action.on_will_disappear()
        self.actions.clear()
        self.wave_link.stop()
        self.stream_dock.close()
        logger.info("Wave Link plugin stopped")

    def on_stream_dock_connected(self) -> None:
        self.stream_dock.send(RegisterPluginCommand(self.register_event, self.plugin_uuid))
        self.get_global_settings()

    def on_stream_dock_event(self, event: StreamDockEvent) -> None:
        try:
            self._dispatch(event)
        except Exception:
            logger.exception("Failed to process Stream Dock event %s", event.event_name)

    def _dispatch(self, event: StreamDockEvent) -> None:
        if isinstance(event, WillAppearEvent):
            self._create_action(event)
            return

        if isinstance(event, WillDisappearEvent):
            action = self.actions.pop(event.context, None)
            if action is not None:
                action.on_will_disappear(event)
            return

        if isinstance(event, DidReceiveGlobalSettingsEvent):
            self.global_settings = event.settings
            for action in self.actions.values():
                action.on_did_receive_global_settings(event)
            return

        if not isinstance(event, ActionEvent):
            self._dispatch_global_event(event)
            return

        action = self.actions.get(event.context)
        if action is None:
            return

        if isinstance(event, DidReceiveSettingsEvent):
            try:
                action.update_settings_from_wire(event.settings)
            except JsonCodecDecodeError as exc:
                raise JsonCodecDecodeError(
                    exc.reason,
                    event_name=event.event_name,
                    path=("payload", "settings", *exc.path),
                ) from exc
            action.on_did_receive_settings(event)
            return

        if isinstance(event, TitleParametersDidChangeEvent):
            action.title = event.title
            action.title_parameters = event.title_parameters
            action.on_title_parameters_did_change(event)
            return

        self._dispatch_action_event(action, event)

    def _create_action(self, event: WillAppearEvent) -> None:
        if event.context in self.actions:
            return

        try:
            action = create_action(
                event.action,
                event.context,
                event.settings,
                self._action_dependencies,
            )
        except JsonCodecDecodeError as exc:
            raise JsonCodecDecodeError(
                exc.reason,
                event_name=event.event_name,
                path=("payload", "settings", *exc.path),
            ) from exc
        if action is None:
            logger.error("Unknown action UUID: %s", event.action)
            return
        self.actions[event.context] = action
        action.on_will_appear(event)

    @staticmethod
    def _dispatch_action_event(action: Action[Any], event: ActionEvent) -> None:
        if isinstance(event, KeyDownEvent):
            action.on_key_down(event)
        elif isinstance(event, KeyUpEvent):
            action.on_key_up(event)
        elif isinstance(event, TouchTapEvent):
            action.on_touch_tap(event)
        elif isinstance(event, DialDownEvent):
            action.on_dial_down(event)
        elif isinstance(event, DialUpEvent):
            action.on_dial_up(event)
        elif isinstance(event, DialRotateEvent):
            action.on_dial_rotate(event)
        elif isinstance(event, PropertyInspectorDidAppearEvent):
            action.on_property_inspector_did_appear(event)
        elif isinstance(event, PropertyInspectorDidDisappearEvent):
            action.on_property_inspector_did_disappear(event)
        elif isinstance(event, SendToPluginEvent):
            action.on_send_to_plugin(event)

    def _dispatch_global_event(self, event: StreamDockEvent) -> None:
        for action in self.actions.values():
            if isinstance(event, DeviceDidConnectEvent):
                action.on_device_did_connect(event)
            elif isinstance(event, DeviceDidDisconnectEvent):
                action.on_device_did_disconnect(event)
            elif isinstance(event, ApplicationDidLaunchEvent):
                action.on_application_did_launch(event)
            elif isinstance(event, ApplicationDidTerminateEvent):
                action.on_application_did_terminate(event)
            elif isinstance(event, SystemDidWakeUpEvent):
                action.on_system_did_wake_up(event)

    def set_global_settings(self, settings: JsonObject) -> None:
        self.global_settings = settings
        self.stream_dock.send(SetGlobalSettingsCommand(self.plugin_uuid, settings))

    def get_global_settings(self) -> None:
        self.stream_dock.send(GetGlobalSettingsCommand(self.plugin_uuid))
