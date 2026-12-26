from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import tomllib
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from scripts.package_release import (
    BUNDLE_NAME,
    PROPERTY_INSPECTOR_CLIENT_PATH,
    create_release_package,
    main,
)

ROOT = Path(__file__).resolve().parents[1]


def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        return tomllib.load(stream)["project"]["version"]


class ReleaseCliTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.executable = root / "WaveLinkPlugin.exe"
        self.executable.write_bytes(b"test executable")
        self.output = root / "release"
        args = ["package_release", "--executable", str(self.executable)]
        self.enterContext(patch("sys.argv", [*args, "--output-directory", str(self.output)]))
        self.viewer = self.enterContext(patch("subprocess.run"))
        self.errors = self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(redirect_stdout(StringIO()))

    def test_packages_the_inspected_executable_with_all_plugin_layers(self) -> None:
        listing = """Contents of 'PYZ.pyz' (PYZ):
 wave_link_plugin.actions.level_control
 wave_link_plugin.actions.soundboard
 wave_link_plugin.application.controls
 wave_link_plugin.domain.levels
 wave_link_plugin.infrastructure.wave_link.service
 wave_link_plugin.presentation.rendering
"""
        self.viewer.return_value = subprocess.CompletedProcess([], 0, stdout=listing)
        self.assertEqual(main(), 0, self.errors.getvalue())
        self.viewer.assert_called_once()
        self.assertEqual(Path(self.viewer.call_args.args[0][-1]), self.executable.resolve())
        self.assertTrue(list(self.output.glob("*.zip")))

    def test_rejects_the_legacy_service_before_writing_a_zip(self) -> None:
        listing = " wave_link_plugin.wave_link\n wave_link_plugin.actions.level_control_rendering\n"
        self.viewer.return_value = subprocess.CompletedProcess([], 0, stdout=listing)
        self.assertEqual(main(), 1)
        self.assertIn("wave_link_plugin.infrastructure.wave_link.service", self.errors.getvalue())
        self.assertFalse(self.output.exists())

    def test_reports_archive_inspection_failure(self) -> None:
        self.viewer.return_value = subprocess.CompletedProcess([], 1, stderr="Invalid archive")
        self.assertEqual(main(), 1)
        self.assertIn("Invalid archive", self.errors.getvalue())
        self.assertFalse(self.output.exists())


class ReleasePackageTests(unittest.TestCase):
    def test_package_contains_bundle_and_executable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            executable = temporary_path / "WaveLinkPlugin.exe"
            executable.write_bytes(b"test executable")
            version = project_version()

            archive_path, checksum_path = create_release_package(
                ROOT,
                executable,
                temporary_path / "release",
                tag=f"v{version}",
            )

            self.assertEqual(archive_path.name, f"WaveLink-{version}-windows-x64.zip")
            self.assertTrue(checksum_path.is_file())
            digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
            self.assertEqual(
                checksum_path.read_text(encoding="utf-8"), f"{digest}  {archive_path.name}\n"
            )

            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
                self.assertIn(f"{BUNDLE_NAME}/manifest.json", names)
                self.assertIn(f"{BUNDLE_NAME}/assets/icon.svg", names)
                self.assertIn(f"{BUNDLE_NAME}/assets/soundboard.svg", names)
                self.assertIn(f"{BUNDLE_NAME}/assets/soundboard-playing.svg", names)
                self.assertIn(f"{BUNDLE_NAME}/property-inspector/soundboard.html", names)
                self.assertIn(f"{BUNDLE_NAME}/property-inspector/soundboard.js", names)
                self.assertIn(
                    f"{BUNDLE_NAME}/assets/mix-icons/headphones.svg",
                    names,
                )
                self.assertIn(f"{BUNDLE_NAME}/WaveLinkPlugin.exe", names)
                self.assertEqual(
                    archive.read(f"{BUNDLE_NAME}/LICENSE"), (ROOT / "LICENSE").read_bytes()
                )
                self.assertIn(f"{BUNDLE_NAME}/THIRD-PARTY-NOTICES.md", names)
                for component in (
                    "Python",
                    "mirabox-stream-dock-sdk",
                    "wavelink-adapter",
                    "websocket-client",
                    "websockets",
                ):
                    with self.subTest(component=component):
                        self.assertTrue(archive.read(f"{BUNDLE_NAME}/licenses/{component}.txt"))
                self.assertEqual(
                    archive.read(f"{BUNDLE_NAME}/WaveLinkPlugin.exe"),
                    b"test executable",
                )

    def test_package_excludes_local_files_and_uses_the_supplied_build(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / BUNDLE_NAME
            shutil.copytree(ROOT / BUNDLE_NAME, bundle, ignore=shutil.ignore_patterns("*.exe"))
            for name in ("pyproject.toml", "THIRD-PARTY-NOTICES.md", "LICENSE"):
                shutil.copy(ROOT / name, root)
            package = Path("src/wave_link_plugin/__init__.py")
            (root / package).parent.mkdir(parents=True)
            shutil.copy(ROOT / package, root / package)
            (bundle / "logs").mkdir(exist_ok=True)
            local_files = ("logs/plugin.log", "debug.exe", ".env", "assets/notes.txt")
            for name in local_files:
                (bundle / name).write_bytes(b"local only")
            (bundle / "WaveLinkPlugin.exe").write_bytes(b"old build")
            executable = root / "WaveLinkPlugin.exe"
            executable.write_bytes(b"new build")

            path, _ = create_release_package(root, executable, root / "release")

            with zipfile.ZipFile(path) as archive:
                for name in local_files:
                    self.assertNotIn(f"{BUNDLE_NAME}/{name}", archive.namelist())
                self.assertEqual(archive.read(f"{BUNDLE_NAME}/WaveLinkPlugin.exe"), b"new build")

    def test_tag_must_match_project_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            executable = temporary_path / "WaveLinkPlugin.exe"
            executable.write_bytes(b"test executable")

            with self.assertRaisesRegex(ValueError, "must match project version"):
                create_release_package(
                    ROOT,
                    executable,
                    temporary_path / "release",
                    tag="v9.9.9",
                )

    def test_rejects_outdated_property_inspector_sdk_client(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            executable = temporary_path / "WaveLinkPlugin.exe"
            executable.write_bytes(b"test executable")
            client = ROOT / BUNDLE_NAME / PROPERTY_INSPECTOR_CLIENT_PATH
            original_read_bytes = Path.read_bytes

            def read_with_stale_client(path: Path) -> bytes:
                if path == client:
                    return b"stale client"
                return original_read_bytes(path)

            with (
                patch.object(
                    Path,
                    "read_bytes",
                    autospec=True,
                    side_effect=read_with_stale_client,
                ),
                self.assertRaisesRegex(ValueError, "out of date"),
            ):
                create_release_package(
                    ROOT,
                    executable,
                    temporary_path / "release",
                )


if __name__ == "__main__":
    unittest.main()
