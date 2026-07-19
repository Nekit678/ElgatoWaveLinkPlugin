from __future__ import annotations

import base64
import unittest
from concurrent.futures import Future
from typing import Any

from mirabox_sdk import (
    Controller,
    Coordinates,
    DialDownEvent,
    DialRotateEvent,
    JsonCodecDecodeError,
    JsonObject,
    KeyDownEvent,
    PropertyInspectorDidAppearEvent,
    StreamDockCommand,
    TouchTapEvent,
    WillAppearEvent,
)

from wave_link_plugin.actions.mix_level import MixLevelAction
from wave_link_plugin.actions.mix_level_models import (
    MIX_LEVEL_SETTINGS_CODEC,
    MixLevelSettings,
    MixLevelStyle,
    MixLevelType,
)
from wave_link_plugin.contracts import ActionDependencies, MixState

ACTION_UUID = "com.nekit678.wave-link.mix-level"
MONITOR_IMAGE = "R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="


def completed_future(result: Any = None, error: Exception | None = None) -> Future[Any]:
    future: Future[Any] = Future()
    if error is None:
        future.set_result(result)
    else:
        future.set_exception(error)
    return future


class FakeStreamDockSender:
    def __init__(self) -> None:
        self.messages: list[JsonObject] = []

    def send(self, command: StreamDockCommand) -> None:
        self.messages.append(command.to_wire())


class FakeWaveLinkService:
    def __init__(self, mixes: tuple[MixState, ...]) -> None:
        self.mixes = mixes
        self.listeners: set[Any] = set()
        self.meter_listeners: set[Any] = set()
        self.toggled: list[str] = []
        self.set_levels: list[tuple[str, float, float]] = []
        self.adjusted: list[tuple[str, float]] = []
        self.error: Exception | None = None

    def add_mix_listener(self, listener: Any) -> None:
        self.listeners.add(listener)

    def remove_mix_listener(self, listener: Any) -> None:
        self.listeners.discard(listener)

    def add_mix_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.add(listener)

    def remove_mix_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.discard(listener)

    def refresh_mixes(self) -> Future[tuple[MixState, ...]]:
        return completed_future(self.mixes)

    def toggle_mix_mute(self, mix_id: str) -> Future[MixState]:
        self.toggled.append(mix_id)
        return self._result(mix_id)

    def set_mix_level(
        self,
        mix_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[MixState]:
        self.set_levels.append((mix_id, level, fade_seconds))
        return self._result(mix_id)

    def adjust_mix_level(self, mix_id: str, adjustment: float) -> Future[MixState]:
        self.adjusted.append((mix_id, adjustment))
        return self._result(mix_id)

    def _result(self, mix_id: str) -> Future[MixState]:
        if self.error is not None:
            return completed_future(error=self.error)
        return completed_future(next(mix for mix in self.mixes if mix.id == mix_id))

    def publish(self, mixes: tuple[MixState, ...]) -> None:
        self.mixes = mixes
        for listener in tuple(self.listeners):
            listener(mixes)

    def publish_meter(self, mix_id: str, level: float) -> None:
        for listener in tuple(self.meter_listeners):
            listener(mix_id, level)


class MixLevelSettingsCodecTests(unittest.TestCase):
    def test_decodes_and_encodes_all_control_modes(self) -> None:
        wire_settings = {
            "mixId": "monitor",
            "type": "adjust",
            "set": 0.4,
            "fading": 2.5,
            "adjust": -0.05,
            "style": "dynamic",
            "other": "value",
        }

        settings = MIX_LEVEL_SETTINGS_CODEC.decode(wire_settings)

        self.assertEqual(
            settings,
            MixLevelSettings(
                mix_id="monitor",
                control_type=MixLevelType.ADJUST,
                set_level=0.4,
                fade_seconds=2.5,
                adjustment=-0.05,
                style=MixLevelStyle.DYNAMIC,
                extra={"other": "value"},
            ),
        )
        self.assertEqual(MIX_LEVEL_SETTINGS_CODEC.encode(settings), wire_settings)

    def test_rejects_invalid_control_settings_at_the_wire_boundary(self) -> None:
        for wire_settings, expected_path in (
            ({"mixId": 1}, ("mixId",)),
            ({"type": "volume"}, ("type",)),
            ({"set": 1.1}, ("set",)),
            ({"fading": -0.1}, ("fading",)),
            ({"adjust": 0.11}, ("adjust",)),
            ({"style": "meter"}, ("style",)),
        ):
            with self.subTest(settings=wire_settings):
                with self.assertRaises(JsonCodecDecodeError) as raised:
                    MIX_LEVEL_SETTINGS_CODEC.decode(wire_settings)
                self.assertEqual(raised.exception.path, expected_path)


class MixLevelActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.monitor_mix = MixState(
            "monitor",
            "Monitor Mix",
            0.75,
            False,
            MONITOR_IMAGE,
            "headphones",
        )
        self.stream_mix = MixState(
            "stream",
            "Stream Mix",
            0.5,
            True,
            image_name="stream",
        )
        self.wave_link = FakeWaveLinkService((self.monitor_mix, self.stream_mix))
        self.stream_dock = FakeStreamDockSender()
        self.dependencies = ActionDependencies(self.stream_dock, self.wave_link)  # type: ignore[arg-type]

    def create_action(self, settings: dict[str, Any] | None = None) -> MixLevelAction:
        return MixLevelAction(
            ACTION_UUID,
            "context",
            MIX_LEVEL_SETTINGS_CODEC.decode(settings or {}),
            self.dependencies,
        )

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

    def messages(self, event: str) -> list[dict[str, Any]]:
        return [message for message in self.stream_dock.messages if message["event"] == event]

    def rendered_image(self) -> str:
        image = self.messages("setImage")[-1]["payload"]["image"]
        prefix = "data:image/svg+xml;base64,"
        self.assertTrue(image.startswith(prefix))
        return base64.b64decode(image.removeprefix(prefix)).decode("utf-8")

    def test_appearance_selects_first_mix_and_displays_master_state(self) -> None:
        action = self.create_action()

        action.on_will_appear(self.will_appear_event())

        self.assertEqual(action.settings.mix_id, "monitor")
        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 0)
        rendered = self.rendered_image()
        self.assertIn(">75%</text>", rendered)
        self.assertIn('data-control-type="mute"', rendered)
        self.assertIn(">MUTE</text>", rendered)
        self.assertIn('stroke="#7A7D82"', rendered)
        self.assertIn("M16 4.66666", rendered)
        self.assertIn(action._on_mixes_changed, self.wave_link.listeners)

    def test_unavailable_saved_mix_is_preserved_until_it_returns(self) -> None:
        action = self.create_action({"mixId": "broadcast", "other": "value"})

        action.on_will_appear(self.will_appear_event())

        expected_settings = MixLevelSettings(
            mix_id="broadcast",
            extra={"other": "value"},
        )
        self.assertEqual(action.settings, expected_settings)
        self.assertIn('data-mix-unavailable="true"', self.rendered_image())

        restored = MixState("broadcast", "Broadcast Mix", 0.35, False)
        self.wave_link.publish((self.monitor_mix, restored))

        self.assertEqual(action.settings, expected_settings)
        rendered = self.rendered_image()
        self.assertNotIn('data-mix-unavailable="true"', rendered)
        self.assertIn(">35%</text>", rendered)

    def test_key_modes_control_only_the_selected_mix(self) -> None:
        mute = self.create_action({"mixId": "monitor", "type": "mute"})
        mute.on_will_appear(self.will_appear_event())
        mute.on_key_down(self.key_down_event())

        set_level = self.create_action(
            {"mixId": "monitor", "type": "set", "set": 0.35, "fading": 1.5}
        )
        set_level.on_will_appear(self.will_appear_event())
        set_level.on_key_down(self.key_down_event())
        set_image = self.rendered_image()

        adjust = self.create_action({"mixId": "monitor", "type": "adjust", "adjust": -0.1})
        adjust.on_will_appear(self.will_appear_event())
        adjust.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.toggled, ["monitor"])
        self.assertEqual(self.wave_link.set_levels, [("monitor", 0.35, 1.5)])
        self.assertEqual(self.wave_link.adjusted, [("monitor", -0.1)])
        self.assertIn('data-control-type="set"', set_image)
        self.assertIn(">SET</text>", set_image)
        self.assertIn(">-10%</text>", self.rendered_image())
        self.assertIn('data-control-type="adjust"', self.rendered_image())
        self.assertIn(">ADJ</text>", self.rendered_image())

    def test_dynamic_adjust_displays_current_mix_level(self) -> None:
        action = self.create_action(
            {"mixId": "monitor", "type": "adjust", "adjust": 0.04, "style": "dynamic"}
        )

        action.on_will_appear(self.will_appear_event())

        self.assertIn(">75%</text>", self.rendered_image())

    def test_mix_event_updates_mute_and_master_level(self) -> None:
        action = self.create_action({"mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        self.wave_link.publish(
            (MixState("monitor", "Monitor Mix", 0.42, True, image_name="headphones"),)
        )

        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 1)
        rendered = self.rendered_image()
        self.assertIn(">42%</text>", rendered)
        self.assertIn('stroke="#FF3C4E"', rendered)

    def test_property_inspector_receives_available_mixes(self) -> None:
        action = self.create_action({"mixId": "stream"})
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
            payload["mixes"],
            [
                {"id": "monitor", "name": "Monitor Mix"},
                {"id": "stream", "name": "Stream Mix"},
            ],
        )
        self.assertEqual(payload["selectedMixId"], "stream")

    def test_encoder_press_touch_rotation_and_meter_feedback(self) -> None:
        action = self.create_action({"mixId": "monitor", "adjust": 0.02})
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        initial = self.rendered_image()
        self.assertIn('width="200" height="100"', initial)
        self.assertIn('id="dialFill"', initial)
        self.assertIn('d="M14 1.5H186C193 1.5 198.5 7 198.5 14"', initial)
        self.assertIn('circle cx="79.5" cy="105" r="42.9"', initial)
        self.assertIn('data-level-meter="true"', initial)
        self.assertIn(action._on_mix_meter_changed, self.wave_link.meter_listeners)

        self.wave_link.publish_meter("stream", 0.9)
        unchanged_count = len(self.messages("setImage"))
        self.wave_link.publish_meter("monitor", 0.64)
        self.assertEqual(len(self.messages("setImage")), unchanged_count + 1)
        self.assertIn('data-scale-value="64"', self.rendered_image())

        action.on_dial_down(self.dial_down_event())
        action.on_touch_tap(self.touch_tap_event())
        action.on_dial_rotate(self.dial_rotate_event(2))
        self.assertEqual(self.wave_link.toggled, ["monitor", "monitor"])
        self.assertEqual(self.wave_link.adjusted, [("monitor", 0.04)])
        self.assertIn('data-volume-slider="true"', self.rendered_image())
        action._cancel_volume_preview()

    def test_touchbar_supports_combined_and_volume_only_styles(self) -> None:
        combined = self.create_action({"mixId": "monitor"})
        combined.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))
        rendered = self.rendered_image()
        self.assertIn('data-touchbar="true" data-scale-mode="combined"', rendered)
        self.assertIn('data-volume-marker="true" data-volume-value="75"', rendered)

        volume = self.create_action({"mixId": "monitor", "style": "volume-slider"})
        volume.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))
        rendered = self.rendered_image()
        self.assertIn('data-scale-mode="volume"', rendered)
        self.assertIn('data-volume-slider="true"', rendered)
        self.assertNotIn('data-volume-marker="true"', rendered)

    def test_virtual_keypad_coordinates_use_touchbar_behavior(self) -> None:
        action = self.create_action({"mixId": "monitor", "type": "set", "set": 0.2})
        virtual_coordinates = Coordinates(-1, -1)
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD, virtual_coordinates))

        action.on_key_down(self.key_down_event(Controller.KEYPAD, virtual_coordinates))

        self.assertEqual(self.wave_link.toggled, ["monitor"])
        self.assertEqual(self.wave_link.set_levels, [])
        self.assertIn('data-touchbar="true"', self.rendered_image())

    def test_disappearance_unsubscribes_from_mix_events(self) -> None:
        action = self.create_action({"mixId": "monitor"})
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        action.on_will_disappear()

        self.assertNotIn(action._on_mixes_changed, self.wave_link.listeners)
        self.assertNotIn(action._on_mix_meter_changed, self.wave_link.meter_listeners)

    def test_operation_failure_shows_alert(self) -> None:
        self.wave_link.error = ConnectionError("Wave Link is offline")
        action = self.create_action({"mixId": "monitor"})
        action.on_will_appear(self.will_appear_event())

        with self.assertLogs("wave_link_plugin.actions.mix_level", level="WARNING"):
            action.on_key_down(self.key_down_event())

        self.assertEqual(len(self.messages("showAlert")), 1)


if __name__ == "__main__":
    unittest.main()
