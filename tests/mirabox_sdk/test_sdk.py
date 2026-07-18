"""Tests for the internal typed MiraBox SDK package."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from wave_link_plugin.mirabox_sdk import (
    Controller,
    Coordinates,
    DeviceDidDisconnectEvent,
    DeviceInfo,
    DeviceSize,
    DialRotateEvent,
    GetSettingsCommand,
    KeyDownEvent,
    LogMessageCommand,
    PropertyInspectorMessage,
    SendToPluginEvent,
    SetTitleCommand,
    StreamDockConnection,
    TitleAlignment,
    TitleParameters,
    TitleParametersDidChangeEvent,
    TouchTapEvent,
    WebSocketStreamDockConnection,
    WillAppearEvent,
    parse_stream_dock_event,
)


class MiraBoxSdkPackageTests(unittest.TestCase):
    def test_does_not_import_wave_link_plugin_implementation(self) -> None:
        sdk_directory = (
            Path(__file__).resolve().parents[2] / "src" / "wave_link_plugin" / "mirabox_sdk"
        )

        for path in sdk_directory.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            with self.subTest(module=path.name):
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom):
                        self.assertLessEqual(node.level, 1)
                        self.assertFalse((node.module or "").startswith("wave_link_plugin"))
                    elif isinstance(node, ast.Import):
                        self.assertFalse(
                            any(name.name.startswith("wave_link_plugin") for name in node.names)
                        )


class StreamDockEventParsingTests(unittest.TestCase):
    def test_builds_dial_event_with_typed_payload_fields(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "dialRotate",
                "action": "action-uuid",
                "context": "dial",
                "device": "device-uuid",
                "payload": {
                    "coordinates": {"column": 2, "row": 0},
                    "settings": {"channelId": "microphone"},
                    "ticks": -3,
                    "pressed": True,
                },
            }
        )

        self.assertEqual(
            event,
            DialRotateEvent(
                action="action-uuid",
                context="dial",
                device="device-uuid",
                coordinates=Coordinates(2, 0),
                settings={"channelId": "microphone"},
                ticks=-3,
                pressed=True,
            ),
        )

    def test_wraps_property_inspector_message(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "sendToPlugin",
                "action": "action-uuid",
                "context": "button",
                "payload": {"event": "getChannels", "requestId": 7},
            }
        )

        self.assertEqual(
            event,
            SendToPluginEvent(
                action="action-uuid",
                context="button",
                message=PropertyInspectorMessage(
                    name="getChannels",
                    value={"event": "getChannels", "requestId": 7},
                ),
            ),
        )

    def test_parses_touch_tap_from_mirabox_sdk(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "touchTap",
                "action": "action-uuid",
                "context": "touch",
                "device": "device-uuid",
                "payload": {
                    "settings": {"channelId": "microphone"},
                    "coordinates": {"column": 1, "row": 0},
                    "state": 0,
                    "userDesiredState": 1,
                    "isInMultiAction": False,
                },
            }
        )

        self.assertEqual(
            event,
            TouchTapEvent(
                action="action-uuid",
                context="touch",
                device="device-uuid",
                settings={"channelId": "microphone"},
                coordinates=Coordinates(1, 0),
                state=0,
                user_desired_state=1,
                is_in_multi_action=False,
            ),
        )

    def test_parses_mirabox_controller_types(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "willAppear",
                "action": "action-uuid",
                "context": "dial",
                "payload": {"controller": "Knob"},
            }
        )

        self.assertEqual(
            event,
            WillAppearEvent(
                action="action-uuid",
                context="dial",
                controller=Controller.KNOB,
            ),
        )

    def test_builds_title_parameters_event(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "titleParametersDidChange",
                "action": "action-uuid",
                "context": "button",
                "device": "device-uuid",
                "payload": {
                    "settings": {"channelId": "microphone"},
                    "coordinates": {"column": 1, "row": 2},
                    "state": 0,
                    "title": "Microphone",
                    "titleParameters": {
                        "fontFamily": "Arial",
                        "fontSize": 12,
                        "fontStyle": "Bold",
                        "fontUnderline": False,
                        "showTitle": True,
                        "titleAlignment": "bottom",
                        "titleColor": "#ffffff",
                    },
                },
            }
        )

        self.assertEqual(
            event,
            TitleParametersDidChangeEvent(
                action="action-uuid",
                context="button",
                device="device-uuid",
                settings={"channelId": "microphone"},
                coordinates=Coordinates(1, 2),
                state=0,
                title="Microphone",
                title_parameters=TitleParameters(
                    font_family="Arial",
                    font_size=12,
                    font_style="Bold",
                    font_underline=False,
                    show_title=True,
                    alignment=TitleAlignment.BOTTOM,
                    color="#ffffff",
                ),
            ),
        )

    def test_parses_optional_device_info_on_disconnect(self) -> None:
        event = parse_stream_dock_event(
            {
                "event": "deviceDidDisconnect",
                "device": "device-uuid",
                "deviceInfo": {
                    "name": "Stream Dock",
                    "type": 0,
                    "size": {"columns": 5, "rows": 3},
                },
            }
        )

        self.assertEqual(
            event,
            DeviceDidDisconnectEvent(
                device="device-uuid",
                info=DeviceInfo(
                    name="Stream Dock",
                    type=0,
                    size=DeviceSize(columns=5, rows=3),
                ),
            ),
        )

    def test_serializes_optional_title_state(self) -> None:
        self.assertEqual(
            SetTitleCommand("button", "Microphone", target=1, state=2).to_wire(),
            {
                "event": "setTitle",
                "context": "button",
                "payload": {"title": "Microphone", "target": 1, "state": 2},
            },
        )

    def test_serializes_remaining_mirabox_sdk_commands(self) -> None:
        self.assertEqual(
            GetSettingsCommand("button").to_wire(),
            {"event": "getSettings", "context": "button"},
        )
        self.assertEqual(
            LogMessageCommand("Channel updated").to_wire(),
            {"event": "logMessage", "payload": {"message": "Channel updated"}},
        )

    def test_rejects_unknown_and_incomplete_events(self) -> None:
        self.assertIsNone(parse_stream_dock_event({"event": "unknown"}))
        self.assertIsNone(parse_stream_dock_event({"event": "keyDown", "context": "button"}))
        self.assertIsNone(
            parse_stream_dock_event(
                {
                    "event": "sendToPlugin",
                    "action": "action-uuid",
                    "context": "button",
                    "payload": "not-an-object",
                }
            )
        )


class WebSocketStreamDockConnectionTests(unittest.TestCase):
    def test_declares_stream_dock_contract(self) -> None:
        self.assertIn(StreamDockConnection, WebSocketStreamDockConnection.__mro__)

    @patch("wave_link_plugin.mirabox_sdk.connection.websocket.WebSocketApp")
    def test_translates_messages_across_websocket_boundary(self, app_factory: Mock) -> None:
        web_socket = app_factory.return_value
        listener = Mock()
        connection = WebSocketStreamDockConnection(12345)
        connection.set_listener(listener)
        incoming = (
            '{"event":"keyDown","action":"action-uuid","context":"button",'
            '"payload":{"controller":"Keypad","settings":{"channelId":"microphone"}}}'
        )

        connection._on_open(web_socket)
        with self.assertLogs("wave_link_plugin.mirabox_sdk.connection", level="INFO") as logs:
            connection._on_message(web_socket, incoming)
            connection.send(SetTitleCommand("button", "Микрофон"))

        listener.on_stream_dock_connected.assert_called_once_with()
        listener.on_stream_dock_event.assert_called_once_with(
            KeyDownEvent(
                action="action-uuid",
                context="button",
                controller=Controller.KEYPAD,
                settings={"channelId": "microphone"},
            )
        )
        self.assertEqual(
            json.loads(web_socket.send.call_args.args[0]),
            {
                "event": "setTitle",
                "context": "button",
                "payload": {"title": "Микрофон", "target": 0},
            },
        )
        self.assertIn(
            "INFO:wave_link_plugin.mirabox_sdk.connection:Stream Dock -> Plugin: " + incoming,
            logs.output,
        )
        self.assertIn(
            "INFO:wave_link_plugin.mirabox_sdk.connection:Plugin -> Stream Dock: "
            '{"event": "setTitle", "context": "button", '
            '"payload": {"title": "Микрофон", "target": 0}}',
            logs.output,
        )

    @patch("wave_link_plugin.mirabox_sdk.connection.websocket.WebSocketApp")
    def test_rejects_invalid_inbound_messages(self, app_factory: Mock) -> None:
        listener = Mock()
        connection = WebSocketStreamDockConnection(12345)
        connection.set_listener(listener)

        with self.assertLogs("wave_link_plugin.mirabox_sdk.connection", level="WARNING"):
            connection._on_message(app_factory.return_value, "not-json")
            connection._on_message(app_factory.return_value, "[]")

        listener.on_stream_dock_event.assert_not_called()

    @patch("wave_link_plugin.mirabox_sdk.connection.websocket.WebSocketApp")
    def test_delegates_connection_lifecycle(self, app_factory: Mock) -> None:
        web_socket = app_factory.return_value
        connection = WebSocketStreamDockConnection(12345)

        connection.run_forever()
        connection.close()

        web_socket.run_forever.assert_called_once_with()
        web_socket.close.assert_called_once_with()
