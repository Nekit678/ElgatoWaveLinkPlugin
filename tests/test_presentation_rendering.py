from __future__ import annotations

import base64
import unittest
from dataclasses import replace
from xml.etree import ElementTree

from wave_link_plugin.domain.models import (
    ChannelMixState,
    ChannelState,
    LevelControlType,
    MixState,
    OutputState,
)
from wave_link_plugin.presentation.feedback import (
    LevelControlStyle,
    channel_target,
    display_feedback,
    key_feedback,
    mix_target,
    output_target,
)
from wave_link_plugin.presentation.rendering import render_display_image, render_key_image

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


def svg(uri: str) -> ElementTree.Element:
    prefix = "data:image/svg+xml;base64,"
    if not uri.startswith(prefix):
        raise AssertionError("Expected an SVG data URI")
    return ElementTree.fromstring(base64.b64decode(uri.removeprefix(prefix), validate=True))


class RenderingTests(unittest.TestCase):
    stream = ChannelMixState("stream", "Stream", 0.75, True, image=PNG)
    music = ChannelState("music", "Music", False, image=PNG, mixes=(stream,), level=0.5)
    output = OutputState("dock", "phones", "Headphones", 0.42, False)

    def test_channel_key_uses_bundled_mix_icon_and_changes_on_global_selection(self) -> None:
        pair = channel_target(self.music, self.stream)
        key = svg(render_key_image(key_feedback(pair)))
        self.assertEqual(key.get("viewBox"), "0 0 128 128")
        self.assertEqual(key.findtext("{*}text"), "75%")
        self.assertEqual(key.findtext("{*}g[@data-control-type='mute']/{*}text"), "MUTE")
        self.assertIsNotNone(key.find("{*}rect[@stroke='#FF3C4E']"))
        self.assertEqual(len(key.findall("{*}image")), 1)
        self.assertIsNotNone(key.find("{*}g/{*}path[@fill='#FF3C4E']"))

        channel = channel_target(self.music, None, all_mixes=True)
        whole = svg(render_key_image(key_feedback(channel)))
        self.assertEqual(whole.findtext("{*}text"), "50%")
        self.assertIsNotNone(whole.find("{*}rect[@stroke='#7A7D82']"))
        self.assertIsNotNone(whole.find("{*}g/{*}path[@fill='#C7C9CC']"))
        self.assertNotIn("data-mix-unavailable", whole.attrib)

    def test_custom_mix_key_and_output_key_show_their_own_icons_and_badges(self) -> None:
        mix = mix_target(MixState("custom", "Custom", 0.7, False, image=PNG))
        preset = key_feedback(mix, control_type=LevelControlType.SET, set_level=0.35)
        key = svg(render_key_image(preset))
        self.assertEqual(key.findtext("{*}text"), "35%")
        self.assertEqual(key.findtext("{*}g[@data-control-type='set']/{*}text"), "SET")
        image = key.find("{*}image")
        assert image is not None
        self.assertEqual(
            image.get("{http://www.w3.org/1999/xlink}href"), f"data:image/png;base64,{PNG}"
        )

        step = key_feedback(output_target(self.output), control_type=LevelControlType.ADJUST)
        speaker = svg(render_key_image(step))
        self.assertIsNotNone(speaker.find("{*}g[@data-output-icon='speaker']"))
        self.assertEqual(speaker.findtext("{*}g[@data-control-type='adjust']/{*}text"), "ADJ")
        self.assertEqual(speaker.findtext("{*}text"), "+1%")

    def test_touchbar_keeps_volume_marker_and_meter_separate(self) -> None:
        target = channel_target(self.music, self.stream)
        touch = svg(render_display_image(display_feedback(target, level_meter=0.64, touchbar=True)))
        self.assertEqual(touch.get("viewBox"), "0 0 200 100")
        self.assertEqual(touch.get("data-touchbar"), "true")
        self.assertEqual(touch.get("data-scale-mode"), "combined")
        self.assertIsNotNone(
            touch.find("{*}path[@data-level-meter='true'][@data-scale-value='64']")
        )
        self.assertIsNotNone(
            touch.find("{*}path[@data-volume-marker='true'][@data-volume-value='75']")
        )
        self.assertIsNotNone(touch.find("{*}path[@opacity='0.38']"))

        volume = display_feedback(target, style=LevelControlStyle.VOLUME_SLIDER, touchbar=True)
        screen = svg(render_display_image(volume))
        self.assertEqual(screen.get("data-scale-mode"), "volume")
        self.assertIsNone(screen.find("{*}path[@data-volume-marker]"))
        self.assertIsNotNone(
            screen.find("{*}path[@data-volume-slider='true'][@data-scale-value='75']")
        )

    def test_encoder_keeps_text_safe_and_truncates_long_titles(self) -> None:
        for target, title in (
            (output_target(replace(self.output, name='Mic & <g/> "Я"')), 'Mic & <g/> "Я"'),
            (mix_target(MixState("aux", "1234567890123456789", 0.43, False)), "12345678901234567…"),
            (
                channel_target(replace(self.music, name="12345678901234567"), self.stream),
                "123456789012345…",
            ),
        ):
            with self.subTest(target=target):
                screen = svg(render_display_image(display_feedback(target, volume_preview=True)))
                self.assertEqual(screen.findtext("{*}text"), title)
                self.assertNotIn("data-touchbar", screen.attrib)
                self.assertIsNotNone(screen.find("{*}path[@data-volume-slider='true']"))

    def test_unavailable_marker_is_present_on_keys_and_displays(self) -> None:
        for target, marker in (
            (channel_target(None, None), "data-channel-unavailable"),
            (channel_target(self.music, None), "data-mix-unavailable"),
            (mix_target(None), "data-mix-unavailable"),
            (output_target(None), "data-output-unavailable"),
        ):
            with self.subTest(target=target):
                key = svg(render_key_image(key_feedback(target)))
                screen = svg(render_display_image(display_feedback(target, touchbar=True)))
                self.assertEqual(key.get(marker), "true")
                self.assertIn("Unavailable", [text.text for text in key.iterfind(".//{*}text")])
                self.assertEqual(screen.get(marker), "true")
                self.assertEqual(key.findtext("{*}text"), "0%")
                self.assertEqual(screen.get("data-touchbar"), "true")

    def test_muted_silent_output_is_not_labelled_unavailable(self) -> None:
        target = output_target(replace(self.output, is_muted=True, level=0.0))
        key = svg(render_key_image(key_feedback(target)))
        self.assertNotIn("Unavailable", [text.text for text in key.iterfind(".//{*}text")])
        self.assertEqual(key.findtext("{*}text"), "0%")

    def test_invalid_xml_characters_in_device_names_cannot_break_the_display(self) -> None:
        target = output_target(replace(self.output, name="A\x00B\ud800C\uffffD"))
        screen = svg(render_display_image(display_feedback(target)))
        self.assertEqual(screen.findtext("{*}text"), "A�B�C�D")
