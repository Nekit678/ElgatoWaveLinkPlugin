from __future__ import annotations

import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wave_link_plugin_next.presentation.rendering import (
    image_data_uri,
    mix_icon_svg_at,
    resolved_mix_icon_name,
)


class ImageDataTests(unittest.TestCase):
    def test_raster_type_is_determined_by_the_image_signature(self) -> None:
        signatures = {
            "png": b"\x89PNG\r\n\x1a\n",
            "jpeg": b"\xff\xd8\xff",
            "gif": b"GIF89a",
            "webp": b"RIFF\x04\x00\x00\x00WEBP",
            "bmp": b"BM",
            "x-icon": b"\x00\x00\x01\x00",
        }
        for kind, signature in signatures.items():
            with self.subTest(kind=kind):
                encoded = base64.b64encode(signature).decode("ascii")
                expected = f"data:image/{kind};base64,{encoded}"
                self.assertEqual(image_data_uri(encoded), expected)
                self.assertEqual(image_data_uri(f"data:image/png;base64,\n{encoded} "), expected)

    def test_invalid_images_and_svg_disguised_as_png_are_rejected(self) -> None:
        svg = base64.b64encode(b'<svg onload="alert(1)"/>').decode("ascii")
        for image in (None, " ", "%%%", "data:image/png,AAAA", svg, f"data:image/png;base64,{svg}"):
            with self.subTest(image=image):
                self.assertIsNone(image_data_uri(image))

    def test_decoded_image_size_is_limited_to_512_kib(self) -> None:
        image = b"GIF89a".ljust(512 * 1024, b"\0")
        self.assertIsNotNone(image_data_uri(base64.b64encode(image).decode("ascii")))
        self.assertIsNone(image_data_uri(base64.b64encode(image + b"x").decode("ascii")))


class MixIconTests(unittest.TestCase):
    def setUp(self) -> None:
        mix_icon_svg_at.cache_clear()
        self.addCleanup(mix_icon_svg_at.cache_clear)

    def test_explicit_icon_takes_priority_over_mix_identity(self) -> None:
        self.assertEqual(resolved_mix_icon_name("game", "stream", "Music"), "game")
        self.assertEqual(resolved_mix_icon_name("unknown", "STREAM", None), "stream")
        self.assertEqual(resolved_mix_icon_name(None, None, "Local Mix"), "headphones")

    def test_icon_name_cannot_select_a_file_by_path(self) -> None:
        for name in ("headphones.svg", "../mix-icons/headphones", "../mix-icons/headphones.svg"):
            with self.subTest(name=name):
                self.assertIsNone(resolved_mix_icon_name(name, None, None))
                self.assertIsNone(mix_icon_svg_at(name, "#ABCDEF", 0, 0, 32))

    def test_bundled_icon_is_colored_and_scaled_from_source(self) -> None:
        svg = mix_icon_svg_at("headphones", "#ABCDEF", 21, 85, 28)
        self.assertIn('transform="translate(21 85) scale(0.875)"', svg or "")
        self.assertIn('fill="#ABCDEF"', svg or "")

    def test_frozen_plugin_looks_for_icons_next_to_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            bundle = Path(directory)
            icons = bundle / "assets" / "mix-icons"
            icons.mkdir(parents=True)
            (icons / "square1.svg").write_text(
                '<svg viewBox="0 0 16 8"><path id="test-icon" fill="white"/></svg>',
                encoding="utf-8",
            )
            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "executable", str(bundle / "WaveLinkPlugin.exe")),
            ):
                svg = mix_icon_svg_at("number1", "#ABCDEF", 0, 0, 32)
                self.assertIn('id="test-icon"', svg or "")
                self.assertIn('transform="translate(0 8) scale(2)"', svg or "")
                with self.assertLogs("wave_link_plugin_next.presentation", level="WARNING"):
                    self.assertIsNone(mix_icon_svg_at("headphones", "#ABCDEF", 21, 85, 28))
