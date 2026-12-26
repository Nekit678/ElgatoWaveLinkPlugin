from __future__ import annotations

import unittest
from dataclasses import replace

from wave_link_plugin_next.application.selection import select_channel, select_mix, select_output
from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    MixState,
    OutputState,
)


class ChannelSelectionTests(unittest.TestCase):
    monitor = ChannelMixState("monitor", "Monitor", 0.75, False)
    stream = ChannelMixState("stream", "Stream", 0.25, True)
    music = ChannelState("music", "Music", False, mixes=(monitor, stream))
    mic = ChannelState("mic", "Mic", False)

    def test_selects_first_channel_and_first_mix_by_default(self) -> None:
        selected = select_channel((self.music, self.mic))

        self.assertTrue(selected.available)
        self.assertEqual((selected.channel_id, selected.mix_id), ("music", "monitor"))
        self.assertEqual(selected.channel, self.music)
        self.assertEqual(selected.channel_mix, self.monitor)

    def test_all_selects_whole_channel_even_when_mixes_appear(self) -> None:
        selected = select_channel((self.music, self.mic), "mic")
        self.assertTrue(selected.available)
        self.assertEqual(selected.mix_id, "all")

        mic = replace(self.mic, mixes=(self.stream,))
        restored = select_channel((mic,), selected.channel_id, selected.mix_id)
        self.assertTrue(restored.available)
        self.assertEqual(restored.channel, mic)
        self.assertIsNone(restored.channel_mix)

    def test_missing_channel_preserves_both_ids(self) -> None:
        missing = select_channel((self.mic,), "music", "stream")
        self.assertFalse(missing.available)
        self.assertIsNone(missing.channel)
        self.assertEqual((missing.channel_id, missing.mix_id), ("music", "stream"))

        restored = select_channel((self.mic, self.music), missing.channel_id, missing.mix_id)
        self.assertTrue(restored.available)
        self.assertEqual(restored.channel_mix, self.stream)

    def test_missing_mix_does_not_redirect_to_channel_or_other_mix(self) -> None:
        for mixes in ((), (self.monitor,)):
            with self.subTest(mixes=mixes):
                music = replace(self.music, mixes=mixes)
                selected = select_channel((music,), mix_id="stream")
                self.assertFalse(selected.available)
                self.assertEqual(selected.channel, music)
                self.assertIsNone(selected.channel_mix)
                self.assertEqual((selected.channel_id, selected.mix_id), ("music", "stream"))

    def test_empty_snapshot_leaves_partial_selection_intact(self) -> None:
        selected = select_channel((), "music")
        self.assertFalse(selected.available)
        self.assertEqual((selected.channel_id, selected.mix_id), ("music", None))


class MixSelectionTests(unittest.TestCase):
    monitor = MixState("monitor", "Monitor", 0.75, False)
    stream = MixState("stream", "Stream", 0.25, True)

    def test_default_waits_for_a_snapshot_then_selects_first_mix(self) -> None:
        self.assertIsNone(select_mix(()).mix_id)
        selected = select_mix((self.monitor, self.stream))
        self.assertEqual(selected.mix_id, "monitor")
        self.assertEqual(selected.mix, self.monitor)

    def test_saved_mix_is_preserved_until_it_returns(self) -> None:
        missing = select_mix((self.monitor,), "stream")
        self.assertFalse(missing.available)
        self.assertEqual(missing.mix_id, "stream")
        restored = select_mix((self.monitor, self.stream), missing.mix_id)
        self.assertTrue(restored.available)
        self.assertEqual(restored.mix, self.stream)


class OutputSelectionTests(unittest.TestCase):
    hdmi = OutputState("gpu", "hdmi", "HDMI", 0.7, False)
    phones = OutputState("dock", "phones", "Headphones", 0.5, True)
    outputs = (hdmi, phones)

    def test_completes_partial_ids_and_falls_back_to_first_output(self) -> None:
        for device_id, output_id, expected in (
            (None, None, self.hdmi),
            ("dock", None, self.phones),
            (None, "phones", self.phones),
            ("unknown", None, self.hdmi),
            (None, "unknown", self.hdmi),
        ):
            with self.subTest(device_id=device_id, output_id=output_id):
                selected = select_output(self.outputs, device_id, output_id)
                self.assertTrue(selected.available)
                self.assertEqual(selected.output, expected)
                self.assertEqual(selected.device_id, expected.device_id)
                self.assertEqual(selected.output_id, expected.output_id)

    def test_full_selection_requires_both_ids_on_the_same_output(self) -> None:
        missing = select_output(self.outputs, "dock", "hdmi")
        self.assertFalse(missing.available)
        self.assertEqual((missing.device_id, missing.output_id), ("dock", "hdmi"))

        dock_hdmi = replace(self.hdmi, device_id="dock")
        restored = select_output((*self.outputs, dock_hdmi), missing.device_id, missing.output_id)
        self.assertEqual(restored.output, dock_hdmi)

    def test_empty_snapshot_preserves_partial_selection(self) -> None:
        selected = select_output((), output_id="phones")
        self.assertFalse(selected.available)
        self.assertEqual((selected.device_id, selected.output_id), (None, "phones"))
