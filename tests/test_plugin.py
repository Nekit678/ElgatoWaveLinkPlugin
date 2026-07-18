from __future__ import annotations

import unittest
from unittest.mock import Mock, call, patch

from wave_link_plugin.__main__ import main
from wave_link_plugin.bootstrap import build_application
from wave_link_plugin.contracts import StreamDockListener
from wave_link_plugin.plugin import Plugin


class PluginActionLifecycleTests(unittest.TestCase):
    def test_declares_stream_dock_listener_contract(self) -> None:
        self.assertIn(StreamDockListener, Plugin.__mro__)

    @patch("wave_link_plugin.plugin.create_action")
    def test_will_appear_initializes_created_action(self, create_action: Mock) -> None:
        action = Mock()
        create_action.return_value = action
        stream_dock = Mock()
        wave_link = Mock()
        plugin = Plugin(
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={},
            stream_dock=stream_dock,
            wave_link=wave_link,
        )
        payload = {"settings": {"channelId": "microphone"}}

        plugin._create_action(
            {"action": "com.nekit678.wave-link.channel-control"},
            "context",
            payload,
        )

        self.assertIs(plugin.actions["context"], action)
        action.on_will_appear.assert_called_once_with(payload)
        stream_dock.set_listener.assert_called_once_with(plugin)

    def test_connection_registration_uses_stream_dock_boundary(self) -> None:
        stream_dock = Mock()
        plugin = Plugin(
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={},
            stream_dock=stream_dock,
            wave_link=Mock(),
        )

        plugin.on_stream_dock_connected()

        self.assertEqual(
            stream_dock.send.call_args_list,
            [
                call({"event": "registerPlugin", "uuid": "plugin-uuid"}),
                call({"event": "getGlobalSettings", "context": "plugin-uuid"}),
            ],
        )

    def test_lifecycle_uses_injected_connections(self) -> None:
        stream_dock = Mock()
        wave_link = Mock()
        plugin = Plugin(
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={},
            stream_dock=stream_dock,
            wave_link=wave_link,
        )

        plugin.run()
        plugin.stop()
        plugin.stop()

        wave_link.start.assert_called_once_with()
        stream_dock.run_forever.assert_called_once_with()
        wave_link.stop.assert_called_once_with()
        stream_dock.close.assert_called_once_with()


class PluginCompositionTests(unittest.TestCase):
    @patch("wave_link_plugin.bootstrap.WaveLinkService")
    @patch("wave_link_plugin.bootstrap.WebSocketStreamDockConnection")
    @patch("wave_link_plugin.bootstrap.Plugin")
    def test_bootstrap_composes_concrete_adapters(
        self,
        plugin_factory: Mock,
        stream_dock_factory: Mock,
        wave_link_factory: Mock,
    ) -> None:
        plugin = build_application(
            port=12345,
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={"application": {}},
        )

        stream_dock_factory.assert_called_once_with(12345)
        wave_link_factory.assert_called_once_with()
        plugin_factory.assert_called_once_with(
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={"application": {}},
            stream_dock=stream_dock_factory.return_value,
            wave_link=wave_link_factory.return_value,
        )
        self.assertIs(plugin, plugin_factory.return_value)

    @patch("wave_link_plugin.__main__.configure_logging")
    @patch("wave_link_plugin.__main__.build_application")
    def test_main_runs_bootstrapped_application(
        self,
        build_application_mock: Mock,
        _configure_logging: Mock,
    ) -> None:
        result = main(
            [
                "-port",
                "12345",
                "-pluginUUID",
                "plugin-uuid",
                "-registerEvent",
                "registerPlugin",
                "-info",
                '{"application": {}}',
            ]
        )

        self.assertEqual(result, 0)
        build_application_mock.assert_called_once_with(
            port=12345,
            plugin_uuid="plugin-uuid",
            register_event="registerPlugin",
            info={"application": {}},
        )
        build_application_mock.return_value.run.assert_called_once_with()
        build_application_mock.return_value.stop.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
