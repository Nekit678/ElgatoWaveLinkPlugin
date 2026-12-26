from __future__ import annotations

import base64
import unittest
from concurrent.futures import Future
from dataclasses import replace
from typing import Any
from unittest.mock import Mock, call, patch

from mirabox_sdk import (
    Action,
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    DidReceiveSettingsEvent,
    JsonCodecDecodeError,
    JsonObject,
    KeyDownEvent,
    OutboundCommandBusClosedError,
    TouchTapEvent,
    WillAppearEvent,
)
from mirabox_sdk.testing import FakeStreamDockSender

from wave_link_plugin.application.ports import WaveLinkPort
from wave_link_plugin.bootstrap import ACTION_REGISTRY
from wave_link_plugin.contracts import ActionDependencies
from wave_link_plugin.domain.models import ChannelMixState, ChannelState, MixState, OutputState

_Action = Action[Any, ActionDependencies]


def event_fields(action: _Action) -> dict[str, Any]:
    return {
        "action": action.action,
        "context": action.context,
        "device": "device",
        "settings": action.settings_codec.encode(action.settings),
        "coordinates": Coordinates(0, 0),
    }


class ActionControlsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sender = FakeStreamDockSender()
        self.service = Mock(spec=WaveLinkPort)
        self.stream = ChannelMixState("stream", "Stream", 0.6, False)
        self.mic = ChannelState("mic", "Mic", False, mixes=(self.stream,), level=0.3)
        self.service.channels = (self.mic,)
        self.service.mixes = (MixState("stream", "Stream", 0.45, False),)
        self.service.outputs = (
            OutputState("dock", "phones", "Headphones", 0.2, True),
            OutputState("dock", "line", "Line Out", 0.7, False),
        )

    def appear(
        self,
        name: str,
        settings: JsonObject,
        controller: Controller = Controller.KEYPAD,
        *,
        context: str = "key",
    ) -> _Action:
        action = ACTION_REGISTRY.create(
            f"com.nekit678.wave-link.{name}",
            context,
            settings,
            ActionDependencies(self.sender, self.service),
        )
        assert action is not None
        self.addCleanup(action.on_will_disappear)
        action.on_will_appear(
            WillAppearEvent(**event_fields(action), controller=controller, is_in_multi_action=False)
        )
        return action

    def images(self, context: str = "key") -> list[str]:
        images = []
        for message in self.sender.messages:
            if message["event"] == "setImage" and message["context"] == context:
                payload = message["payload"]
                assert isinstance(payload, dict) and isinstance(payload["image"], str)
                images.append(base64.b64decode(payload["image"].split(",", 1)[1]).decode())
        return images

    @staticmethod
    def press(action: _Action) -> None:
        action.on_key_down(KeyDownEvent(**event_fields(action), is_in_multi_action=False))

    def test_key_commands_address_only_the_resolved_target(self) -> None:
        targets: tuple[tuple[str, JsonObject, str, tuple[str, ...]], ...] = (
            ("channel-control", {"channelId": "mic", "mixId": "all"}, "channel", ("mic",)),
            ("channel-control", {}, "channel_mix", ("mic", "stream")),
            ("mix-level", {}, "mix", ("stream",)),
            ("output-level", {"outputId": "line"}, "output", ("dock", "line")),
        )
        for name, ids, target, args in targets:
            for mode, method, values in (
                ("mute", f"toggle_{target}_mute", ()),
                ("set", f"set_{target}_level", (0.25, 1.5)),
                ("adjust", f"adjust_{target}_level", (-0.05,)),
            ):
                with self.subTest(target=target, mode=mode):
                    settings: JsonObject = {
                        **ids,
                        "type": mode,
                        "set": 0.25,
                        "fading": 1.5,
                        "adjust": -0.05,
                    }
                    action = self.appear(name, settings)
                    self.service.reset_mock()
                    self.press(action)
                    self.assertEqual(
                        self.service.method_calls, [getattr(call, method)(*args, *values)]
                    )
                    action.on_will_disappear()

    def test_missing_pair_does_not_use_global_meter_or_control_until_it_returns(self) -> None:
        self.service.channels = (replace(self.mic, mixes=()),)
        action = self.appear(
            "channel-control", {"channelId": "mic", "mixId": "stream"}, Controller.KNOB
        )
        meter = self.service.add_channel_meter_listener.call_args.args[0]
        meter("mic", None, 0.8)
        self.assertEqual(len(self.images()), 1)
        self.assertIn('data-mix-unavailable="true"', self.images()[-1])
        self.service.reset_mock()
        self.press(action)
        self.assertEqual(self.service.method_calls, [call.refresh_channels()])
        self.assertEqual(self.sender.messages[-1]["event"], "showAlert")

        self.service.channels = (self.mic,)
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(**event_fields(action), is_in_multi_action=False)
        )
        self.press(action)
        self.service.toggle_channel_mix_mute.assert_called_once_with("mic", "stream")
        self.assertNotIn("unavailable", self.images()[-1])
        self.assertNotIn("setSettings", [message["event"] for message in self.sender.messages])

    def test_settings_change_resets_meter_and_rejects_an_invalid_replacement(self) -> None:
        action = self.appear("output-level", {"outputId": "phones"}, Controller.KNOB)
        meter = self.service.add_output_meter_listener.call_args.args[0]
        meter("phones", 0.9)
        self.assertIn('data-scale-value="90"', self.images()[-1])

        action.update_settings_from_wire({"outputDeviceId": "dock", "outputId": "line"})
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(**event_fields(action), is_in_multi_action=False)
        )
        self.assertIn('data-scale-value="0"', self.images()[-1])
        self.assertIn(">Line Out</text>", self.images()[-1])
        before = self.sender.messages
        meter("phones", 0.8)
        self.assertEqual(self.sender.messages, before)
        with self.assertRaises(JsonCodecDecodeError):
            action.update_settings_from_wire({"outputId": "phones", "set": "loud"})
        self.press(action)
        self.service.toggle_output_mute.assert_called_once_with("dock", "line")

    def test_switching_devices_resets_the_meter_even_with_the_same_output_id(self) -> None:
        dock = self.service.outputs[0]
        usb = replace(dock, device_id="usb", name="USB Headphones")
        self.service.outputs = (dock, usb)
        action = self.appear(
            "output-level", {"outputDeviceId": "dock", "outputId": "phones"}, Controller.KNOB
        )
        meter = self.service.add_output_meter_listener.call_args.args[0]
        meter("phones", 0.9)
        self.assertIn('data-scale-value="90"', self.images()[-1])

        action.update_settings_from_wire({"outputDeviceId": "usb", "outputId": "phones"})
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(**event_fields(action), is_in_multi_action=False)
        )
        self.assertIn(">USB Headphones</text>", self.images()[-1])
        self.assertIn('data-scale-value="0"', self.images()[-1])
        meter("phones", 0.4)
        self.assertIn('data-scale-value="40"', self.images()[-1])
        self.press(action)
        self.service.toggle_output_mute.assert_called_once_with("usb", "phones")

    def test_independent_contexts_filter_meters_and_ignore_duplicate_snapshots(self) -> None:
        first = self.appear("channel-control", {"mixId": "all"}, Controller.SECONDARY_SCREEN)
        second = self.appear("channel-control", {"type": "set"}, Controller.ENCODER, context="dial")
        for listener in self.service.add_channel_listener.call_args_list:
            listener.args[0](self.service.channels)
        self.assertEqual((len(self.images()), len(self.images("dial"))), (1, 1))
        for listener in self.service.add_channel_meter_listener.call_args_list:
            listener.args[0]("mic", "stream", 0.75)
            listener.args[0]("mic", "stream", 0.751)
        self.assertEqual((len(self.images()), len(self.images("dial"))), (1, 2))
        self.assertIn('data-scale-value="75"', self.images("dial")[-1])
        self.press(first)
        second.on_dial_down(DialDownEvent(**event_fields(second), controller=Controller.ENCODER))
        second.on_touch_tap(TouchTapEvent(**event_fields(second), is_in_multi_action=False))
        self.service.toggle_channel_mute.assert_called_once_with("mic")
        self.assertEqual(
            self.service.toggle_channel_mix_mute.call_args_list, [call("mic", "stream")] * 2
        )

    @patch("wave_link_plugin.actions.level_control.Timer")
    def test_encoder_rotation_caps_steps_and_only_latest_timer_restores_meter(
        self, timer: Mock
    ) -> None:
        action = self.appear("mix-level", {"adjust": -0.1}, Controller.KNOB)
        meter = self.service.add_mix_meter_listener.call_args.args[0]
        for ticks in (0, 2, -500):
            action.on_dial_rotate(
                DialRotateEvent(**event_fields(action), ticks=ticks, pressed=False)
            )
        self.assertEqual(
            self.service.adjust_mix_level.call_args_list,
            [call("stream", 0.1), call("stream", -1.0)],
        )
        self.assertEqual(timer.call_count, 2)
        old, current = timer.call_args_list
        self.assertEqual(current.args[0], 2.0)
        meter("stream", 0.73)
        old.args[1](*old.kwargs["args"])
        self.assertIn('data-volume-slider="true"', self.images()[-1])
        current.args[1](*current.kwargs["args"])
        self.assertIn('data-scale-value="73"', self.images()[-1])

    @patch("wave_link_plugin.actions.level_control.Timer")
    def test_disappearance_releases_listeners_and_ignores_late_callbacks(self, timer: Mock) -> None:
        pending: Future[OutputState] = Future()
        self.service.adjust_output_level.return_value = pending
        action = self.appear("output-level", {"adjust": 0.0}, Controller.KNOB)
        snapshot = self.service.add_output_listener.call_args.args[0]
        meter = self.service.add_output_meter_listener.call_args.args[0]
        action.on_dial_rotate(DialRotateEvent(**event_fields(action), ticks=-1, pressed=False))
        self.service.adjust_output_level.assert_called_once_with("dock", "phones", -0.01)
        action.on_will_disappear()
        timer.return_value.cancel.assert_called_once_with()
        self.service.remove_output_listener.assert_called_once_with(snapshot)
        self.service.remove_output_meter_listener.assert_called_once_with(meter)
        before = self.sender.messages
        timer.call_args.args[1](*timer.call_args.kwargs["args"])
        snapshot(())
        meter("phones", 0.55)
        with self.assertLogs("wave_link_plugin.actions", "WARNING"):
            pending.set_exception(ConnectionError("offline"))
        self.assertEqual(self.sender.messages, before)

    def test_background_update_during_sdk_shutdown_does_not_escape_to_service(self) -> None:
        self.appear("mix-level", {}, Controller.KNOB)
        meter = self.service.add_mix_meter_listener.call_args.args[0]
        with patch.object(self.sender, "send", side_effect=OutboundCommandBusClosedError("closed")):
            meter("stream", 0.8)
