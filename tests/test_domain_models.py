from __future__ import annotations

import unittest
from dataclasses import FrozenInstanceError, replace

from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    LevelControlType,
    MixState,
    OutputState,
)


class AudioStateTests(unittest.TestCase):
    def test_channel_and_mix_levels_are_independent(self) -> None:
        stream = ChannelMixState("stream", "Stream", 0.25, True, image_name="stream")
        monitor = ChannelMixState("monitor", "Monitor", 1.0, False)
        channel = ChannelState("music", "Music", False, mixes=(stream, monitor), level=0.8)
        updated = replace(channel, mixes=(replace(stream, level=0.4), monitor))

        self.assertEqual(updated.level, 0.8)
        self.assertEqual(updated.mixes[0].level, 0.4)
        self.assertTrue(updated.mixes[0].is_muted)
        self.assertEqual(updated.mixes[0].image_name, "stream")
        self.assertEqual(updated.mixes[1], monitor)
        self.assertEqual(channel.mixes[0].level, 0.25)

    def test_channel_can_have_no_mixes(self) -> None:
        channel = ChannelState("music", "Music", False, level=0.0)
        self.assertEqual(channel.mixes, ())

    def test_channel_requires_an_immutable_collection_of_channel_mixes(self) -> None:
        channel = ChannelState("music", "Music", False, level=0.8)
        stream = ChannelMixState("stream", "Stream", 0.25, True)
        master = MixState("stream", "Stream", 0.5, False)
        self.assertRaises(TypeError, replace, channel, mixes=[stream])
        self.assertRaises(TypeError, replace, channel, mixes=(master,))

    def test_outputs_are_distinguished_by_device_and_output(self) -> None:
        output = OutputState("dock", "phones", "Headphones", 0.5, False)
        self.assertNotEqual(output, replace(output, device_id="interface"))
        self.assertNotEqual(output, replace(output, output_id="line-out"))


class AudioStateValidationTests(unittest.TestCase):
    states = (
        ChannelState("music", "Music", False, level=0.5),
        ChannelMixState("stream", "Stream", 0.5, False),
        MixState("stream", "Stream", 0.5, False),
        OutputState("dock", "phones", "Headphones", 0.5, False),
    )

    def test_snapshots_are_immutable(self) -> None:
        for state in self.states:
            with self.subTest(state=type(state).__name__):
                self.assertRaises(FrozenInstanceError, setattr, state, "level", 0.75)

    def test_levels_must_be_in_the_closed_unit_interval(self) -> None:
        for state in self.states:
            for level in (0.0, 1.0):
                with self.subTest(state=type(state).__name__, level=level):
                    self.assertEqual(replace(state, level=level).level, level)
            for level in (-0.01, 1.01, float("nan"), float("inf"), -float("inf")):
                with self.subTest(state=type(state).__name__, level=level):
                    self.assertRaises(ValueError, replace, state, level=level)

    def test_level_and_mute_cannot_be_interchanged(self) -> None:
        for state in self.states:
            with self.subTest(state=type(state).__name__):
                self.assertRaises(TypeError, replace, state, level=True)
                self.assertRaises(TypeError, replace, state, is_muted=1)


class LevelControlTypeTests(unittest.TestCase):
    def test_matches_saved_control_modes(self) -> None:
        self.assertIs(LevelControlType("mute"), LevelControlType.MUTE)
        self.assertIs(LevelControlType("set"), LevelControlType.SET)
        self.assertIs(LevelControlType("adjust"), LevelControlType.ADJUST)
        with self.assertRaises(ValueError):
            LevelControlType("volume")
