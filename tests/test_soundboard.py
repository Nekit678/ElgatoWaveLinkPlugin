from __future__ import annotations

import unittest
from concurrent.futures import Future
from dataclasses import replace
from unittest.mock import Mock, call

from mirabox_sdk import (
    Controller,
    DidReceiveSettingsEvent,
    JsonCodecDecodeError,
    JsonObject,
    KeyDownEvent,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    PropertyInspectorMessage,
    SendToPluginEvent,
    WillAppearEvent,
)
from mirabox_sdk.testing import FakeStreamDockSender

from tests.test_action_controls import event_fields
from tests.test_presentation_rendering import PNG, svg
from wave_link_plugin.actions.soundboard import SoundboardAction
from wave_link_plugin.application.ports import WaveLinkPort
from wave_link_plugin.bootstrap import ACTION_REGISTRY
from wave_link_plugin.contracts import ActionDependencies
from wave_link_plugin.domain.models import SoundboardState, SoundCategoryState, SoundState

CATEGORY = "dffedd51-02de-4d83-b497-21ae9c5e70cb"
BELL = SoundState("bell", "Bell", CATEGORY, PNG)
CLICK = SoundState("click", "Click")
BOARD = SoundboardState("ready", (BELL, CLICK), (SoundCategoryState(CATEGORY, "FX"),))


class SoundboardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sender = FakeStreamDockSender()
        self.service = Mock(spec=WaveLinkPort)
        self.service.soundboard = BOARD

    def appear(self, settings: JsonObject) -> SoundboardAction:
        action = ACTION_REGISTRY.create(
            "com.nekit678.wave-link.soundboard",
            "key",
            settings,
            ActionDependencies(self.sender, self.service),
        )
        assert isinstance(action, SoundboardAction)
        self.action = action
        self.addCleanup(action.on_will_disappear)
        action.on_will_appear(
            WillAppearEvent(
                **event_fields(action),
                controller=Controller.KEYPAD,
                is_in_multi_action=False,
            )
        )
        self.listener = self.service.add_soundboard_listener.call_args.args[0]
        return action

    def press(self) -> None:
        self.action.on_key_down(KeyDownEvent(**event_fields(self.action), is_in_multi_action=False))

    def publish(self, board: SoundboardState) -> None:
        self.service.soundboard = board
        self.listener(board)

    def payloads(self, event: str) -> list[JsonObject]:
        return [
            data
            for msg in self.sender.messages
            if msg["event"] == event and isinstance(data := msg.get("payload"), dict)
        ]

    def label(self) -> str | None:
        uri = self.payloads("setImage")[-1]["image"]
        assert isinstance(uri, str)
        return svg(uri).findtext("{*}text")

    def test_default_is_saved_once_and_survives_removal_and_renaming(self) -> None:
        self.service.soundboard = SoundboardState()
        self.appear({"custom": [42]})
        self.assertEqual(self.payloads("setSettings"), [])
        self.publish(BOARD)
        self.assertEqual(self.label(), "Bell")
        self.publish(replace(BOARD, sounds=(CLICK,)))
        self.assertEqual(self.label(), "Unavailable")
        self.press()
        self.assertEqual(self.sender.messages[-1]["event"], "showAlert")
        self.service.refresh_soundboard.assert_called_once()
        self.service.trigger_sound.assert_not_called()
        self.publish(replace(BOARD, sounds=(CLICK, replace(BELL, name="Звонок"))))
        self.assertEqual(self.label(), "Звонок")
        self.press()
        self.press()
        self.assertEqual(self.service.trigger_sound.call_args_list, [call("bell"), call("bell")])
        self.assertEqual(
            self.payloads("setSettings"),
            [{"mode": "play", "categoryId": "all", "soundId": "bell", "custom": [42]}],
        )

    def test_settings_validate_ids_and_keep_the_previous_target_on_error(self) -> None:
        action = self.appear({"soundId": "click"})
        invalid: list[JsonObject] = [
            {"mode": "random"},
            {"soundId": 2},
            {"soundId": " "},
            {"categoryId": "bad"},
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(JsonCodecDecodeError):
                action.update_settings_from_wire(value)
        self.press()
        self.service.trigger_sound.assert_called_once_with("click")
        settings: JsonObject = {"mode": "shuffle", "soundId": "click", "categoryId": CATEGORY}
        action.update_settings_from_wire(settings)
        action.on_did_receive_settings(
            DidReceiveSettingsEvent(
                **event_fields(action),
                is_in_multi_action=False,
            )
        )
        self.assertEqual(self.label(), "FX")
        self.assertEqual(action.settings_codec.encode(action.settings), settings)
        self.press()
        self.service.trigger_random_sound.assert_called_once_with(CATEGORY)

    def test_shuffle_tracks_its_own_result_until_stopped(self) -> None:
        self.appear({"mode": "shuffle"})
        pending: Future[str] = Future()
        self.service.trigger_random_sound.return_value = pending
        self.press()
        self.service.trigger_random_sound.assert_called_once_with("all")
        pending.set_result("bell")
        self.publish(replace(BOARD, sounds=(BELL, replace(CLICK, is_playing=True))))
        self.assertEqual(self.label(), "All sounds")
        playing = replace(BOARD, sounds=(replace(BELL, is_playing=True, progress=0.25), CLICK))
        self.publish(playing)
        self.assertEqual(self.label(), "Bell")
        uri = self.payloads("setImage")[-1]["image"]
        assert isinstance(uri, str)
        self.assertIsNotNone(svg(uri).find("{*}circle[@stroke-dasharray]"))
        self.publish(BOARD)
        self.assertEqual(self.label(), "All sounds")
        self.publish(playing)
        self.assertEqual(self.label(), "All sounds")
        self.assertEqual(self.payloads("setState"), [{"state": 0}, {"state": 1}, {"state": 0}])
        self.assertEqual(self.payloads("setSettings"), [])

    def test_shuffle_ignores_out_of_order_replies_and_disappearing_context(self) -> None:
        action = self.appear({"mode": "shuffle"})
        first, second, third = Future[str](), Future[str](), Future[str]()
        self.service.trigger_random_sound.side_effect = [first, second, third]
        self.press()
        self.press()
        self.publish(
            replace(BOARD, sounds=tuple(replace(s, is_playing=True) for s in BOARD.sounds))
        )
        second.set_result("click")
        first.set_result("bell")
        self.assertEqual(self.label(), "Click")
        self.press()
        action.on_will_disappear()
        self.service.remove_soundboard_listener.assert_called_once_with(self.listener)
        before = self.sender.messages
        third.set_result("bell")
        self.publish(BOARD)
        self.assertEqual(self.sender.messages, before)

    def test_short_sound_can_finish_before_shuffle_reply(self) -> None:
        self.appear({"mode": "shuffle"})
        pending = Future[str]()
        self.service.trigger_random_sound.return_value = pending
        self.press()
        playing = replace(BOARD, sounds=(replace(BELL, is_playing=True), CLICK))
        self.publish(playing)
        self.publish(BOARD)
        pending.set_result("bell")
        self.publish(playing)
        self.assertEqual(self.label(), "All sounds")

    def test_settings_echo_preserves_shuffle_but_changing_category_clears_it(self) -> None:
        action = self.appear({"mode": "shuffle"})
        pending = Future[str]()
        self.service.trigger_random_sound.return_value = pending
        self.press()
        pending.set_result("bell")
        self.publish(replace(BOARD, sounds=(replace(BELL, is_playing=True), CLICK)))
        for category, label in (("all", "Bell"), (CATEGORY, "FX")):
            action.update_settings_from_wire({"mode": "shuffle", "categoryId": category})
            action.on_did_receive_settings(
                DidReceiveSettingsEvent(**event_fields(action), is_in_multi_action=False)
            )
            self.assertEqual(self.label(), label)

    def test_no_fallback_to_all_for_missing_or_empty_category(self) -> None:
        self.appear({"mode": "shuffle", "categoryId": CATEGORY})
        self.publish(replace(BOARD, categories=()))
        self.press()
        self.publish(replace(BOARD, sounds=(CLICK,)))
        self.press()
        self.service.trigger_random_sound.assert_not_called()
        self.publish(BOARD)
        self.press()
        self.service.trigger_random_sound.assert_called_once_with(CATEGORY)

    def test_failed_trigger_alerts_without_starting_playback_or_retrying(self) -> None:
        self.appear({"soundId": "click"})
        pending = Future[str]()
        self.service.trigger_sound.return_value = pending
        self.press()
        with self.assertLogs("wave_link_plugin.actions", "WARNING"):
            pending.set_exception(RuntimeError("rejected"))
        self.assertEqual(self.sender.messages[-1]["event"], "showAlert")
        self.assertEqual(self.payloads("setState"), [{"state": 0}])
        self.service.trigger_sound.assert_called_once_with("click")

    def test_uncategorized_requires_at_least_one_matching_sound(self) -> None:
        self.appear({"mode": "shuffle", "categoryId": "uncategorized"})
        self.publish(replace(BOARD, sounds=(BELL,)))
        self.press()
        self.service.trigger_random_sound.assert_not_called()
        self.publish(BOARD)
        self.press()
        self.service.trigger_random_sound.assert_called_once_with("uncategorized")

    def test_inspector_gets_choices_and_explicit_replies_but_no_art_or_progress(self) -> None:
        action = self.appear({"soundId": "bell"})
        fields = {"action": action.action, "context": action.context, "device": "device"}
        reply = "sendToPropertyInspector"
        self.assertEqual(self.payloads(reply), [])
        action.on_property_inspector_did_appear(PropertyInspectorDidAppearEvent(**fields))
        action.on_send_to_plugin(
            SendToPluginEvent(
                **fields,
                message=PropertyInspectorMessage("getSoundboard", {"event": "getSoundboard"}),
            )
        )
        self.assertEqual(
            self.payloads(reply),
            [
                {
                    "event": "soundboard",
                    "status": "ready",
                    "mode": "play",
                    "selectedSoundId": "bell",
                    "selectedCategoryId": "all",
                    "sounds": [
                        {"id": "bell", "name": "Bell", "categoryId": CATEGORY},
                        {"id": "click", "name": "Click", "categoryId": ""},
                    ],
                    "categories": [{"id": CATEGORY, "name": "FX"}],
                }
            ]
            * 2,
        )
        for p in (0.25, 0.251):
            self.publish(replace(BOARD, sounds=(replace(BELL, is_playing=True, progress=p), CLICK)))
        self.assertEqual(len(self.payloads("setImage")), 2)
        self.assertEqual(len(self.payloads(reply)), 2)
        self.publish(replace(BOARD, sounds=(CLICK,)))
        self.assertEqual(self.payloads(reply)[-1]["selectedSoundId"], "bell")
        action.on_property_inspector_did_disappear(PropertyInspectorDidDisappearEvent(**fields))
        self.publish(BOARD)
        self.assertEqual(len(self.payloads(reply)), 3)
