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
    PropertyInspectorMessage,
    SendToPluginEvent,
    TouchTapEvent,
    WillAppearEvent,
)
from mirabox_sdk.testing import FakeStreamDockSender

from wave_link_plugin.action_registry import ACTION_REGISTRY
from wave_link_plugin.actions.output_level import OutputLevelAction
from wave_link_plugin.actions.output_level_models import (
    OUTPUT_LEVEL_SETTINGS_CODEC,
    OutputLevelSettings,
    OutputLevelStyle,
    OutputLevelType,
)
from wave_link_plugin.contracts import ActionDependencies, OutputState

ACTION_UUID = "com.nekit678.wave-link.output-level"


def completed_future(result: Any = None, error: Exception | None = None) -> Future[Any]:
    future: Future[Any] = Future()
    if error is None:
        future.set_result(result)
    else:
        future.set_exception(error)
    return future


class FakeWaveLinkService:
    def __init__(self, outputs: tuple[OutputState, ...]) -> None:
        self.outputs = outputs
        self.listeners: set[Any] = set()
        self.meter_listeners: set[Any] = set()
        self.toggled: list[tuple[str, str]] = []
        self.set_levels: list[tuple[str, str, float, float]] = []
        self.adjusted: list[tuple[str, str, float]] = []
        self.error: Exception | None = None

    def add_output_listener(self, listener: Any) -> None:
        self.listeners.add(listener)

    def remove_output_listener(self, listener: Any) -> None:
        self.listeners.discard(listener)

    def add_output_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.add(listener)

    def remove_output_meter_listener(self, listener: Any) -> None:
        self.meter_listeners.discard(listener)

    def refresh_outputs(self) -> Future[tuple[OutputState, ...]]:
        return completed_future(self.outputs)

    def toggle_output_mute(self, device_id: str, output_id: str) -> Future[OutputState]:
        self.toggled.append((device_id, output_id))
        return self._result(device_id, output_id)

    def set_output_level(
        self,
        device_id: str,
        output_id: str,
        level: float,
        fade_seconds: float = 0.0,
    ) -> Future[OutputState]:
        self.set_levels.append((device_id, output_id, level, fade_seconds))
        return self._result(device_id, output_id)

    def adjust_output_level(
        self,
        device_id: str,
        output_id: str,
        adjustment: float,
    ) -> Future[OutputState]:
        self.adjusted.append((device_id, output_id, adjustment))
        return self._result(device_id, output_id)

    def _result(self, device_id: str, output_id: str) -> Future[OutputState]:
        if self.error is not None:
            return completed_future(error=self.error)
        return completed_future(
            next(
                output
                for output in self.outputs
                if output.device_id == device_id and output.output_id == output_id
            )
        )

    def publish(self, outputs: tuple[OutputState, ...]) -> None:
        self.outputs = outputs
        for listener in tuple(self.listeners):
            listener(outputs)

    def publish_meter(self, output_id: str, level: float) -> None:
        for listener in tuple(self.meter_listeners):
            listener(output_id, level)


class OutputLevelSettingsCodecTests(unittest.TestCase):
    def test_decodes_and_encodes_all_control_settings(self) -> None:
        wire_settings: JsonObject = {
            "outputDeviceId": "nvidia",
            "outputId": "hdmi",
            "type": "adjust",
            "set": 0.4,
            "fading": 2.5,
            "adjust": -0.05,
            "style": "dynamic",
            "other": "value",
        }

        settings = OUTPUT_LEVEL_SETTINGS_CODEC.decode(wire_settings)

        self.assertEqual(
            settings,
            OutputLevelSettings(
                device_id="nvidia",
                output_id="hdmi",
                control_type=OutputLevelType.ADJUST,
                set_level=0.4,
                fade_seconds=2.5,
                adjustment=-0.05,
                style=OutputLevelStyle.DYNAMIC,
                extra={"other": "value"},
            ),
        )
        self.assertEqual(OUTPUT_LEVEL_SETTINGS_CODEC.encode(settings), wire_settings)

    def test_rejects_invalid_output_and_control_settings(self) -> None:
        invalid_settings: tuple[tuple[JsonObject, tuple[str]], ...] = (
            ({"outputDeviceId": 1}, ("outputDeviceId",)),
            ({"outputId": 1}, ("outputId",)),
            ({"type": "volume"}, ("type",)),
            ({"set": 1.1}, ("set",)),
            ({"fading": -0.1}, ("fading",)),
            ({"adjust": 0.11}, ("adjust",)),
            ({"style": "meter"}, ("style",)),
        )
        for wire_settings, expected_path in invalid_settings:
            with self.subTest(settings=wire_settings):
                with self.assertRaises(JsonCodecDecodeError) as raised:
                    OUTPUT_LEVEL_SETTINGS_CODEC.decode(wire_settings)
                self.assertEqual(raised.exception.path, expected_path)


class OutputLevelActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hdmi = OutputState(
            device_id="nvidia",
            output_id="hdmi",
            name="HDMI (NVIDIA High Definition Audio)",
            level=0.65,
            is_muted=False,
        )
        self.headphones = OutputState(
            device_id="interface",
            output_id="headphones",
            name="Audio Interface — Headphones",
            level=0.4,
            is_muted=True,
        )
        self.wave_link = FakeWaveLinkService((self.hdmi, self.headphones))
        self.stream_dock = FakeStreamDockSender()
        self.dependencies = ActionDependencies(self.stream_dock, self.wave_link)  # type: ignore[arg-type]

    def create_action(self, settings: dict[str, Any] | None = None) -> OutputLevelAction:
        action = ACTION_REGISTRY.create(ACTION_UUID, "context", settings or {}, self.dependencies)
        assert isinstance(action, OutputLevelAction)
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

    def messages(self, event: str) -> list[dict[str, Any]]:
        return [message for message in self.stream_dock.messages if message["event"] == event]

    def rendered_image(self) -> str:
        image = self.messages("setImage")[-1]["payload"]["image"]
        prefix = "data:image/svg+xml;base64,"
        self.assertTrue(image.startswith(prefix))
        return base64.b64decode(image.removeprefix(prefix)).decode("utf-8")

    def test_appearance_selects_first_output_and_displays_state(self) -> None:
        action = self.create_action()

        action.on_will_appear(self.will_appear_event())

        self.assertEqual(action.settings.device_id, "nvidia")
        self.assertEqual(action.settings.output_id, "hdmi")
        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 0)
        rendered = self.rendered_image()
        self.assertIn(">65%</text>", rendered)
        self.assertIn('data-control-type="mute"', rendered)
        self.assertIn(">MUTE</text>", rendered)
        self.assertIn('data-output-icon="speaker"', rendered)
        self.assertIn(action._on_outputs_changed, self.wave_link.listeners)

    def test_partial_output_selection_is_completed_and_persisted(self) -> None:
        for settings, expected_ids in (
            ({"outputDeviceId": "interface"}, ("interface", "headphones")),
            ({"outputId": "headphones"}, ("interface", "headphones")),
            ({"outputDeviceId": "missing"}, ("nvidia", "hdmi")),
        ):
            with self.subTest(settings=settings):
                previous_settings_messages = len(self.messages("setSettings"))
                action = self.create_action(settings)

                action.on_will_appear(self.will_appear_event())

                self.assertEqual(
                    (action.settings.device_id, action.settings.output_id),
                    expected_ids,
                )
                self.assertEqual(
                    len(self.messages("setSettings")),
                    previous_settings_messages + 1,
                )

    def test_unavailable_saved_output_is_preserved_until_it_returns(self) -> None:
        action = self.create_action(
            {
                "outputDeviceId": "dock",
                "outputId": "line-out",
                "other": "value",
            }
        )

        action.on_will_appear(self.will_appear_event())

        expected_settings = OutputLevelSettings(
            device_id="dock",
            output_id="line-out",
            extra={"other": "value"},
        )
        self.assertEqual(action.settings, expected_settings)
        self.assertIn('data-output-unavailable="true"', self.rendered_image())

        restored = OutputState("dock", "line-out", "Dock Line Out", 0.35, False)
        self.wave_link.publish((self.hdmi, restored))

        self.assertEqual(action.settings, expected_settings)
        rendered = self.rendered_image()
        self.assertNotIn('data-output-unavailable="true"', rendered)
        self.assertIn(">35%</text>", rendered)

    def test_key_modes_control_only_the_selected_output(self) -> None:
        mute = self.create_action({"outputDeviceId": "nvidia", "outputId": "hdmi", "type": "mute"})
        mute.on_will_appear(self.will_appear_event())
        mute.on_key_down(self.key_down_event())

        set_level = self.create_action(
            {
                "outputDeviceId": "nvidia",
                "outputId": "hdmi",
                "type": "set",
                "set": 0.35,
                "fading": 1.5,
            }
        )
        set_level.on_will_appear(self.will_appear_event())
        set_level.on_key_down(self.key_down_event())
        set_image = self.rendered_image()

        adjust = self.create_action(
            {
                "outputDeviceId": "nvidia",
                "outputId": "hdmi",
                "type": "adjust",
                "adjust": -0.1,
            }
        )
        adjust.on_will_appear(self.will_appear_event())
        adjust.on_key_down(self.key_down_event())

        self.assertEqual(self.wave_link.toggled, [("nvidia", "hdmi")])
        self.assertEqual(
            self.wave_link.set_levels,
            [("nvidia", "hdmi", 0.35, 1.5)],
        )
        self.assertEqual(self.wave_link.adjusted, [("nvidia", "hdmi", -0.1)])
        self.assertIn('data-control-type="set"', set_image)
        self.assertIn(">SET</text>", set_image)
        self.assertIn(">-10%</text>", self.rendered_image())
        self.assertIn('data-control-type="adjust"', self.rendered_image())
        self.assertIn(">ADJ</text>", self.rendered_image())

    def test_dynamic_adjust_displays_current_output_level(self) -> None:
        action = self.create_action(
            {
                "outputDeviceId": "nvidia",
                "outputId": "hdmi",
                "type": "adjust",
                "adjust": 0.04,
                "style": "dynamic",
            }
        )

        action.on_will_appear(self.will_appear_event())

        self.assertIn(">65%</text>", self.rendered_image())

    def test_output_event_updates_mute_and_level(self) -> None:
        action = self.create_action({"outputDeviceId": "nvidia", "outputId": "hdmi"})
        action.on_will_appear(self.will_appear_event())

        self.wave_link.publish(
            (
                OutputState(
                    device_id="nvidia",
                    output_id="hdmi",
                    name=self.hdmi.name,
                    level=0.42,
                    is_muted=True,
                ),
            )
        )

        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 1)
        rendered = self.rendered_image()
        self.assertIn(">42%</text>", rendered)
        self.assertIn('stroke="#FF3C4E"', rendered)

    def test_property_inspector_receives_available_outputs(self) -> None:
        action = self.create_action({"outputDeviceId": "interface", "outputId": "headphones"})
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
            payload["outputs"],
            [
                {
                    "deviceId": "nvidia",
                    "outputId": "hdmi",
                    "name": "HDMI (NVIDIA High Definition Audio)",
                },
                {
                    "deviceId": "interface",
                    "outputId": "headphones",
                    "name": "Audio Interface — Headphones",
                },
            ],
        )
        self.assertEqual(payload["selectedDeviceId"], "interface")
        self.assertEqual(payload["selectedOutputId"], "headphones")

    def test_explicit_requests_resend_unchanged_outputs(self) -> None:
        action = self.create_action()
        action.on_will_appear(self.will_appear_event())
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(
                action=ACTION_UUID,
                context="context",
                device="device-uuid",
            )
        )
        initial = self.messages("sendToPropertyInspector")[-1]
        expected = [initial]

        for controller in ("Keypad", "Keypad", "Knob"):
            action.on_send_to_plugin(
                SendToPluginEvent(
                    action=ACTION_UUID,
                    context="context",
                    device="device-uuid",
                    message=PropertyInspectorMessage(
                        "getOutputs",
                        {"event": "getOutputs", "controller": controller},
                    ),
                )
            )
            expected.append(initial)
            self.assertEqual(self.messages("sendToPropertyInspector"), expected)

        self.wave_link.publish(self.wave_link.outputs)
        self.assertEqual(self.messages("sendToPropertyInspector"), expected)

    def test_encoder_press_rotation_and_meter_feedback(self) -> None:
        action = self.create_action(
            {"outputDeviceId": "nvidia", "outputId": "hdmi", "adjust": 0.02}
        )
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        initial = self.rendered_image()
        self.assertIn('width="200" height="100"', initial)
        self.assertIn('id="dialFill"', initial)
        self.assertIn('d="M14 1.5H186C193 1.5 198.5 7 198.5 14"', initial)
        self.assertIn('circle cx="79.5" cy="105" r="42.9"', initial)
        self.assertIn('data-level-meter="true"', initial)
        self.assertIn(action._on_output_meter_changed, self.wave_link.meter_listeners)

        self.wave_link.publish_meter("headphones", 0.9)
        unchanged_count = len(self.messages("setImage"))
        self.wave_link.publish_meter("hdmi", 0.64)
        self.assertEqual(len(self.messages("setImage")), unchanged_count + 1)
        self.assertIn('data-scale-value="64"', self.rendered_image())

        action.on_dial_down(self.dial_down_event())
        action.on_touch_tap(self.touch_tap_event())
        action.on_dial_rotate(self.dial_rotate_event(2))
        self.assertEqual(
            self.wave_link.toggled,
            [("nvidia", "hdmi"), ("nvidia", "hdmi")],
        )
        self.assertEqual(self.wave_link.adjusted, [("nvidia", "hdmi", 0.04)])
        self.assertIn('data-volume-slider="true"', self.rendered_image())
        action._cancel_volume_preview()

    def test_touchbar_supports_combined_and_volume_only_styles(self) -> None:
        combined = self.create_action({"outputDeviceId": "nvidia", "outputId": "hdmi"})
        combined.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))
        rendered = self.rendered_image()
        self.assertIn('data-touchbar="true" data-scale-mode="combined"', rendered)
        self.assertIn('data-volume-marker="true" data-volume-value="65"', rendered)

        volume = self.create_action(
            {
                "outputDeviceId": "nvidia",
                "outputId": "hdmi",
                "style": "volume-slider",
            }
        )
        volume.on_will_appear(self.will_appear_event(Controller.SECONDARY_SCREEN))
        rendered = self.rendered_image()
        self.assertIn('data-scale-mode="volume"', rendered)
        self.assertIn('data-volume-slider="true"', rendered)
        self.assertNotIn('data-volume-marker="true"', rendered)

    def test_virtual_keypad_coordinates_use_touchbar_behavior(self) -> None:
        action = self.create_action(
            {
                "outputDeviceId": "nvidia",
                "outputId": "hdmi",
                "type": "set",
                "set": 0.2,
            }
        )
        virtual_coordinates = Coordinates(-1, -1)
        action.on_will_appear(self.will_appear_event(Controller.KEYPAD, virtual_coordinates))

        action.on_key_down(self.key_down_event(Controller.KEYPAD, virtual_coordinates))

        self.assertEqual(self.wave_link.toggled, [("nvidia", "hdmi")])
        self.assertEqual(self.wave_link.set_levels, [])
        self.assertIn('data-touchbar="true"', self.rendered_image())

    def test_disappearance_unsubscribes_from_output_events(self) -> None:
        action = self.create_action({"outputDeviceId": "nvidia", "outputId": "hdmi"})
        action.on_will_appear(self.will_appear_event(Controller.KNOB))

        action.on_will_disappear()

        self.assertNotIn(action._on_outputs_changed, self.wave_link.listeners)
        self.assertNotIn(action._on_output_meter_changed, self.wave_link.meter_listeners)

    def test_operation_failure_shows_alert(self) -> None:
        self.wave_link.error = ConnectionError("Wave Link is offline")
        action = self.create_action({"outputDeviceId": "nvidia", "outputId": "hdmi"})
        action.on_will_appear(self.will_appear_event())

        action.on_key_down(self.key_down_event())

        self.assertEqual(len(self.messages("showAlert")), 1)


if __name__ == "__main__":
    unittest.main()
