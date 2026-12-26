from __future__ import annotations

import asyncio
import base64
import json
import threading
import unittest
from unittest.mock import Mock, patch

from mirabox_sdk import JsonObject
from mirabox_sdk.testing import StreamDockHarness

from tests.test_manifest import MANIFEST_PATH, PLUGIN_ID
from tests.test_plugin import launch_arguments
from tests.wave_link_fakes import FakeWaveLinkAdapter
from wave_link_plugin_next import bootstrap
from wave_link_plugin_next.infrastructure.wave_link.service import WaveLinkService


def key(action: str, context: str, settings: JsonObject, column: int = 0) -> JsonObject:
    return {
        "action": f"{PLUGIN_ID}.{action}",
        "context": context,
        "device": "device-uuid",
        "payload": {
            "controller": "Keypad",
            "coordinates": {"column": column, "row": 0},
            "isInMultiAction": False,
            "settings": settings,
        },
    }


class ActionIntegrationTests(unittest.TestCase):
    def test_registered_actions_match_the_manifest(self) -> None:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertCountEqual(
            bootstrap.ACTION_REGISTRY.action_uuids,
            [action["UUID"] for action in manifest["Actions"]],
        )

    def start_plugin(self) -> StreamDockHarness:
        self.adapter = FakeWaveLinkAdapter()
        service = WaveLinkService(client_factory=Mock(return_value=self.adapter))
        with (
            patch.object(bootstrap, "WaveLinkService", return_value=service) as factory,
            patch.object(bootstrap, "create_stream_dock_application", StreamDockHarness),
        ):
            host = bootstrap.build_application(launch_arguments())
        factory.assert_called_once_with()
        assert isinstance(host, StreamDockHarness)
        self.enterContext(host)
        service.refresh_channels().result(timeout=2)
        return host

    def test_mute_interrupts_a_shared_mix_fade_and_updates_both_keys(self) -> None:
        host = self.start_plugin()
        fade = key(
            "mix-level", "fade", {"mixId": "monitor", "type": "set", "set": 0.5, "fading": 0.2}
        )
        mute = key("mix-level", "mute", {"mixId": "monitor", "type": "mute"}, column=1)
        host.send_event("willAppear", **fade)
        host.send_event("willAppear", **mute)
        host.wait_for_events(2)

        pending = threading.Event()
        cancelled = threading.Event()
        write = self.adapter.api.set_mix_level

        async def hold_final_step(mix_id: str, level: float) -> None:
            if level == 0.5:
                pending.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise
            await write(mix_id, level)

        with patch.object(self.adapter.api, "set_mix_level", hold_final_step):
            host.send_event("keyDown", **fade)
            self.assertTrue(pending.wait(timeout=2))
            host.send_event("keyDown", **mute)
            host.wait_for_events(4)
            self.assertTrue(cancelled.wait(timeout=2))

        images = self.wait_for_muted_images(host)
        host.stop()
        host.stop()
        self.assertEqual(self.adapter.api.master_mix_level_calls, [("monitor", 0.6)])
        self.assertEqual(self.adapter.api.master_mix_mute_calls, [("monitor", True)])
        for context, history in images.items():
            host.assert_command("setState", context=context, payload={"state": 1})
            self.assertNotEqual(history[0], history[-1])
        # The Set key retains its preset. The Mute key tracks the last confirmed step.
        self.assertEqual(len(images["fade"]), 2)
        self.assertEqual(len(images["mute"]), 3)
        self.assertIn(">50%</text>", images["fade"][-1])
        self.assertIn(">70%</text>", images["mute"][0])
        self.assertIn(">60%</text>", images["mute"][1])
        self.assertIn(">60%</text>", images["mute"][-1])
        self.assertNotIn("showAlert", [message["event"] for message in host.messages])
        self.assertEqual((self.adapter.start_calls, self.adapter.stop_calls), (1, 1))
        outcome = host.application.shutdown_outcome
        assert outcome is not None
        self.assertTrue(outcome.successful)

    def wait_for_muted_images(self, host: StreamDockHarness) -> dict[str, list[str]]:
        images: dict[str, list[str]] = {"fade": [], "mute": []}
        muted: set[str] = set()
        while len(muted) < 2:
            message = host.receive()
            self.assertNotEqual(message["event"], "showAlert")
            if message["event"] != "setImage":
                continue
            context, payload = message["context"], message["payload"]
            assert isinstance(context, str) and isinstance(payload, dict)
            image = payload["image"]
            assert isinstance(image, str)
            svg = base64.b64decode(image.split(",", 1)[1]).decode()
            images[context].append(svg)
            if 'stroke="#FF3C4E"' in svg:
                muted.add(context)
        return images

    def test_default_channel_selection_preserves_unknown_settings(self) -> None:
        host = self.start_plugin()
        channel = key("channel-control", "default", {"custom": {"value": 42}})
        host.send_event("willAppear", **channel)
        host.wait_for_events(1)
        host.assert_command(
            "setSettings",
            context="default",
            payload={
                "custom": {"value": 42},
                "channelId": "microphone",
                "mixId": "monitor",
                "type": "mute",
                "set": 1.0,
                "fading": 0.0,
                "adjust": 0.01,
                "style": "static",
            },
        )

    def test_failed_output_write_alerts_the_requesting_key(self) -> None:
        host = self.start_plugin()
        output = key("output-level", "speaker", {"outputDeviceId": "nvidia", "outputId": "hdmi"})
        host.send_event("willAppear", **output)
        host.wait_for_events(1)
        with (
            patch.object(
                self.adapter.api, "set_output_mute", side_effect=RuntimeError("rejected")
            ) as write,
            self.assertLogs("wave_link_plugin_next", "WARNING") as logs,
        ):
            host.send_event("keyDown", **output)
            host.wait_for_events(2)
            while True:
                message = host.receive()
                if message["event"] == "showAlert":
                    self.assertEqual(message["context"], "speaker")
                    break
        write.assert_awaited_once_with("nvidia", "hdmi", True)
        self.assertTrue(any("rejected" in line for line in logs.output))
