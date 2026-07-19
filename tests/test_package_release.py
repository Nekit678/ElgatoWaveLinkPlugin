from __future__ import annotations

import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts.package_release import (
    BUNDLE_NAME,
    PROPERTY_INSPECTOR_CLIENT_PATH,
    create_release_package,
)

ROOT = Path(__file__).resolve().parents[1]


def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        return tomllib.load(stream)["project"]["version"]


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
            self.assertIn(archive_path.name, checksum_path.read_text(encoding="utf-8"))

            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
                self.assertIn(f"{BUNDLE_NAME}/manifest.json", names)
                self.assertIn(f"{BUNDLE_NAME}/assets/icon.svg", names)
                self.assertIn(
                    f"{BUNDLE_NAME}/assets/mix-icons/headphones.svg",
                    names,
                )
                self.assertIn(f"{BUNDLE_NAME}/WaveLinkPlugin.exe", names)
                self.assertEqual(
                    archive.read(f"{BUNDLE_NAME}/WaveLinkPlugin.exe"),
                    b"test executable",
                )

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
