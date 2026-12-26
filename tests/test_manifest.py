from __future__ import annotations

import json
import re
import tomllib
import unittest
from pathlib import Path
from typing import Any, ClassVar

from mirabox_sdk import property_inspector_client_bytes

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "com.nekit678.wave-link"
PLUGIN_DIRECTORY = ROOT / f"{PLUGIN_ID}.sdPlugin"
MANIFEST_PATH = PLUGIN_DIRECTORY / "manifest.json"
UUID_PATTERN = re.compile(r"^[a-z0-9.-]+$")


class ManifestTests(unittest.TestCase):
    manifest: ClassVar[dict[str, Any]]
    pyproject: ClassVar[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        with (ROOT / "pyproject.toml").open("rb") as pyproject_file:
            cls.pyproject = tomllib.load(pyproject_file)

    def test_project_metadata_is_consistent(self) -> None:
        self.assertEqual(self.manifest["Version"], self.pyproject["project"]["version"])
        self.assertEqual(self.manifest["Name"], "Wave Link")
        self.assertEqual(self.manifest["SDKVersion"], 1)
        self.assertEqual(self.manifest["CodePath"], "WaveLinkPlugin.exe")

    def test_manifest_assets_exist(self) -> None:
        asset_paths = [self.manifest["Icon"], self.manifest["CategoryIcon"]]
        for action in self.manifest["Actions"]:
            asset_paths.append(action["Icon"])
            asset_paths.extend(state["Image"] for state in action["States"])

        for relative_path in asset_paths:
            with self.subTest(path=relative_path):
                self.assertTrue((PLUGIN_DIRECTORY / relative_path).is_file())

    def test_action_property_inspectors_exist(self) -> None:
        for action in self.manifest["Actions"]:
            relative_path = action.get("PropertyInspectorPath")
            with self.subTest(action=action["UUID"]):
                self.assertIsInstance(relative_path, str)
                self.assertTrue((PLUGIN_DIRECTORY / relative_path).is_file())

    def test_all_inspectors_load_connection_handlers_before_action_scripts(self) -> None:
        for action in self.manifest["Actions"]:
            with self.subTest(action=action["UUID"]):
                page = PLUGIN_DIRECTORY / action["PropertyInspectorPath"]
                html = page.read_text(encoding="utf-8")
                self.assertTrue((page.parent / "connection.js").is_file())
                handlers = html.index('src="connection.js"')
                self.assertLess(html.index('src="mirabox-sdk.js"'), handlers)
                self.assertLess(handlers, html.index(f'src="{page.stem}.js"'))

    def test_channel_control_property_inspector_supports_mute_set_and_adjust(self) -> None:
        inspector_directory = PLUGIN_DIRECTORY / "property-inspector"
        html = (inspector_directory / "channel-control.html").read_text(encoding="utf-8")
        javascript = (inspector_directory / "channel-control.js").read_text(encoding="utf-8")

        self.assertIn('id="channel"', html)
        self.assertIn('id="mix"', html)
        self.assertIn('value="mute"', html)
        self.assertIn('value="set"', html)
        self.assertIn('value="adjust"', html)
        self.assertIn('id="set-level"', html)
        self.assertIn('id="fading"', html)
        self.assertIn('id="style"', html)
        self.assertIn('id="type-field"', html)
        self.assertIn('mixSelect.addEventListener("change"', javascript)
        self.assertIn("settings.mixId", javascript)
        self.assertIn("settings.type", javascript)
        self.assertIn("settings.set", javascript)
        self.assertIn("settings.adjust", javascript)
        self.assertIn('controller === "Knob"', javascript)
        self.assertIn('controller === "SecondaryScreen"', javascript)
        self.assertIn("coordinates?.column === -1", javascript)
        self.assertIn("coordinates?.row === -1", javascript)
        self.assertIn('isTouchBar ? "SecondaryScreen" : controller', javascript)
        self.assertIn('"level-meter-and-volume-slider"', javascript)
        self.assertIn('"level-meter"', javascript)
        self.assertIn('"volume-slider"', javascript)

    def test_mix_level_property_inspector_supports_all_controls(self) -> None:
        inspector_directory = PLUGIN_DIRECTORY / "property-inspector"
        html = (inspector_directory / "mix-level.html").read_text(encoding="utf-8")
        javascript = (inspector_directory / "mix-level.js").read_text(encoding="utf-8")

        self.assertNotIn('id="channel"', html)
        self.assertIn('id="mix"', html)
        self.assertIn('value="mute"', html)
        self.assertIn('value="set"', html)
        self.assertIn('value="adjust"', html)
        self.assertIn('id="set-level"', html)
        self.assertIn('id="fading"', html)
        self.assertIn('id="style"', html)
        self.assertIn('mixSelect.addEventListener("change"', javascript)
        self.assertIn("settings.mixId", javascript)
        self.assertIn('controller === "Knob"', javascript)
        self.assertIn('controller === "SecondaryScreen"', javascript)
        self.assertIn('isTouchBar ? "SecondaryScreen" : controller', javascript)
        self.assertIn('event: "getMixes"', javascript)
        self.assertIn('"level-meter-and-volume-slider"', javascript)
        self.assertIn('"level-meter"', javascript)
        self.assertIn('"volume-slider"', javascript)

    def test_output_level_property_inspector_supports_all_controls(self) -> None:
        inspector_directory = PLUGIN_DIRECTORY / "property-inspector"
        html = (inspector_directory / "output-level.html").read_text(encoding="utf-8")
        javascript = (inspector_directory / "output-level.js").read_text(encoding="utf-8")

        self.assertIn('id="device"', html)
        self.assertIn('value="mute"', html)
        self.assertIn('value="set"', html)
        self.assertIn('value="adjust"', html)
        self.assertIn('id="set-level"', html)
        self.assertIn('id="fading"', html)
        self.assertIn('id="style"', html)
        self.assertIn('deviceSelect.addEventListener("change"', javascript)
        self.assertIn("settings.outputDeviceId", javascript)
        self.assertIn("settings.outputId", javascript)
        self.assertIn('controller === "Knob"', javascript)
        self.assertIn('controller === "SecondaryScreen"', javascript)
        self.assertIn('event: "getOutputs"', javascript)
        self.assertIn('"level-meter-and-volume-slider"', javascript)
        self.assertIn('"level-meter"', javascript)
        self.assertIn('"volume-slider"', javascript)

    def test_property_inspectors_persist_controller_style_fallbacks(self) -> None:
        inspector_directory = PLUGIN_DIRECTORY / "property-inspector"

        for filename in ("channel-control.js", "mix-level.js", "output-level.js"):
            with self.subTest(filename=filename):
                javascript = (inspector_directory / filename).read_text(encoding="utf-8")
                self.assertIn("const resolvedStyle =", javascript)
                self.assertIn("if (resolvedStyle !== selectedStyle)", javascript)
                self.assertIn("settings = { ...settings, style: resolvedStyle };", javascript)
                self.assertIn("client.setSettings(settings);", javascript)

    def test_property_inspector_uses_shared_mirabox_client(self) -> None:
        inspector_directory = PLUGIN_DIRECTORY / "property-inspector"
        html = (inspector_directory / "channel-control.html").read_text(encoding="utf-8")
        client = (inspector_directory / "mirabox-sdk.js").read_text(encoding="utf-8")
        action = (inspector_directory / "channel-control.js").read_text(encoding="utf-8")

        self.assertLess(html.index('src="mirabox-sdk.js"'), html.index('src="channel-control.js"'))
        self.assertIn("window.connectElgatoStreamDeckSocket", client)
        self.assertIn("window.MiraBoxPropertyInspector", client)
        self.assertIn("sendToPlugin(payload)", client)
        self.assertIn("setSettings(settings)", client)
        self.assertIn('client.on("connected"', action)
        self.assertIn("client.sendToPlugin", action)
        self.assertIn("client.setSettings", action)
        self.assertNotIn("new WebSocket", action)
        self.assertNotIn("connectElgatoStreamDeckSocket", action)
        self.assertEqual(client.encode("utf-8"), property_inspector_client_bytes())

    def test_channel_control_has_unmuted_and_muted_states(self) -> None:
        action = next(
            action
            for action in self.manifest["Actions"]
            if action["UUID"] == f"{PLUGIN_ID}.channel-control"
        )

        self.assertEqual(action["Name"], "Channel Level")
        self.assertEqual(action["Icon"], "assets/channel-level.svg")
        self.assertEqual(len(action["States"]), 2)
        self.assertEqual(action["Controllers"], ["Keypad", "Knob", "SecondaryScreen"])

    def test_mix_level_has_unmuted_and_muted_states(self) -> None:
        action = next(
            action
            for action in self.manifest["Actions"]
            if action["UUID"] == f"{PLUGIN_ID}.mix-level"
        )

        self.assertEqual(action["Name"], "Mix Level")
        self.assertEqual(action["Icon"], "assets/mix-level.svg")
        self.assertEqual(len(action["States"]), 2)
        self.assertEqual(action["Controllers"], ["Keypad", "Knob", "SecondaryScreen"])

    def test_output_level_has_unmuted_and_muted_states(self) -> None:
        action = next(
            action
            for action in self.manifest["Actions"]
            if action["UUID"] == f"{PLUGIN_ID}.output-level"
        )

        self.assertEqual(action["Name"], "Output Level")
        self.assertEqual(action["Icon"], "assets/output-level.svg")
        self.assertEqual(len(action["States"]), 2)
        self.assertEqual(action["Controllers"], ["Keypad", "Knob", "SecondaryScreen"])

    def test_soundboard_has_idle_and_playing_key_states(self) -> None:
        action = next(
            action
            for action in self.manifest["Actions"]
            if action["UUID"] == f"{PLUGIN_ID}.soundboard"
        )

        self.assertEqual(action["Name"], "Soundboard")
        self.assertEqual(action["Controllers"], ["Keypad"])
        self.assertEqual(action["PropertyInspectorPath"], "property-inspector/soundboard.html")
        self.assertEqual(
            [state["Image"] for state in action["States"]],
            ["assets/soundboard.svg", "assets/soundboard-playing.svg"],
        )

    def test_action_uuids_are_valid_and_namespaced(self) -> None:
        actions = self.manifest["Actions"]
        self.assertGreater(len(actions), 0)
        for action in actions:
            action_uuid = action["UUID"]
            with self.subTest(action_uuid=action_uuid):
                self.assertRegex(action_uuid, UUID_PATTERN)
                self.assertTrue(action_uuid.startswith(f"{PLUGIN_ID}."))

    def test_plugin_targets_windows_only(self) -> None:
        self.assertEqual(
            self.manifest["OS"],
            [{"Platform": "windows", "MinimumVersion": "11"}],
        )


if __name__ == "__main__":
    unittest.main()
