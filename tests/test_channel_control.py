from __future__ import annotations

import unittest
from concurrent.futures import Future
from typing import Any

from wave_link_plugin.actions.channel_control import ChannelControlAction
from wave_link_plugin.contracts import ActionDependencies, ChannelState

ACTION_UUID = "com.nekit678.wave-link.channel-control"


def completed_future(result: Any = None, error: Exception | None = None) -> Future[Any]:
    future: Future[Any] = Future()
    if error is None:
        future.set_result(result)
    else:
        future.set_exception(error)
    return future


class FakeStreamDockSender:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def send(self, message: dict[str, Any]) -> None:
        self.messages.append(message)


class FakeWaveLinkService:
    def __init__(self, channels: tuple[ChannelState, ...]) -> None:
        self.channels = channels
        self.listeners: set[Any] = set()
        self.toggled_channel_ids: list[str] = []
        self.toggle_error: Exception | None = None

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def add_channel_listener(self, listener: Any) -> None:
        self.listeners.add(listener)

    def remove_channel_listener(self, listener: Any) -> None:
        self.listeners.discard(listener)

    def refresh_channels(self) -> Future[tuple[ChannelState, ...]]:
        return completed_future(self.channels)

    def toggle_channel_mute(self, channel_id: str) -> Future[ChannelState]:
        self.toggled_channel_ids.append(channel_id)
        if self.toggle_error is not None:
            return completed_future(error=self.toggle_error)
        channel = next(channel for channel in self.channels if channel.id == channel_id)
        return completed_future(channel)

    def publish(self, channels: tuple[ChannelState, ...]) -> None:
        self.channels = channels
        for listener in tuple(self.listeners):
            listener(channels)


class ChannelControlActionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.channels = (
            ChannelState("microphone", "Microphone", False),
            ChannelState("music", "Music", True),
        )
        self.wave_link = FakeWaveLinkService(self.channels)
        self.stream_dock = FakeStreamDockSender()
        self.dependencies = ActionDependencies(
            stream_dock=self.stream_dock,
            wave_link=self.wave_link,
        )

    def create_action(self, settings: dict[str, Any] | None = None) -> ChannelControlAction:
        return ChannelControlAction(
            ACTION_UUID,
            "context",
            settings or {},
            self.dependencies,
        )

    def messages(self, event: str) -> list[dict[str, Any]]:
        return [message for message in self.stream_dock.messages if message["event"] == event]

    def test_appearance_selects_first_channel_and_displays_its_state(self) -> None:
        action = self.create_action()

        action.on_will_appear({})

        self.assertEqual(action.settings["channelId"], "microphone")
        self.assertEqual(self.messages("setTitle")[-1]["payload"]["title"], "Microphone")
        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 0)
        self.assertIn(action._on_channels_changed, self.wave_link.listeners)

    def test_key_and_dial_toggle_the_configured_channel(self) -> None:
        action = self.create_action({"channelId": "music"})
        action.on_will_appear({})

        action.on_key_down({})
        action.on_dial_down({})

        self.assertEqual(self.wave_link.toggled_channel_ids, ["music", "music"])

    def test_channel_event_updates_muted_state(self) -> None:
        action = self.create_action({"channelId": "microphone"})
        action.on_will_appear({})

        self.wave_link.publish(
            (
                ChannelState("microphone", "Microphone", True),
                self.channels[1],
            )
        )

        self.assertEqual(self.messages("setState")[-1]["payload"]["state"], 1)

    def test_missing_channel_falls_back_to_first_available_channel(self) -> None:
        action = self.create_action({"channelId": "removed", "other": "value"})

        action.on_will_appear({})

        self.assertEqual(action.settings, {"channelId": "microphone", "other": "value"})

    def test_toggle_failure_shows_alert(self) -> None:
        self.wave_link.toggle_error = ConnectionError("Wave Link is offline")
        action = self.create_action({"channelId": "microphone"})
        action.on_will_appear({})

        with self.assertLogs("wave_link_plugin.actions.channel_control", level="WARNING"):
            action.on_key_down({})

        self.assertEqual(len(self.messages("showAlert")), 1)

    def test_disappearance_unsubscribes_from_channel_events(self) -> None:
        action = self.create_action()
        action.on_will_appear({})

        action.on_will_disappear()

        self.assertNotIn(action._on_channels_changed, self.wave_link.listeners)


if __name__ == "__main__":
    unittest.main()
