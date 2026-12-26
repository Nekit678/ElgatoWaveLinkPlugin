from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSPECTORS = ROOT / "com.nekit678.wave-link.sdPlugin" / "property-inspector"


class PropertyInspectorTests(unittest.TestCase):
    def test_unavailable_selections(self) -> None:
        chrome = shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chrome")
        if not chrome and os.name == "nt":
            chrome = shutil.which(
                Path(os.environ["ProgramFiles"]) / "Google/Chrome/Application/chrome.exe"
            )
        if not chrome:
            self.skipTest("Chrome or Chromium is required to exercise the Property Inspector")

        script = Path(__file__).with_name("property_inspector.js").read_text(encoding="utf-8")
        for action in ("channel-control", "mix-level", "output-level", "soundboard"):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                page = root / f"{action}.html"
                html = (INSPECTORS / page.name).read_text(encoding="utf-8")
                for source in INSPECTORS.glob("*.js"):
                    shutil.copy(source, root)
                page.write_text(
                    html.replace("</body>", f"<script>{script}</script></body>"), encoding="utf-8"
                )
                result = subprocess.run(
                    [
                        chrome,
                        "--headless",
                        "--dump-dom",
                        f"--user-data-dir={root / 'profile'}",
                        page.as_uri(),
                    ],
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                body = result.stdout.partition("<body>")[2].partition("</body>")[0]
                self.assertEqual(body.strip(), "Passed", result.stderr)
