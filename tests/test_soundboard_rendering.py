from __future__ import annotations

import base64
import unittest
from dataclasses import replace

from tests.test_presentation_rendering import PNG, svg
from wave_link_plugin.domain.models import SoundboardState, SoundState
from wave_link_plugin.presentation.soundboard import (
    SoundboardFeedback,
    render_soundboard_image,
    soundboard_feedback,
)


class SoundboardRenderingTests(unittest.TestCase):
    def test_wave_link_emoji_and_custom_cover_have_different_layouts(self) -> None:
        sound = SoundState("bell", "Bell", image=PNG)
        for custom in (False, True):
            with self.subTest(custom=custom):
                item = replace(sound, is_user_image=custom)
                feedback = soundboard_feedback(
                    SoundboardState("ready", (item,)),
                    item,
                    None,
                    category_id="all",
                    shuffle=False,
                    available=True,
                )
                key = svg(render_soundboard_image(feedback))
                self.assertIsNone(key.find("{*}circle"))
                artwork = key.find("{*}image")
                assert artwork is not None
                size = int(artwork.attrib["width"])
                self.assertEqual(2 * int(artwork.attrib["x"]) + size, 128)
                self.assertEqual(artwork.attrib["height"], str(size))
                if custom:
                    self.assertGreaterEqual(size, 116)
                    self.assertEqual(artwork.get("preserveAspectRatio"), "xMidYMid slice")
                    self.assertIsNotNone(key.find("{*}path[@fill='#2C2C2C']"))
                    self.assertIsNotNone(key.find("{*}use"))
                else:
                    self.assertIsNone(key.find("{*}use"))
                    self.assertGreaterEqual(size, 58)
                    self.assertLessEqual(int(artwork.attrib["y"]) + size, 90)
                self.assertEqual(key.findtext("{*}text"), "Bell")

    def test_shuffle_has_white_arrows_and_no_idle_ring(self) -> None:
        key = svg(render_soundboard_image(SoundboardFeedback("All sounds", shuffle=True)))
        self.assertIsNone(key.find("{*}circle"))
        arrows = key.find("{*}path[@data-shuffle='true']")
        assert arrows is not None
        self.assertEqual(arrows.get("stroke"), "#FFFFFF")
        self.assertEqual(key.findtext("{*}text"), "All sounds")

    def test_artwork_and_shuffle_indicator_can_share_a_key(self) -> None:
        uri = f"data:image/png;base64,{PNG}"
        for image in (PNG, uri):
            with self.subTest(image=image):
                key = svg(
                    render_soundboard_image(SoundboardFeedback("Bell", image=image, shuffle=True))
                )
                self.assertEqual(key.get("viewBox"), "0 0 128 128")
                self.assertEqual(key.findtext("{*}text"), "Bell")
                artwork = key.find("{*}image")
                self.assertIsNotNone(artwork)
                assert artwork is not None
                self.assertEqual(artwork.get("{http://www.w3.org/1999/xlink}href"), uri)
                self.assertIsNotNone(key.find(".//{*}path[@data-shuffle='true']"))

    def test_unsafe_artwork_falls_back_to_the_mode_icon(self) -> None:
        script = base64.b64encode(b'<svg onload="alert(1)"/>').decode()
        oversized = base64.b64encode(b"GIF89a".ljust(512 * 1024 + 1, b"x")).decode()
        for image in ("https://example.com/a.png", f"data:image/png;base64,{script}", oversized):
            for shuffle in (True, False):
                with self.subTest(size=len(image), shuffle=shuffle):
                    key = svg(
                        render_soundboard_image(
                            SoundboardFeedback(
                                "Bell", image=image, shuffle=shuffle, is_user_image=True
                            )
                        )
                    )
                    self.assertIsNone(key.find("{*}image"))
                    self.assertIsNone(key.find("{*}use"))
                    self.assertIsNotNone(key.find("{*}path"))
                    self.assertEqual(key.find("{*}path[@data-shuffle='true']") is not None, shuffle)

    def test_playback_progress_uses_a_bounded_fraction_of_the_ring(self) -> None:
        for value, expected in ((-0.2, 0.0), (0.25, 0.25), (1.5, 1.0)):
            with self.subTest(progress=value):
                key = svg(
                    render_soundboard_image(
                        SoundboardFeedback("Bell", playing=True, progress=value)
                    )
                )
                ring = key.find("{*}circle[@stroke-dasharray]")
                assert ring is not None
                played, length = map(float, ring.attrib["stroke-dasharray"].split())
                self.assertAlmostEqual(played / length, expected, places=5)

    def test_stopped_or_unavailable_keys_hide_stale_progress(self) -> None:
        idle = render_soundboard_image(SoundboardFeedback("Bell"))
        self.assertEqual(render_soundboard_image(SoundboardFeedback("Bell", progress=0.25)), idle)
        playing = render_soundboard_image(SoundboardFeedback("Bell", playing=True))
        self.assertNotEqual(playing, idle)
        self.assertEqual(
            render_soundboard_image(
                SoundboardFeedback("Bell", playing=True, progress=float("nan"))
            ),
            playing,
        )
        warning = svg(
            render_soundboard_image(
                SoundboardFeedback("Unavailable", available=False, playing=True, progress=0.25)
            )
        )
        self.assertEqual(warning.findtext("{*}text"), "Unavailable")
        self.assertIsNone(warning.find("{*}circle[@stroke-dasharray]"))
        self.assertIsNotNone(warning.find("{*}path[@stroke='#FFC24B']"))

    def test_label_text_is_safe_for_xml_and_truncated_to_fit_the_key(self) -> None:
        key = svg(render_soundboard_image(SoundboardFeedback("Я & <g/>\x00\ud800")))
        self.assertEqual(key.findtext("{*}text"), "Я & <g/>��")
        long = svg(render_soundboard_image(SoundboardFeedback("An unusually long name")))
        self.assertEqual(long.findtext("{*}text"), "An unusu…")
