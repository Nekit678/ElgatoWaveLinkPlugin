from __future__ import annotations

import base64
import unittest
from concurrent.futures import Future
from dataclasses import replace
from typing import Any, cast

from mirabox_sdk import (
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    DidReceiveSettingsEvent,
    JsonCodecDecodeError,
    JsonObject,
    KeyDownEvent,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    PropertyInspectorMessage,
    SendToPluginEvent,
    TouchTapEvent,
    WillAppearEvent,
    WillDisappearEvent,
)
from mirabox_sdk.testing import FakeStreamDockSender

from wave_link_plugin.action_registry import ACTION_REGISTRY
from wave_link_plugin.actions.channel_control import ChannelControlAction
from wave_link_plugin.actions.channel_control_models import (
    CHANNEL_CONTROL_SETTINGS_CODEC,
    ChannelControlSettings,
    ChannelControlStyle,
    ChannelControlType,
)
from wave_link_plugin.contracts import (
    ActionDependencies,
    ChannelMixState,
    ChannelState,
    WaveLinkPort,
)

ACTION_UUID = "com.nekit678.wave-link.channel-control"
MICROPHONE_IMAGE = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
MUSIC_IMAGE = "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="
MONITOR_IMAGE = MUSIC_IMAGE


def completed_future(result: Any = None, error: Exception | None = None) -> Future[Any]:
    future: Future[Any] = Future()
    if error is None:
        future.set_result(result)
    else:
        future.set_exception(error)
    return future


class FakeWaveLinkService:
    def __init__(self, channels: tuple[ChannelState, ...]) -> None:
        self.channels = channels
        self.listeners: set[Any] = set()
        self.meter_listeners: set[Any] = set()
        self.toggled_channels: list[str] = []
        self.toggled_pairs: list[tuple[str, str]] = []
        self.set_channels: list[tuple[str, float, float]] = []
        self.set_pairs: list[tuple[str, str, float, float]] = []
        self.adjusted_channels: list[tuple[str, float]] = []
        self.adjusted_pairs: list[tuple[str, str, float]] = []
        self.toggle_error: Exception | None = None

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def add_channel_listener(self, listener: Any) -> None:
        self.listeners.add(listener)

    def remove_channel_listener(self, listener: Any) -> None:
        self.listeners.discard(listener)

    def add_channel_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.add(listener)

    def remove_channel_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.discard(listener)

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]:
        return completed_future(self.channels)

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]:
        self.toggled_channels.append(channel_id)
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        return completed_future(channel)

    def set_channel_level(
        self,
        channel_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelState]:
        self.set_channels.append((channel_id, level, fade_seconds))
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        return completed_future(channel)

    def adjust_channel_level(
        self,
        channel_id: str,
        adjustment: float,
    ) -> Future[ChannelState]:
        self.adjusted_channels.append((channel_id, adjustment))
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        return completed_future(channel)

    def toggle_channel_mix_mute(
        self,
        channel_id: str,
        mix_id: str,
    ) -> Future[ChannelMixState]:
        self.toggled_pairs.append((channel_id, mix_id))
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel_mix = next(item for item in channel.mixes if item.id == mix_id)
        return completed_future(channel_mix)

    def set_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[ChannelMixState]:
        self.set_pairs.append((channel_id, mix_id, level, fade_seconds))
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel_mix = next(item for item in channel.mixes if item.id == mix_id)
        return completed_future(channel_mix)

    def adjust_channel_mix_level(
        self,
        channel_id: str,
        mix_id: str,
        adjustment: float,
    ) -> Future[ChannelMixState]:
        self.adjusted_pairs.append((channel_id, mix_id, adjustment))
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        channel_mix = next(item for item in channel.mixes if item.id == mix_id)
        return completed_future(channel_mix)

    def publish(self, channels: tuple[ChannelState, ...]) -> None:
        self.channels = channels
        for listener in tuple(self.listeners):
            listener(channels)

    def publish_meter(self, channel_id: str, mix_id: str | None, level: float) -> None:
        for listener in tuple(self.meter_listeners):
            listener(channel_id, mix_id, level)


class ChannelControlSettingsCodecTests(unittest.TestCase):
    def test_decodes_and_encodes_all_control_modes(self) -> None:
        wire_settings: JsonObject = {
            "channelId": "music",
            "mixId": "monitor",
            "type": "adjust",
            "set": 0.4,
            "fading": 2.5,
            "adjust": -0.05,
            "style": "dynamic",
            "other": "value",
        }

        settings = CHANNEL_CONTROL_SETTINGS_CODEC.decode(wire_settings)

        self.assertEqual(
            settings,
            ChannelControlSettings(
                channel_id="music",
                mix_id="monitor",
                control_type=ChannelControlType.ADJUST,
                set_level=0.4,
                fade_seconds=2.5,
                adjustment=-0.05,
                style=ChannelControlStyle.DYNAMIC,
                extra={"other": "value"},
            ),
        )
        self.assertEqual(CHANNEL_CONTROL_SETTINGS_CODEC.encode(settings), wire_settings)

    def test_legacy_settings_default_to_mute(self) -> None:
        settings = CHANNEL_CONTROL_SETTINGS_CODEC.decode({"channelId": "music", "mixId": "monitor"})

        self.assertEqual(settings.control_type, ChannelControlType.MUTE)
        self.assertEqual(settings.set_level, 1.0)
        self.assertEqual(settings.fade_seconds, 0.0)
        self.assertEqual(settings.adjustment, 0.01)
        self.assertEqual(settings.style, ChannelControlStyle.STATIC)

    def test_rejects_invalid_control_settings_at_the_wire_boundary(self) -> None:
        invalid_settings: tuple[tuple[JsonObject, tuple[str]], ...] = (
            ({"type": "volume"}, ("type",)),
            ({"set": True}, ("set",)),
            ({"set": 1.1}, ("set",)),
            ({"fading": -0.1}, ("fading",)),
            ({"adjust": 0.11}, ("adjust",)),
            ({"style": "meter"}, ("style",)),
        )

        for wire_settings, expected_path in invalid_settings:
            with self.subTest(settings=wire_settings):
                with self.assertRaises(JsonCodecDecodeError) as raised:
                    CHANNEL_CONTROL_SETTINGS_CODEC.decode(wire_settings)
                self.assertEqual(raised.exception.path, expected_path)


class ChannelControlActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.monitor_mix = ChannelMixState(
            "monitor",
            "Monitor Mix",
            0.75,
            False,
            MONITOR_IMAGE,
            "headphones",
        )
        self.stream_mix = ChannelMixState(
            "stream",
            "Stream Mix",
            0.5,
            True,
            image_name="stream",
        )
        self.channels = (
            ChannelState(
                "microphone",
                "Microphone",
                False,
                MICROPHONE_IMAGE,
                (self.monitor_mix, self.stream_mix),
                0.8,
            ),
            ChannelState(
                "music",
                "Music",
                True,
                MUSIC_IMAGE,
                (
                    ChannelMixState(
                        "stream",
                        "Stream Mix",
                        0.9,
                        False,
                        image_name="stream",
                    ),
                ),
                0.6,
            ),
        )
        self.wave_link = FakeWaveLinkService(self.channels)
        self.stream_dock = FakeStreamDockSender()
        self.dependencies = ActionDependencies(
            stream_dock=self.stream_dock,
            wave_link=cast(WaveLinkPort, self.wave_link),
        )

    def create_action(
        self,
        settings: dict[str, Any] | None = None,
        *,
        context: str = "context",
    ) -> ChannelControlAction:
        action = ACTION_REGISTRY.create(ACTION_UUID, context, settings or {}, self.dependencies)
        assert isinstance(action, ChannelControlAction)
        return action

    @staticmethod
    def will_appear_event(
        controller: Controller = Controller.KEYPAD,
        coordinates: Coordinates | None = None,
    ) -> WillAppearEvent:
        return WillAppearEvent(
            action=ACTION_UUID,
            context="context",
            device="device-uuid",
            settings={},
            coordinates=coordinates or Coordinates(0, 0),
            controller=controller,
            is_in_multi_action=False,
        )

    @staticmethod
    def key_down_event(
        controller: Controller | None = None,
        coordinates: Coordinates | None = None,
    ) -> KeyDownEvent:
        return KeyDownEvent(
            action=ACTION_UUID,
            context="context",
            device="device-uuid",
            settings={},
            coordinates=coordinates or Coordinates(0, 0),
            is_in_multi_action=False,
            controller=controller,
        )

    @staticmethod
    def dial_down_event() -> DialDownEvent:
        return DialDownEvent(
            action=ACTION_UUID,
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            controller=Controller.KNOB,
        )

    @staticmethod
    def dial_rotate_event(ticks: int) -> DialRotateEvent:
        return DialRotateEvent(
            action=ACTION_UUID,
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            ticks=ticks,
            pressed=False,
            controller=Controller.KNOB,
        )

    @staticmethod
    def touch_tap_event(controller: Controller = Controller.KNOB) -> TouchTapEvent:
        return TouchTapEvent(
            action=ACTION_UUID,
            context="context",
            device="device-uuid",
            settings={},
            coordinates=Coordinates(0, 0),
            is_in_multi_action=False,
            controller=controller,
        )

    def messages(self, event: str, context: str | None = None) -> list[dict[str, Any]]:
        return [
            message
            for message in self.stream_dock.messages
            if message["event"] == event and (context is None or message.get("context") == context)
        ]

    def rendered_image(self, context: str | None = None) -> str:
        image = self.messages("setImage", context)[-1]["payload"]["image"]
        prefix = "data:image/svg+xml;base64,"
        self.assertTrue(image.startswith(prefix))
        return base64.b64decode(image.removeprefix(prefix)).decode("utf-8")

    def test_appearance_selects_first_channel_and_mix_and_displays_pair(self) -> None:
        action = self.create_action()

        action.on_will_appear(self.will_appear_event())

        self.assertEqual(action.settings.channel_id, "microphone")
        self.assertEqual(action.settings.mix_id, "monitor")
        self.assertEqual(self.messages("setTitle")[-1]["payload"]["title"], "")
        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 0)
        rendered_image = self.rendered_image()
        self.assertIn(f"data:image/png;base64,{MICROPHONE_IMAGE}", rendered_image)
        self.assertIn('fill="#C7C9CC"', rendered_image)
        self.assertIn("M16 4.66666", rendered_image)
        self.assertIn('transform="translate(21 85) scale(0.875)"', rendered_image)
        self.assertNotIn('<svg x="21"', rendered_image)
        self.assertIn(">75%</text>", rendered_image)
        self.assertIn('data-control-type="mute"', rendered_image)
        self.assertIn(">MUTE</text>", rendered_image)
        self.assertIn('stroke="#7A7D82"', rendered_image)
        self.assertIn('stroke-width="8"', rendered_image)
        self.assertIn("xmlns:xlink=", rendered_image)
        self.assertEqual(rendered_image.count("xlink:href="), 1)
        self.assertIn(action._on_channels_changed, self.wave_link.listeners)

    def test_appearance_saves_all_when_channel_has_no_mixes(self) -> None:
        self.wave_link.channels = (replace(self.channels[0], mixes=()),)
        action = self.create_action()

        action.on_will_appear(self.will_appear_event())

        settings = self.messages("setSettings")[-1]["payload"]
        self.assertEqual(settings["channelId"], "microphone")
        self.assertEqual(settings.get("mixId"), "all")

        action.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.toggled_channels, ["microphone"])
        self.assertEqual(self.messages("showAlert"), [])

    def test_selected_pair_uses_mix_mute_and_level(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "stream"})

        action.on_will_appear(self.will_appear_event())

        rendered_image = self.rendered_image()
        self.assertIn(f"data:image/png;base64,{MICROPHONE_IMAGE}", rendered_image)
        self.assertIn(">50%</text>", rendered_image)
        self.assertIn('stroke="#FF3C4E"', rendered_image)
        self.assertIn('stroke-width="8"', rendered_image)
        self.assertIn('fill="#FF3C4E"', rendered_image)
        self.assertIn("M7.0433 5.62917", rendered_image)

    def test_settings_change_updates_mix_icon(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())
        monitor_image = self.rendered_image()

        new_settings: JsonObject = {"channelId": "microphone", "mixId": "stream"}
        action.update_settings_from_wire(new_settings)
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                settings=new_settings,
                coordinates=Coordinates(0, 0),
                is_in_multi_action=False,
            )
        )

        stream_image = self.rendered_image()
        self.assertNotEqual(stream_image, monitor_image)
        self.assertIn("M16 4.66666", monitor_image)
        self.assertIn("M7.0433 5.62917", stream_image)

    def test_key_and_dial_toggle_the_configured_pair(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())
        action.on_dial_down(self.dial_down_event())

        self.assertEqual(
            self.wave_link.toggled_pairs,
            [("microphone", "monitor"), ("microphone", "monitor")],
        )

    def test_all_mix_mute_controls_global_channel_state(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "all", "type": "mute"})
        action.on_will_appear(self.will_appear_event())
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )

        action.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.toggled_channels, ["microphone"])
        self.assertEqual(self.wave_link.toggled_pairs, [])
        payload = self.messages("sendToPropertyInspector")[-1]["payload"]
        self.assertEqual(payload["selectedMixId"], "all")
        rendered_image = self.rendered_image()
        self.assertIn(">80%</text>", rendered_image)
        self.assertIn("M17.5146 25", rendered_image)

    def test_all_mix_set_controls_global_channel_level(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "all",
                "type": "set",
                "set": 0.4,
                "fading": 2.0,
            }
        )
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.set_channels, [("microphone", 0.4, 2.0)])
        self.assertEqual(self.wave_link.set_pairs, [])

    def test_all_mix_adjust_controls_global_channel_level(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "all",
                "type": "adjust",
                "adjust": -0.05,
            }
        )
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.adjusted_channels, [("microphone", -0.05)])
        self.assertEqual(self.wave_link.adjusted_pairs, [])

    def test_all_mix_is_available_when_channel_has_no_mixes(self) -> None:
        self.wave_link.channels = (ChannelState("microphone", "Microphone", False, level=0.4),)
        action = self.create_action({"channelId": "microphone", "mixId": "all"})

        action.on_will_appear(self.will_appear_event())
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )
        action.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.toggled_channels, ["microphone"])
        payload = self.messages("sendToPropertyInspector")[-1]["payload"]
        self.assertEqual(payload["channels"][0]["mixes"], [{"id": "all", "name": "All"}])

    def test_set_key_sets_configured_level_with_fading(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "set",
                "set": 0.35,
                "fading": 1.5,
            }
        )
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())

        self.assertEqual(
            self.wave_link.set_pairs,
            [("microphone", "monitor", 0.35, 1.5)],
        )
        self.assertIn(">35%</text>", self.rendered_image())
        self.assertIn('data-control-type="set"', self.rendered_image())
        self.assertIn(">SET</text>", self.rendered_image())

    def test_adjust_key_changes_level_by_configured_amount(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "adjust",
                "adjust": -0.1,
                "style": "static",
            }
        )
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())

        self.assertEqual(
            self.wave_link.adjusted_pairs,
            [("microphone", "monitor", -0.1)],
        )
        self.assertIn(">-10%</text>", self.rendered_image())
        self.assertIn('data-control-type="adjust"', self.rendered_image())
        self.assertIn(">ADJ</text>", self.rendered_image())

    def test_dynamic_adjust_style_displays_current_level(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "adjust",
                "adjust": 0.01,
                "style": "dynamic",
            }
        )

        action.on_will_appear(self.will_appear_event())

        self.assertIn(">75%</text>", self.rendered_image())

    def test_dial_press_keeps_mute_behavior_for_set_key(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "set",
                "set": 0.35,
            }
        )
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        action.on_dial_down(self.dial_down_event())

        self.assertEqual(self.wave_link.toggled_pairs, [("microphone", "monitor")])
        self.assertEqual(self.wave_link.set_pairs, [])

    def test_encoder_press_touch_and_rotation_control_selected_mix(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "adjust": 0.02,
            }
        )
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        action.on_dial_down(self.dial_down_event())
        action.on_touch_tap(self.touch_tap_event())
        action.on_dial_rotate(self.dial_rotate_event(2))
        action.on_dial_rotate(self.dial_rotate_event(-1))
        action.on_dial_rotate(self.dial_rotate_event(0))

        self.assertEqual(
            self.wave_link.toggled_pairs,
            [("microphone", "monitor"), ("microphone", "monitor")],
        )
        self.assertEqual(
            self.wave_link.adjusted_pairs,
            [
                ("microphone", "monitor", 0.04),
                ("microphone", "monitor", -0.02),
            ],
        )

    def test_channel_event_updates_pair_mute_and_level(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        self.wave_link.publish(
            (
                ChannelState(
                    "microphone",
                    "Microphone",
                    False,
                    MICROPHONE_IMAGE,
                    (
                        ChannelMixState(
                            "monitor",
                            "Monitor Mix",
                            0.42,
                            True,
                            MONITOR_IMAGE,
                            "headphones",
                        ),
                        self.stream_mix,
                    ),
                ),
                self.channels[1],
            )
        )

        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 1)
        rendered_image = self.rendered_image()
        self.assertIn('stroke="#FF3C4E"', rendered_image)
        self.assertIn(">42%</text>", rendered_image)

    def test_missing_image_uses_bordered_fallback(self) -> None:
        self.wave_link.channels = (
            ChannelState(
                "microphone",
                "Microphone",
                False,
                mixes=(ChannelMixState("monitor", "Monitor Mix", 1.0, False),),
            ),
        )
        action = self.create_action()

        action.on_will_appear(self.will_appear_event())

        rendered_image = self.rendered_image()
        self.assertIn('stroke="#7A7D82"', rendered_image)
        self.assertIn("<path", rendered_image)
        self.assertIn(">100%</text>", rendered_image)

    def test_unavailable_saved_channel_is_preserved_until_it_returns(self) -> None:
        action = self.create_action({"channelId": "removed", "mixId": "removed", "other": "value"})

        action.on_will_appear(self.will_appear_event())

        expected_settings = ChannelControlSettings(
            channel_id="removed",
            mix_id="removed",
            extra={"other": "value"},
        )
        self.assertEqual(action.settings, expected_settings)
        self.assertIn('data-channel-unavailable="true"', self.rendered_image())

        restored_mix = ChannelMixState("removed", "Restored Mix", 0.35, False)
        restored_channel = ChannelState(
            "removed",
            "Restored Channel",
            False,
            mixes=(restored_mix,),
        )
        self.wave_link.publish((*self.channels, restored_channel))

        self.assertEqual(action.settings, expected_settings)
        rendered_image = self.rendered_image()
        self.assertNotIn('data-channel-unavailable="true"', rendered_image)
        self.assertIn(">35%</text>", rendered_image)

    def test_unavailable_saved_mix_is_preserved_until_it_returns(self) -> None:
        action = self.create_action({"channelId": "music", "mixId": "removed"})

        action.on_will_appear(self.will_appear_event())

        expected_settings = ChannelControlSettings(channel_id="music", mix_id="removed")
        self.assertEqual(action.settings, expected_settings)
        self.assertIn('data-mix-unavailable="true"', self.rendered_image())

        restored_channel = replace(
            self.channels[1],
            mixes=(
                *self.channels[1].mixes,
                ChannelMixState("removed", "Restored Mix", 0.35, False),
            ),
        )
        self.wave_link.publish((self.channels[0], restored_channel))

        self.assertEqual(action.settings, expected_settings)
        rendered_image = self.rendered_image()
        self.assertNotIn('data-mix-unavailable="true"', rendered_image)
        self.assertIn(">35%</text>", rendered_image)

    def test_toggle_failure_shows_alert(self) -> None:
        self.wave_link.toggle_error = ConnectionError("Wave Link is offline")
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        with self.assertLogs("wave_link_plugin.actions.channel_control", level="WARNING"):
            action.on_key_down(self.key_down_event())

        self.assertEqual(len(self.messages("showAlert")), 1)

    def test_property_inspector_receives_all_and_available_mixes_for_each_channel(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )

        payload = self.messages("sendToPropertyInspector")[-1]["payload"]
        self.assertEqual(
            payload["channels"][0]["mixes"],
            [
                {"id": "all", "name": "All"},
                {"id": "monitor", "name": "Monitor Mix"},
                {"id": "stream", "name": "Stream Mix"},
            ],
        )
        self.assertEqual(
            payload["channels"][1]["mixes"],
            [
                {"id": "all", "name": "All"},
                {"id": "stream", "name": "Stream Mix"},
            ],
        )
        self.assertEqual(payload["selectedMixId"], "monitor")

    def test_unrelated_channel_change_does_not_redraw_or_repeat_inspector_payload(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())
        self.assertEqual(self.messages("sendToPropertyInspector"), [])
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )
        previous_messages = self.stream_dock.messages

        music = self.channels[1]
        self.wave_link.publish(
            (
                self.channels[0],
                ChannelState(
                    music.id,
                    music.name,
                    not music.is_muted,
                    music.image,
                    music.mixes,
                    0.2,
                ),
            )
        )

        self.assertEqual(self.stream_dock.messages, previous_messages)

    def test_property_inspector_updates_stop_after_it_disappears(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )
        action.on_property_inspector_did_disappear(
            PropertyInspectorDidDisappearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )
        previous_count = len(self.stream_dock.messages)

        microphone = self.channels[0]
        self.wave_link.publish(
            (
                ChannelState(
                    microphone.id,
                    microphone.name,
                    microphone.is_muted,
                    microphone.image,
                    (
                        ChannelMixState(
                            self.monitor_mix.id,
                            self.monitor_mix.name,
                            0.3,
                            True,
                            self.monitor_mix.image,
                            self.monitor_mix.image_name,
                        ),
                        self.stream_mix,
                    ),
                    microphone.level,
                ),
                self.channels[1],
            )
        )

        updates = self.stream_dock.messages[previous_count:]
        self.assertCountEqual([message["event"] for message in updates], ["setState", "setImage"])

    def test_knob_receives_level_meter_and_volume_feedback(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})

        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        rendered_image = self.rendered_image()
        self.assertIn('width="200" height="100"', rendered_image)
        self.assertIn('x="0.75" y="0.75" width="198.5" height="98.5"', rendered_image)
        self.assertIn('data-level-meter="true"', rendered_image)
        self.assertNotIn('data-volume-slider="true"', rendered_image)
        self.assertIn('data-scale-value="0"', rendered_image)
        self.assertIn('stroke="#3CB85B"', rendered_image)
        self.assertIn('stroke-dasharray="0 113.097"', rendered_image)
        self.assertNotIn('id="scaleClip"', rendered_image)
        self.assertIn("M16 4.66666", rendered_image)
        self.assertIn(
            action._on_channel_meter_changed,
            self.wave_link.meter_listeners,
        )

        message_count = len(self.messages("setImage"))
        self.wave_link.publish_meter("microphone", "stream", 0.92)
        self.assertEqual(len(self.messages("setImage")), message_count)

        self.wave_link.publish_meter("microphone", "monitor", 0.64)

        meter_image = self.rendered_image()
        self.assertIn('data-scale-value="64"', meter_image)
        self.assertIn('stroke-dasharray="72.3823 113.097"', meter_image)

        action.on_dial_rotate(self.dial_rotate_event(1))
        volume_image = self.rendered_image()
        self.assertNotIn('data-level-meter="true"', volume_image)
        self.assertIn('data-volume-slider="true"', volume_image)
        self.assertIn('data-scale-value="75"', volume_image)
        self.assertIn('stroke="#F4F5F6"', volume_image)
        self.assertIn('stroke-dasharray="84.823 113.097"', volume_image)

        action._finish_volume_preview()
        restored_meter_image = self.rendered_image()
        self.assertIn('data-level-meter="true"', restored_meter_image)
        self.assertIn('data-scale-value="64"', restored_meter_image)

    def test_encoder_style_can_show_only_one_scale(self) -> None:
        meter_action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "style": "level-meter",
            }
        )
        meter_action.on_will_appear(self.will_appear_event(Controller.KNOB))
        meter_image = self.rendered_image()
        self.assertIn('data-level-meter="true"', meter_image)
        self.assertNotIn('data-volume-slider="true"', meter_image)

        previous_images = len(self.messages("setImage"))
        volume_action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "style": "volume-slider",
            }
        )
        volume_action.on_will_appear(self.will_appear_event(Controller.KNOB))
        self.assertGreater(len(self.messages("setImage")), previous_images)
        volume_image = self.rendered_image()
        self.assertNotIn('data-level-meter="true"', volume_image)
        self.assertIn('data-volume-slider="true"', volume_image)

    def test_encoder_settings_change_updates_mix_icon(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event(Controller.KNOB))
        monitor_image = self.rendered_image()

        new_settings: JsonObject = {"channelId": "microphone", "mixId": "stream"}
        action.update_settings_from_wire(new_settings)
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                settings=new_settings,
                coordinates=Coordinates(0, 0),
                is_in_multi_action=False,
            )
        )

        stream_image = self.rendered_image()
        self.assertNotEqual(stream_image, monitor_image)
        self.assertIn("M16 4.66666", monitor_image)
        self.assertIn("M7.0433 5.62917", stream_image)

    def test_secondary_screen_receives_custom_touchbar_feedback(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})

        action.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))

        rendered_image = self.rendered_image()
        self.assertIn('width="200" height="100"', rendered_image)
        self.assertIn('data-touchbar="true"', rendered_image)
        self.assertIn('data-scale-mode="combined"', rendered_image)
        self.assertIn('data-level-meter="true"', rendered_image)
        self.assertIn('data-scale-value="0"', rendered_image)
        self.assertIn('data-volume-marker="true" data-volume-value="75"', rendered_image)
        self.assertIn('x="0.75" y="0.75" width="198.5" height="98.5" rx="14"', rendered_image)
        self.assertIn('circle cx="79.5" cy="105" r="42.9"', rendered_image)
        self.assertIn("M16 4.66666", rendered_image)
        self.assertIn(">Microphone</text>", rendered_image)
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

        message_count = len(self.messages("setImage"))
        self.wave_link.publish_meter("microphone", "stream", 0.92)
        self.assertEqual(len(self.messages("setImage")), message_count)

        self.wave_link.publish_meter("microphone", "monitor", 0.64)
        meter_image = self.rendered_image()
        self.assertIn('data-scale-value="64"', meter_image)
        self.assertIn('stroke-dasharray="72.3823 113.097"', meter_image)

        action.on_touch_tap(self.touch_tap_event(Controller.SECONDARY_SCREEN))
        self.assertEqual(self.wave_link.toggled_pairs, [("microphone", "monitor")])

    def test_secondary_screen_can_show_only_volume(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "style": "volume-slider",
            }
        )

        action.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))

        rendered_image = self.rendered_image()
        self.assertIn('data-scale-mode="volume"', rendered_image)
        self.assertNotIn('data-level-meter="true"', rendered_image)
        self.assertIn('data-volume-slider="true"', rendered_image)
        self.assertIn('data-scale-value="75"', rendered_image)
        self.assertNotIn('data-volume-marker="true"', rendered_image)
        self.assertIn('stroke-dasharray="84.823 113.097"', rendered_image)

    def test_virtual_keypad_coordinates_use_touchbar_mode(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})

        action.on_will_appear(
            self.will_appear_event(
                Controller.KEYPAD,
                Coordinates(-1, -1),
            )
        )

        self.assertIn('data-touchbar="true"', self.rendered_image())
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

    def test_virtual_keypad_press_uses_touchbar_mute_behavior(self) -> None:
        action = self.create_action(
            {
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "set",
                "set": 0.35,
            }
        )
        coordinates = Coordinates(-1, -1)
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD, coordinates))

        action.on_key_down(self.key_down_event(Controller.KEYPAD, coordinates))

        self.assertEqual(self.wave_link.toggled_pairs, [("microphone", "monitor")])
        self.assertEqual(self.wave_link.set_pairs, [])

    def test_multiple_virtual_keypad_items_keep_independent_feedback(self) -> None:
        first_context = "touchbar-monitor"
        second_context = "touchbar-stream"
        first = self.create_action(
            {"channelId": "microphone", "mixId": "monitor"},
            context=first_context,
        )
        second = self.create_action(
            {"channelId": "music", "mixId": "stream"},
            context=second_context,
        )
        virtual_coordinates = Coordinates(-1, -1)

        first.on_will_appear(self.will_appear_event(Controller.KEYPAD, virtual_coordinates))
        second.on_will_appear(self.will_appear_event(Controller.KEYPAD, virtual_coordinates))

        self.assertEqual(len(self.wave_link.meter_listeners), 2)
        self.assertIn(">Microphone</text>", self.rendered_image(first_context))
        self.assertIn(">Music</text>", self.rendered_image(second_context))
        first_image_count = len(self.messages("setImage", first_context))
        second_image_count = len(self.messages("setImage", second_context))

        self.wave_link.publish_meter("microphone", "monitor", 0.64)

        self.assertEqual(len(self.messages("setImage", first_context)), first_image_count + 1)
        self.assertEqual(len(self.messages("setImage", second_context)), second_image_count)

        self.wave_link.publish_meter("music", "stream", 0.42)

        self.assertEqual(len(self.messages("setImage", first_context)), first_image_count + 1)
        self.assertEqual(len(self.messages("setImage", second_context)), second_image_count + 1)

        first.on_key_down(self.key_down_event(Controller.KEYPAD, virtual_coordinates))
        second.on_key_down(self.key_down_event(Controller.KEYPAD, virtual_coordinates))

        self.assertEqual(
            self.wave_link.toggled_pairs,
            [("microphone", "monitor"), ("music", "stream")],
        )

    def test_virtual_keypad_is_not_downgraded_by_property_inspector(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD, Coordinates(-1, -1)))

        action.on_send_to_plugin(
            SendToPluginEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                message=PropertyInspectorMessage(
                    "getChannels",
                    {"event": "getChannels", "controller": "Keypad"},
                ),
            )
        )

        self.assertIn('data-touchbar="true"', self.rendered_image())
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

    def test_controller_change_replaces_button_image_with_touchbar_feedback(self) -> None:
        settings: JsonObject = {"channelId": "microphone", "mixId": "monitor"}
        action = self.create_action(settings)
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD))
        self.assertNotIn('data-touchbar="true"', self.rendered_image())

        action.on_did_receive_settings(
            DidReceiveSettingsEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                settings=settings,
                coordinates=Coordinates(0, 0),
                is_in_multi_action=False,
                controller=Controller.SECONDARY_SCREEN,
            )
        )

        self.assertIn('data-touchbar="true"', self.rendered_image())
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

    def test_property_inspector_can_restore_touchbar_controller(self) -> None:
        action = self.create_action({"channelId": "microphone", "mixId": "monitor"})
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD))

        action.on_send_to_plugin(
            SendToPluginEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                message=PropertyInspectorMessage(
                    "getChannels",
                    {"event": "getChannels", "controller": "SecondaryScreen"},
                ),
            )
        )

        self.assertIn('data-touchbar="true"', self.rendered_image())
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

        settings: JsonObject = {"channelId": "microphone", "mixId": "monitor"}
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                settings=settings,
                coordinates=Coordinates(0, 0),
                is_in_multi_action=False,
                controller=Controller.KEYPAD,
            )
        )

        self.assertIn('data-touchbar="true"', self.rendered_image())
        self.assertIn(action._on_channel_meter_changed, self.wave_link.meter_listeners)

    def test_disappearance_unsubscribes_from_channel_events(self) -> None:
        action = self.create_action()
        action.on_will_appear(self.will_appear_event())

        action.on_will_disappear(
            WillDisappearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
                settings={},
                coordinates=Coordinates(0, 0),
                controller=Controller.KEYPAD,
                is_in_multi_action=False,
            )
        )

        self.assertNotIn(action._on_channels_changed, self.wave_link.listeners)

    def test_level_displays_unsubscribe_from_meter_events(self) -> None:
        for controller in (Controller.KNOB, Controller.SECONDARY_SCREEN):
            with self.subTest(controller=controller):
                action = self.create_action()
                action.on_will_appear(self.will_appear_event(controller))

                action.on_will_disappear(
                    WillDisappearEvent(
                        action=ACTION_UUID,
                        context="context",
                        device="device-uuid",
                        settings={},
                        coordinates=Coordinates(0, 0),
                        controller=controller,
                        is_in_multi_action=False,
                    )
                )

                self.assertNotIn(
                    action._on_channel_meter_changed,
                    self.wave_link.meter_listeners,
                )


if __name__ == "__main__":
    unittest.main()
