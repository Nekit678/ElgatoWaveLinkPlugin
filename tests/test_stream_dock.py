from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from wave_link_plugin.contracts import StreamDockConnection
from wave_link_plugin.stream_dock import WebSocketStreamDockConnection


class WebSocketStreamDockConnectionTests(unittest.TestCase):
    def test_declares_stream_dock_contract(self) -> None:
        self.assertIn(StreamDockConnection, WebSocketStreamDockConnection.__mro__)

    @patch("wave_link_plugin.stream_dock.websocket.WebSocketApp")
    def test_translates_messages_across_websocket_boundary(self, app_factory: Mock) -> None:
        web_socket = app_factory.return_value
        listener = Mock()
        connection = WebSocketStreamDockConnection(12345)
        connection.set_listener(listener)

        connection._on_open(web_socket)
        with self.assertLogs("wave_link_plugin.stream_dock", level="INFO") as logs:
            connection._on_message(web_socket, '{"event":"keyDown","context":"button"}')
            connection.send({"event": "setTitle", "payload": {"title": "Микрофон"}})

        listener.on_stream_dock_connected.assert_called_once_with()
        listener.on_stream_dock_event.assert_called_once_with(
            {"event": "keyDown", "context": "button"}
        )
        self.assertEqual(
            json.loads(web_socket.send.call_args.args[0]),
            {"event": "setTitle", "payload": {"title": "Микрофон"}},
        )
        self.assertIn(
            "INFO:wave_link_plugin.stream_dock:Stream Dock -> Plugin: "
            '{"event":"keyDown","context":"button"}',
            logs.output,
        )
        self.assertIn(
            "INFO:wave_link_plugin.stream_dock:Plugin -> Stream Dock: "
            '{"event": "setTitle", "payload": {"title": "Микрофон"}}',
            logs.output,
        )

    @patch("wave_link_plugin.stream_dock.websocket.WebSocketApp")
    def test_rejects_invalid_inbound_messages(self, app_factory: Mock) -> None:
        listener = Mock()
        connection = WebSocketStreamDockConnection(12345)
        connection.set_listener(listener)

        with self.assertLogs("wave_link_plugin.stream_dock", level="WARNING"):
            connection._on_message(app_factory.return_value, "not-json")
            connection._on_message(app_factory.return_value, "[]")

        listener.on_stream_dock_event.assert_not_called()

    @patch("wave_link_plugin.stream_dock.websocket.WebSocketApp")
    def test_delegates_connection_lifecycle(self, app_factory: Mock) -> None:
        web_socket = app_factory.return_value
        connection = WebSocketStreamDockConnection(12345)

        connection.run_forever()
        connection.close()

        web_socket.run_forever.assert_called_once_with()
        web_socket.close.assert_called_once_with()
