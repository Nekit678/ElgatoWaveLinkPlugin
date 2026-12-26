from __future__ import annotations

import base64
import unittest
from concurrent.futures import Future
from dataclasses import replace
from typing import Any
from unittest.mock import Mock

from mirabox_sdk import (
    Action,
    Controller,
    Coordinates,
    JsonObject,
    PropertyInspectorDidAppearEvent,
    PropertyInspectorDidDisappearEvent,
    PropertyInspectorMessage,
    SendToPluginEvent,
    WillAppearEvent,
)
from mirabox_sdk.testing import FakeStreamDockSender

from wave_link_plugin_next.application.ports import WaveLinkPort
from wave_link_plugin_next.bootstrap import ACTION_REGISTRY
from wave_link_plugin_next.contracts import ActionDependencies
from wave_link_plugin_next.domain.models import ChannelMixState, ChannelState, MixState, OutputState

_Action = Action[Any, ActionDependencies]


class ActionInspectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sender = FakeStreamDockSender()
        self.service = Mock(spec=WaveLinkPort)
        mix = ChannelMixState("stream", "Stream", 0.6, False)
        self.service.channels = (ChannelState("mic", "Mic", False, mixes=(mix,)),)
        self.service.mixes = (MixState("stream", "Stream", 0.4, False),)
        self.service.outputs = (OutputState("usb", "phones", "Headphones", 0.7, False),)
        for collection in ("channels", "mixes", "outputs"):
            future: Future[Any] = Future()
            future.set_result(getattr(self.service, collection))
            getattr(self.service, f"refresh_{collection}").return_value = future

    def open_inspector(
        self, name: str, settings: JsonObject, coordinates: Coordinates | None = None
    ) -> _Action:
        uuid = f"com.nekit678.wave-link.{name}"
        dependencies = ActionDependencies(self.sender, self.service)
        action = ACTION_REGISTRY.create(uuid, "context", settings, dependencies)
        assert action is not None
        self.addCleanup(action.on_will_disappear)
        action.on_will_appear(
            WillAppearEvent(
                action=uuid,
                context="context",
                device="device",
                settings=settings,
                coordinates=coordinates or Coordinates(0, 0),
                controller=Controller.KEYPAD,
                is_in_multi_action=False,
            )
        )
        self.assertEqual(self.replies(), [])
        action.on_property_inspector_did_appear(
            PropertyInspectorDidAppearEvent(action=uuid, context="context", device="device")
        )
        return action

    def replies(self) -> list[JsonObject]:
        return [m for m in self.sender.messages if m["event"] == "sendToPropertyInspector"]

    @staticmethod
    def request(action: _Action, name: str, controller: str = "Keypad") -> None:
        action.on_send_to_plugin(
            SendToPluginEvent(
                action=action.action,
                context=action.context,
                device="device",
                message=PropertyInspectorMessage(name, {"event": name, "controller": controller}),
            )
        )

    def check_updates(
        self,
        action: _Action,
        collection: str,
        subscribe: Mock,
        option: JsonObject,
        selected: JsonObject,
    ) -> None:
        item = getattr(self.service, collection)[0]
        listener = subscribe.call_args.args[0]

        def publish(*items: ChannelState | MixState | OutputState) -> None:
            setattr(self.service, collection, items)
            listener(items)

        def reply(*options: JsonObject) -> JsonObject:
            return {
                "event": "sendToPropertyInspector",
                "action": action.action,
                "context": "context",
                "payload": {"event": collection, collection: list(options), **selected},
            }

        expected = [reply(option)]
        self.assertEqual(self.replies(), expected)
        for _ in range(2):
            self.request(action, f"get{collection.capitalize()}")
            expected.append(reply(option))
            self.assertEqual(self.replies(), expected)

        publish(replace(item, level=0.1, is_muted=True))
        self.assertEqual(self.replies(), expected)
        publish(replace(item, name="Renamed"))
        expected.append(reply({**option, "name": "Renamed"}))
        self.assertEqual(self.replies(), expected)
        publish()
        expected.append(reply())
        self.assertEqual(self.replies(), expected)

        action.on_property_inspector_did_disappear(
            PropertyInspectorDidDisappearEvent(
                action=action.action, context="context", device="device"
            )
        )
        publish(item)
        self.assertEqual(self.replies(), expected)
        self.assertNotIn("setSettings", [m["event"] for m in self.sender.messages])

    def test_channels_preserve_missing_mix_and_offer_all(self) -> None:
        self.check_updates(
            self.open_inspector("channel-control", {"channelId": "mic", "mixId": "missing"}),
            "channels",
            self.service.add_channel_listener,
            {
                "id": "mic",
                "name": "Mic",
                "mixes": [{"id": "all", "name": "All"}, {"id": "stream", "name": "Stream"}],
            },
            {"selectedChannelId": "mic", "selectedMixId": "missing"},
        )

    def test_mixes_preserve_missing_master_mix(self) -> None:
        self.check_updates(
            self.open_inspector("mix-level", {"mixId": "missing"}),
            "mixes",
            self.service.add_mix_listener,
            {"id": "stream", "name": "Stream"},
            {"selectedMixId": "missing"},
        )

    def test_outputs_preserve_missing_device_with_same_output_id(self) -> None:
        self.check_updates(
            self.open_inspector("output-level", {"outputDeviceId": "dock", "outputId": "phones"}),
            "outputs",
            self.service.add_output_listener,
            {"deviceId": "usb", "outputId": "phones", "name": "Headphones"},
            {"selectedDeviceId": "dock", "selectedOutputId": "phones"},
        )

    def assert_touchbar(self) -> None:
        payload = [m["payload"] for m in self.sender.messages if m["event"] == "setImage"][-1]
        assert isinstance(payload, dict) and isinstance(payload["image"], str)
        svg = base64.b64decode(payload["image"].split(",", 1)[1])
        self.assertIn(b'data-touchbar="true"', svg)
        self.service.add_channel_meter_listener.assert_called_once()
        self.service.remove_channel_meter_listener.assert_not_called()
        self.assertEqual(len(self.replies()), 2)

    def test_inspector_can_restore_secondary_screen(self) -> None:
        action = self.open_inspector("channel-control", {"channelId": "mic", "mixId": "all"})
        self.service.add_channel_meter_listener.assert_not_called()
        self.request(action, "getChannels", "SecondaryScreen")
        self.assert_touchbar()

    def test_keypad_request_does_not_override_virtual_touchbar(self) -> None:
        action = self.open_inspector(
            "channel-control", {"channelId": "mic", "mixId": "all"}, Coordinates(-1, -1)
        )
        self.request(action, "getChannels", "Keypad")
        self.assert_touchbar()
