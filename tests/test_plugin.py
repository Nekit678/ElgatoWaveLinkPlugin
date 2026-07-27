from __future__ import annotations

import unittest
from unittest.mock import Mock, call, patch

from mirabox_sdk import (
    Controller,
    Coordinates,
    DidReceiveSettingsEvent,
    GetGlobalSettingsCommand,
    KeyDownEvent,
    PluginLaunchArguments,
    RegisterPluginCommand,
    RegistrationApplicationInfo,
    RegistrationColors,
    RegistrationInfo,
    RegistrationPluginInfo,
    StreamDockListener,
    TitleAlignment,
    TitleParameters,
    TitleParametersDidChangeEvent,
    TouchTapEvent,
    WillAppearEvent,
)

from wave_link_plugin.__main__ import main
from wave_link_plugin.action_registry import ACTION_REGISTRY
from wave_link_plugin.bootstrap import build_application
from wave_link_plugin.plugin import Plugin


def launch_arguments() -> PluginLaunchArguments:
    return PluginLaunchArguments(
        port=12345,
        plugin_uuid="plugin-uuid",
        register_event="registerPlugin",
        info=RegistrationInfo(
            application=RegistrationApplicationInfo(
                language="en",
                platform="windows",
                platform_version="11",
                version="2.10",
            ),
            colors=RegistrationColors(),
            device_pixel_ratio=1.0,
            devices=(),
            plugin=RegistrationPluginInfo(uuid="plugin-uuid", version="0.1.0"),
        ),
    )


REGISTRATION_INFO_JSON = (
    '{"application":{"language":"en","platform":"windows",'
    '"platformVersion":"11","version":"2.10"},"colors":{},'
    '"devicePixelRatio":1,"devices":[],"plugin":'
    '{"uuid":"plugin-uuid","version":"0.1.0"}}'
)


class PluginActionLifecycleTests(unittest.TestCase):
    @staticmethod
    def plugin_with_action(action: Mock) -> Plugin:
        plugin = Plugin(
            launch_arguments=launch_arguments(),
            stream_dock=Mock(),
            wave_link=Mock(),
        )
        event = WillAppearEvent(
            action="action-uuid",
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            controller=Controller.KEYPAD,
            is_in_multi_action=False,
        )
        with patch.object(ACTION_REGISTRY, "create", return_value=action):
            plugin.on_stream_dock_event(event)
        action.reset_mock()
        return plugin

    def test_declares_stream_dock_listener_contract(self) -> None:
        self.assertIn(StreamDockListener, Plugin.__mro__)

    @patch.object(ACTION_REGISTRY, "create")
    def test_will_appear_initializes_created_action(self, create_action: Mock) -> None:
        action = Mock()
        create_action.return_value = action
        stream_dock = Mock()
        wave_link = Mock()
        plugin = Plugin(
            launch_arguments=launch_arguments(),
            stream_dock=stream_dock,
            wave_link=wave_link,
        )
        event = WillAppearEvent(
            action="com.nekit678.wave-link.channel-control",
            context="context",
            device="device-uuid",
            settings={"channelId": "microphone"},
            coordinates=Coordinates(0, 0),
            controller=Controller.KEYPAD,
            is_in_multi_action=False,
        )

        plugin.on_stream_dock_event(event)

        self.assertIs(plugin.actions["context"], action)
        action.on_will_appear.assert_called_once_with(event)
        stream_dock.set_listener.assert_called_once_with(plugin)

    def test_connection_registration_uses_stream_dock_boundary(self) -> None:
        stream_dock = Mock()
        plugin = Plugin(
            launch_arguments=launch_arguments(),
            stream_dock=stream_dock,
            wave_link=Mock(),
        )

        plugin.on_stream_dock_connected()

        self.assertEqual(
            stream_dock.send.call_args_list,
            [
                call(RegisterPluginCommand("registerPlugin", "plugin-uuid")),
                call(GetGlobalSettingsCommand("plugin-uuid")),
            ],
        )

    def test_dispatches_event_object_to_its_action(self) -> None:
        action = Mock()
        plugin = self.plugin_with_action(action)
        event = KeyDownEvent(
            action="action-uuid",
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            is_in_multi_action=False,
        )

        plugin.on_stream_dock_event(event)

        action.on_key_down.assert_called_once_with(event)

    def test_decodes_received_settings_before_dispatching_to_action(self) -> None:
        action = Mock()
        plugin = self.plugin_with_action(action)
        event = DidReceiveSettingsEvent(
            action="action-uuid",
            context="context",
            device="device-uuid",
            settings={"channelId": "microphone"},
            coordinates=Coordinates(0, 0),
            is_in_multi_action=False,
        )

        plugin.on_stream_dock_event(event)

        self.assertEqual(
            action.method_calls,
            [
                call.update_settings_from_wire(event.settings),
                call.on_did_receive_settings(event),
            ],
        )

    def test_dispatches_touch_tap_to_its_action(self) -> None:
        action = Mock()
        plugin = self.plugin_with_action(action)
        event = TouchTapEvent(
            action="action-uuid",
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            is_in_multi_action=False,
        )

        plugin.on_stream_dock_event(event)

        action.on_touch_tap.assert_called_once_with(event)

    def test_dispatches_mirabox_title_event_to_its_action(self) -> None:
        action = Mock()
        plugin = self.plugin_with_action(action)
        event = TitleParametersDidChangeEvent(
            action="action-uuid",
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            title="Microphone",
            title_parameters=TitleParameters(
                font_family="Arial",
                font_size=12,
                font_style="Regular",
                font_underline=False,
                show_title=True,
                alignment=TitleAlignment.BOTTOM,
                color="#ffffff",
            ),
        )

        plugin.on_stream_dock_event(event)

        self.assertEqual(action.title, "Microphone")
        self.assertEqual(action.title_parameters, event.title_parameters)
        action.on_title_parameters_did_change.assert_called_once_with(event)

    def test_lifecycle_uses_injected_connections(self) -> None:
        stream_dock = Mock()
        wave_link = Mock()
        plugin = Plugin(
            launch_arguments=launch_arguments(),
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
    @patch("wave_link_plugin.bootstrap.create_experimental_stream_dock_connection")
    @patch("wave_link_plugin.bootstrap.Plugin")
    def test_bootstrap_composes_concrete_adapters(
        self,
        plugin_factory: Mock,
        stream_dock_factory: Mock,
        wave_link_factory: Mock,
    ) -> None:
        arguments = launch_arguments()

        plugin = build_application(arguments)

        stream_dock_factory.assert_called_once_with(12345)
        wave_link_factory.assert_called_once_with()
        plugin_factory.assert_called_once_with(
            launch_arguments=arguments,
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
                REGISTRATION_INFO_JSON,
            ]
        )

        self.assertEqual(result, 0)
        build_application_mock.assert_called_once_with(launch_arguments())
        build_application_mock.return_value.run.assert_called_once_with()
        build_application_mock.return_value.stop.assert_called_once_with()

    @patch("wave_link_plugin.__main__.configure_logging")
    @patch("wave_link_plugin.__main__.build_application")
    def test_main_rejects_invalid_typed_registration_info(
        self,
        build_application_mock: Mock,
        _configure_logging: Mock,
    ) -> None:
        with self.assertLogs("wave_link_plugin.__main__", level="ERROR") as logs:
            result = main(
                [
                    "-port",
                    "12345",
                    "-pluginUUID",
                    "plugin-uuid",
                    "-registerEvent",
                    "registerPlugin",
                    "-info",
                    '{"application":{}}',
                ]
            )

        self.assertEqual(result, 2)
        build_application_mock.assert_not_called()
        self.assertTrue(any("$.application.language" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
