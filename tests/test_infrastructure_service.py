from __future__ import annotations

import asyncio
import threading
import unittest
from concurrent.futures import CancelledError
from dataclasses import replace
from unittest.mock import Mock, patch

from wavelink_adapter import (
    ChannelMixUpdate,
    ChannelUpdate,
    MixUpdate,
    OutputDeviceUpdate,
    OutputUpdate,
    SetOutputDeviceParams,
)

from tests.wave_link_fakes import FakeWaveLinkAdapter
from wave_link_plugin_next.application.ports import WaveLinkPort
from wave_link_plugin_next.domain.models import ChannelState, MixState, OutputState
from wave_link_plugin_next.infrastructure.wave_link.service import WaveLinkService


class WaveLinkServiceCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        adapter = FakeWaveLinkAdapter()
        self.client = adapter.api
        self.service: WaveLinkPort = WaveLinkService(client_factory=Mock(return_value=adapter))
        self.addCleanup(self.service.stop)
        self.service.start()
        self.service.refresh_channels().result(timeout=1)

    def test_channel_commands_read_external_changes_before_mute_and_adjust(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)
        initial = self.service.channels[0]
        level = self.service.set_channel_level("microphone", 0.3).result(timeout=1)
        self.assertEqual(level, replace(initial, level=0.3))
        self.assertEqual(snapshots[-1][0], level)

        self.client.channels[0].is_muted = True
        unmuted = self.service.toggle_channel_mute("microphone").result(timeout=1)
        self.assertFalse(unmuted.is_muted)
        self.assertEqual(self.client.mute_calls, [("microphone", False)])

        self.client.channels[0].level = 0.98
        adjusted = self.service.adjust_channel_level("microphone", 0.1).result(timeout=1)
        self.assertEqual(adjusted, replace(initial, level=1.0))
        self.assertEqual(self.client.level_calls, [("microphone", 0.3), ("microphone", 1.0)])
        self.assertEqual(snapshots[-1][0], adjusted)

    def test_channel_mix_commands_update_only_the_selected_pair(self) -> None:
        snapshots: list[tuple[ChannelState, ...]] = []
        self.service.add_channel_listener(snapshots.append)
        microphone, music = self.service.channels
        monitor, stream = microphone.mixes
        target = ("microphone", "stream")

        level = self.service.set_channel_mix_level(*target, 0.25).result(timeout=1)
        adjusted = self.service.adjust_channel_mix_level(*target, -0.5).result(timeout=1)
        unmuted = self.service.toggle_channel_mix_mute(*target).result(timeout=1)

        self.assertEqual(level, replace(stream, level=0.25))
        self.assertEqual(adjusted, replace(stream, level=0.0))
        self.assertEqual(unmuted, replace(adjusted, is_muted=False))
        self.assertEqual(self.client.mix_level_calls, [(*target, 0.25), (*target, 0.0)])
        self.assertEqual(self.client.mix_mute_calls, [(*target, False)])
        self.assertEqual(snapshots[-1], (replace(microphone, mixes=(monitor, unmuted)), music))
        self.assertEqual(self.service.channels, snapshots[-1])

    def test_master_mix_commands_preserve_channel_levels(self) -> None:
        snapshots: list[tuple[MixState, ...]] = []
        self.service.add_mix_listener(snapshots.append)
        channels = self.service.channels
        initial = self.service.mixes[1]

        unmuted = self.service.toggle_mix_mute("stream").result(timeout=1)
        level = self.service.set_mix_level("stream", 0.25).result(timeout=1)
        adjusted = self.service.adjust_mix_level("stream", 0.5).result(timeout=1)

        self.assertEqual(unmuted, replace(initial, is_muted=False))
        self.assertEqual(level, replace(unmuted, level=0.25))
        self.assertEqual(adjusted, replace(unmuted, level=0.75))
        self.assertEqual(self.client.master_mix_mute_calls, [("stream", False)])
        self.assertEqual(self.client.master_mix_level_calls, [("stream", 0.25), ("stream", 0.75)])
        self.assertEqual(snapshots[-1][1], adjusted)
        self.assertEqual(self.service.channels, channels)

    def test_output_commands_preserve_other_outputs(self) -> None:
        snapshots: list[tuple[OutputState, ...]] = []
        self.service.add_output_listener(snapshots.append)
        hdmi, phones, line = self.service.outputs
        target = ("interface", "headphones")

        unmuted = self.service.toggle_output_mute(*target).result(timeout=1)
        level = self.service.set_output_level(*target, 0.75).result(timeout=1)
        adjusted = self.service.adjust_output_level(*target, -0.25).result(timeout=1)

        self.assertEqual(unmuted, replace(phones, is_muted=False))
        self.assertEqual(level, replace(unmuted, level=0.75))
        self.assertEqual(adjusted, replace(unmuted, level=0.5))
        self.assertEqual(self.client.output_mute_calls, [(*target, False)])
        self.assertEqual(self.client.output_level_calls, [(*target, 0.75), (*target, 0.5)])
        self.assertEqual(snapshots[-1], (hdmi, adjusted, line))
        self.assertEqual(self.service.outputs, snapshots[-1])

    def test_failed_write_never_publishes_the_requested_level(self) -> None:
        levels: list[float] = []
        self.service.add_mix_listener(lambda mixes: levels.append(mixes[0].level))
        with patch.object(self.client, "set_mix_level", side_effect=RuntimeError("write failed")):
            change = self.service.set_mix_level("monitor", 0.2)
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                change.result(timeout=1)

        self.assertEqual(self.service.mixes[0].level, 0.7)
        self.assertNotIn(0.2, levels)
        self.service.set_mix_level("monitor", 0.3).result(timeout=1)
        self.assertEqual(levels[-1], 0.3)

    def test_confirmations_override_requested_values_even_for_zero_and_false(self) -> None:
        with patch.object(
            self.client, "set_mix_level", return_value=MixUpdate("monitor", level=0.7)
        ):
            mix = self.service.set_mix_level("monitor", 0.75).result(timeout=1)
        self.assertEqual(mix.level, 0.7)
        self.assertEqual(self.service.mixes[0], mix)

        with patch.object(
            self.client,
            "set_channel_mute",
            return_value=ChannelUpdate("microphone", is_muted=False),
        ):
            channel = self.service.toggle_channel_mute("microphone").result(timeout=1)
        self.assertFalse(channel.is_muted)
        self.assertEqual(self.service.channels[0], channel)

        reply = ChannelUpdate(
            "microphone",
            mixes=[
                ChannelMixUpdate("stream", level=0.5),
                ChannelMixUpdate(mix_id="monitor", level=0.0),
            ],
        )
        with patch.object(self.client, "set_channel_mix_level", return_value=reply):
            entry = self.service.set_channel_mix_level("microphone", "monitor", 0.01).result(
                timeout=1
            )
        self.assertEqual(entry.level, 0.0)
        self.assertEqual(self.service.channels[0].mixes[0], entry)

        device = OutputDeviceUpdate(
            "interface",
            outputs=[OutputUpdate("line-out", level=0.8), OutputUpdate("headphones", level=0.3)],
        )
        for result in (device, SetOutputDeviceParams(output_device=device)):
            with patch.object(self.client, "set_output_level", return_value=result):
                output = self.service.set_output_level("interface", "headphones", 0.33).result(
                    timeout=1
                )
            self.assertEqual(output.level, 0.3)
            self.assertEqual(self.service.outputs[1], output)

    def test_missing_targets_fail_without_writes(self) -> None:
        with self.assertRaises(LookupError):
            self.service.toggle_channel_mute("missing").result(timeout=1)
        with self.assertRaises(LookupError):
            self.service.toggle_channel_mix_mute("music", "monitor").result(timeout=1)
        with self.assertRaises(LookupError):
            self.service.toggle_mix_mute("missing").result(timeout=1)
        with self.assertRaises(LookupError):
            self.service.toggle_output_mute("nvidia", "headphones").result(timeout=1)
        self.assertEqual(self.client.mute_calls, [])
        self.assertEqual(self.client.mix_mute_calls, [])
        self.assertEqual(self.client.master_mix_mute_calls, [])
        self.assertEqual(self.client.output_mute_calls, [])

    def test_invalid_values_are_rejected_synchronously(self) -> None:
        with self.assertRaises(TypeError):
            self.service.set_channel_level("music", True)
        with self.assertRaises(ValueError):
            self.service.set_channel_mix_level("music", "stream", 0.1, 5.1)
        with self.assertRaises(ValueError):
            self.service.set_mix_level("monitor", float("nan"))
        with self.assertRaises(ValueError):
            self.service.adjust_output_level("nvidia", "hdmi", -1.1)

    def test_adjust_interrupts_a_fade_for_both_listeners_while_other_targets_run(self) -> None:
        first: list[float] = []
        second: list[float] = []
        self.service.add_mix_listener(lambda mixes: first.append(mixes[0].level))
        self.service.add_mix_listener(lambda mixes: second.append(mixes[0].level))
        pending = threading.Event()
        write = self.client.set_mix_level

        async def hold_final_step(mix_id: str, level: float) -> None:
            if level == 0.5:
                pending.set()
                await asyncio.Event().wait()
            await write(mix_id, level)

        with patch.object(self.client, "set_mix_level", hold_final_step):
            fade = self.service.set_mix_level("monitor", 0.5, fade_seconds=0.2)
            self.assertTrue(pending.wait(timeout=1))
            self.assertEqual(first[-1], 0.6)
            muted = self.service.toggle_channel_mute("microphone").result(timeout=1)
            self.assertTrue(muted.is_muted)
            self.assertFalse(fade.done())
            adjusted = self.service.adjust_mix_level("monitor", 0.05).result(timeout=1)
            with self.assertRaises(CancelledError):
                fade.result(timeout=1)

        self.assertEqual(self.client.master_mix_level_calls, [("monitor", 0.6), ("monitor", 0.65)])
        self.assertEqual(adjusted.level, 0.65)
        self.assertEqual(first[-1], adjusted.level)
        self.assertNotIn(0.5, first)
        self.assertEqual(second, first)
