from __future__ import annotations

import unittest
from dataclasses import replace

from wave_link_plugin_next.domain.models import (
    ChannelMixState,
    ChannelState,
    LevelControlType,
    MixState,
    OutputState,
)
from wave_link_plugin_next.presentation.feedback import (
    LevelControlStyle,
    channel_target,
    display_feedback,
    key_feedback,
    mix_target,
    output_target,
)


class FeedbackTests(unittest.TestCase):
    stream = ChannelMixState("stream", "Stream", 0.125, True, image_name="game")
    music = ChannelState("music", "Music", False, image="cover", mixes=(stream,), level=0.8)
    master = MixState("stream", "Stream", 0.625, False)
    phones = OutputState("dock", "phones", "Headphones", 0.425, True)

    def test_channel_and_pair_have_independent_states_and_meter_keys(self) -> None:
        channel = channel_target(self.music, None, all_mixes=True)
        pair = channel_target(self.music, self.stream)
        self.assertEqual(
            (channel.level, channel.state, channel.meter_key), (0.8, 0, ("music", None))
        )
        self.assertEqual((pair.level, pair.state, pair.meter_key), (0.125, 1, ("music", "stream")))
        self.assertEqual(key_feedback(channel).percentage_text, "80%")
        self.assertEqual(key_feedback(pair).percentage_text, "13%")
        self.assertEqual(pair.channel_image, "cover")
        self.assertEqual(mix_target(self.master).meter_key, "stream")
        self.assertEqual(output_target(self.phones).meter_key, "phones")

    def test_missing_targets_have_no_meter_and_preserve_the_missing_kind(self) -> None:
        for target, missing in (
            (channel_target(None, None, all_mixes=True), "channel"),
            (channel_target(self.music, None), "mix"),
            (mix_target(None), "mix"),
            (output_target(None), "output"),
        ):
            with self.subTest(target=target):
                self.assertEqual(target.unavailable, missing)
                self.assertIsNone(target.meter_key)
                self.assertEqual((target.level, target.state), (0.0, 1))

    def test_key_text_depends_on_operation_style_and_target(self) -> None:
        for target, step, current in (
            (channel_target(self.music, self.stream), "5%", "13%"),
            (mix_target(self.master), "+5%", "62.5%"),
            (output_target(self.phones), "+5%", "42.5%"),
        ):
            with self.subTest(target=target):
                self.assertEqual(key_feedback(target).percentage_text, current)
                preset = key_feedback(target, control_type=LevelControlType.SET, set_level=0.335)
                self.assertEqual(preset.percentage_text, "33.5%")
                adjust = LevelControlType.ADJUST
                up = key_feedback(target, control_type=adjust, adjustment=0.05)
                down = key_feedback(target, control_type=adjust, adjustment=-0.05)
                dynamic = key_feedback(target, control_type=adjust, style=LevelControlStyle.DYNAMIC)
                self.assertEqual(up.percentage_text, step)
                self.assertEqual(down.percentage_text, "-5%")
                self.assertEqual(dynamic.percentage_text, current)

    def test_combined_style_previews_volume_only_on_the_encoder(self) -> None:
        target = mix_target(self.master)
        for style in (
            LevelControlStyle.STATIC,
            LevelControlStyle.DYNAMIC,
            LevelControlStyle.LEVEL_METER_AND_VOLUME_SLIDER,
        ):
            with self.subTest(style=style):
                normal = display_feedback(target, style=style, level_meter=0.4)
                preview = display_feedback(
                    target, style=style, level_meter=0.4, volume_preview=True
                )
                touch = display_feedback(
                    target, style=style, level_meter=0.4, touchbar=True, volume_preview=True
                )
                self.assertEqual((normal.scale_kind, normal.scale_value), ("meter", 0.4))
                self.assertIsNone(normal.touchbar_mode)
                self.assertEqual((preview.scale_kind, preview.scale_value), ("volume", 0.625))
                self.assertEqual((touch.scale_kind, touch.scale_value), ("meter", 0.4))
                self.assertEqual(touch.touchbar_mode, "combined")
                self.assertNotEqual(normal.cache_key, preview.cache_key)
                self.assertNotEqual(normal.cache_key, touch.cache_key)

    def test_fixed_scales_ignore_preview_and_clamp_meter_samples(self) -> None:
        target = output_target(self.phones)
        for meter, value in ((-1.0, 0.0), (1.2, 1.0), (float("nan"), 0.0)):
            with self.subTest(meter=meter):
                signal = display_feedback(
                    target,
                    style=LevelControlStyle.LEVEL_METER,
                    level_meter=meter,
                    volume_preview=True,
                    touchbar=True,
                )
                self.assertEqual((signal.touchbar_mode, signal.scale_value), ("meter", value))
                volume = display_feedback(
                    target,
                    style=LevelControlStyle.VOLUME_SLIDER,
                    level_meter=meter,
                    volume_preview=True,
                    touchbar=True,
                )
                self.assertEqual((volume.touchbar_mode, volume.scale_value), ("volume", 0.425))

    def test_cache_keys_ignore_invisible_updates_and_track_visible_changes(self) -> None:
        target = mix_target(self.master)
        louder = mix_target(replace(self.master, level=0.7))
        muted = mix_target(replace(self.master, is_muted=True))
        preset = key_feedback(target, control_type=LevelControlType.SET).cache_key
        self.assertEqual(preset, key_feedback(louder, control_type=LevelControlType.SET).cache_key)
        self.assertNotEqual(
            preset, key_feedback(muted, control_type=LevelControlType.SET).cache_key
        )
        self.assertNotEqual(key_feedback(target).cache_key, key_feedback(louder).cache_key)
        self.assertEqual(
            display_feedback(target, level_meter=0.401).cache_key,
            display_feedback(target, level_meter=0.402).cache_key,
        )
        self.assertNotEqual(
            display_feedback(target, level_meter=0.4).cache_key,
            display_feedback(target, level_meter=0.5).cache_key,
        )
        style = LevelControlStyle.VOLUME_SLIDER
        self.assertEqual(
            display_feedback(target, style=style, touchbar=True, level_meter=0.1).cache_key,
            display_feedback(target, style=style, touchbar=True, level_meter=0.8).cache_key,
        )
