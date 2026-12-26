from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from mirabox_sdk import (
    JsonObject,
    PluginLaunchArguments,
    RegistrationApplicationInfo,
    RegistrationColors,
    RegistrationInfo,
    RegistrationPluginInfo,
    StreamDockApplication,
    TitleAlignment,
    TitleParametersDidChangeEvent,
)
from mirabox_sdk.testing import StreamDockHarness

from wave_link_plugin.__main__ import main
from wave_link_plugin.actions.channel_control import ChannelControlAction
from wave_link_plugin.bootstrap import build_application
from wave_link_plugin.contracts import ChannelMixState, ChannelState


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
    def setUp(self) -> None:
        service = self.enterContext(
            patch("wave_link_plugin.bootstrap.WaveLinkService", autospec=True)
        )
        self.wave_link = service.return_value
        self.wave_link.channels = (
            ChannelState(
                "microphone",
                "Microphone",
                False,
                mixes=(ChannelMixState("monitor", "Monitor", 0.5, False),),
            ),
        )
        with patch("wave_link_plugin.bootstrap.create_stream_dock_application", StreamDockHarness):
            host = build_application(launch_arguments())
        assert isinstance(host, StreamDockHarness)
        self.host = self.enterContext(host)
        self.key = {
            "action": "com.nekit678.wave-link.channel-control",
            "context": "context",
            "device": "device-uuid",
        }
        self.payload: JsonObject = {
            "settings": {"channelId": "microphone", "mixId": "monitor"},
            "coordinates": {"column": 0, "row": 0},
            "controller": "Keypad",
            "isInMultiAction": False,
        }

    def test_connection_registers_and_requests_global_settings(self) -> None:
        self.host.assert_registration()
        self.assertEqual(
            self.host.messages[1], {"event": "getGlobalSettings", "context": "plugin-uuid"}
        )

    def test_will_appear_initializes_created_action(self) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.wait_for_events(1)

        self.wave_link.add_channel_listener.assert_called_once()
        self.wave_link.refresh_channels.assert_called_once_with()
        self.host.assert_command("setState", context="context", payload={"state": 0})
        self.host.assert_command("setImage", context="context")

    def test_default_selection_preserves_unknown_settings(self) -> None:
        self.payload["settings"] = {"custom": {"value": 42}}
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.wait_for_events(1)

        self.host.assert_command(
            "setSettings",
            context="context",
            payload={
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "mute",
                "set": 1.0,
                "fading": 0.0,
                "adjust": 0.01,
                "style": "static",
                "custom": {"value": 42},
            },
        )

    def test_dispatches_key_down_to_its_action(self) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.send_event("keyDown", **self.key, payload=self.payload)
        self.host.wait_for_events(2)

        self.wave_link.toggle_channel_mix_mute.assert_called_once_with("microphone", "monitor")

    def test_decodes_received_settings_before_dispatching_to_action(self) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.payload["settings"] = {
            "channelId": "microphone",
            "mixId": "all",
            "type": "set",
            "set": 0.3,
        }
        self.host.send_event("didReceiveSettings", **self.key, payload=self.payload)
        self.host.send_event("keyDown", **self.key, payload=self.payload)
        self.host.wait_for_events(3)

        self.wave_link.set_channel_level.assert_called_once_with("microphone", 0.3, 0.0)
        self.assertEqual(self.wave_link.refresh_channels.call_count, 2)

    def test_dispatches_touch_tap_to_its_action(self) -> None:
        self.payload["controller"] = "SecondaryScreen"
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.send_event("touchTap", **self.key, payload=self.payload)
        self.host.wait_for_events(2)

        self.wave_link.toggle_channel_mix_mute.assert_called_once_with("microphone", "monitor")

    def test_invalid_settings_leave_the_previous_selection_active(self) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.send_event(
            "didReceiveSettings",
            **self.key,
            payload={**self.payload, "settings": {"mixId": "all", "set": "invalid"}},
        )
        self.host.send_event("keyDown", **self.key, payload=self.payload)
        self.host.wait_for_events(3)

        self.wave_link.refresh_channels.assert_called_once_with()
        self.wave_link.toggle_channel_mix_mute.assert_called_once_with("microphone", "monitor")

    @patch.object(ChannelControlAction, "on_title_parameters_did_change", autospec=True)
    def test_dispatches_mirabox_title_event_to_its_action(self, callback: Mock) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.send_event(
            "titleParametersDidChange",
            **self.key,
            payload={
                **self.payload,
                "title": "Microphone",
                "titleParameters": {
                    "fontFamily": "Arial",
                    "fontSize": 12,
                    "fontStyle": "Regular",
                    "fontUnderline": False,
                    "showTitle": True,
                    "titleAlignment": "bottom",
                    "titleColor": "#ffffff",
                },
            },
        )
        self.host.wait_for_events(2)

        callback.assert_called_once()
        action, event = callback.call_args.args
        self.assertIsInstance(event, TitleParametersDidChangeEvent)
        self.assertEqual(action.title, "Microphone")
        self.assertEqual(action.title_parameters, event.title_parameters)
        self.assertEqual(action.title_parameters.alignment, TitleAlignment.BOTTOM)

    def test_shutdown_releases_actions_and_stops_shared_service_once(self) -> None:
        self.host.send_event("willAppear", **self.key, payload=self.payload)
        self.host.wait_for_events(1)
        self.wave_link.start.assert_called_once_with()
        listener = self.wave_link.add_channel_listener.call_args.args[0]

        self.host.stop()
        self.host.stop()

        self.wave_link.remove_channel_listener.assert_called_once_with(listener)
        self.wave_link.stop.assert_called_once_with()
        outcome = self.host.application.shutdown_outcome
        assert outcome is not None
        self.assertTrue(outcome.successful)


class PluginCompositionTests(unittest.TestCase):
    @patch("wave_link_plugin.bootstrap.WaveLinkService", autospec=True)
    def test_bootstrap_builds_an_unstarted_application(self, service: Mock) -> None:
        application = build_application(launch_arguments())
        self.addCleanup(application.stop)

        self.assertIsInstance(application, StreamDockApplication)
        service.assert_called_once_with()
        service.return_value.start.assert_not_called()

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
