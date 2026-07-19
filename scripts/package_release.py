from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

from mirabox_sdk import property_inspector_client_bytes

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUNDLE_NAME = "com.nekit678.wave-link.sdPlugin"
PROPERTY_INSPECTOR_CLIENT_PATH = PurePosixPath("property-inspector/mirabox-sdk.js")


def _read_versions(project_root: Path) -> tuple[str, str, str]:
    with (project_root / "pyproject.toml").open("rb") as stream:
        project_version = tomllib.load(stream)["project"]["version"]

    manifest = json.loads(
        (project_root / BUNDLE_NAME / "manifest.json").read_text(encoding="utf-8")
    )
    manifest_version = manifest["Version"]

    package_file = project_root / "src" / "wave_link_plugin" / "__init__.py"
    package_tree = ast.parse(package_file.read_text(encoding="utf-8"), filename=str(package_file))
    package_version: str | None = None
    for node in package_tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == "__version__"
                for target in node.targets
            )
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            package_version = node.value.value
            break

    if package_version is None:
        raise ValueError(f"__version__ is missing from {package_file}")
    return project_version, manifest_version, package_version


def _validated_version(project_root: Path, tag: str | None) -> str:
    versions = _read_versions(project_root)
    if len(set(versions)) != 1:
        raise ValueError(
            "Version mismatch: "
            f"pyproject.toml={versions[0]}, manifest.json={versions[1]}, package={versions[2]}"
        )

    version = versions[0]
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Release tag {tag!r} must match project version v{version}")
    return version


def _validated_code_path(manifest: dict[str, object]) -> PurePosixPath:
    raw_code_path = manifest.get("CodePath")
    if not isinstance(raw_code_path, str) or not raw_code_path:
        raise ValueError("Manifest CodePath must be a non-empty string")

    code_path = PurePosixPath(raw_code_path)
    if code_path.is_absolute() or ".." in code_path.parts:
        raise ValueError(f"Manifest CodePath is unsafe: {raw_code_path!r}")
    return code_path


def _write_file(archive: zipfile.ZipFile, source: Path, archive_name: str) -> None:
    info = zipfile.ZipInfo(archive_name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, source.read_bytes())


def _validate_property_inspector_client(bundle_directory: Path) -> None:
    client = bundle_directory / PROPERTY_INSPECTOR_CLIENT_PATH
    if not client.is_file():
        raise FileNotFoundError(f"Property Inspector SDK client does not exist: {client}")
    if client.read_bytes() != property_inspector_client_bytes():
        raise ValueError(
            "Property Inspector SDK client is out of date; run "
            f"'mirabox-sdk copy-property-inspector --force {client.parent}'"
        )


def create_release_package(
    project_root: Path,
    executable: Path,
    output_directory: Path,
    *,
    tag: str | None = None,
) -> tuple[Path, Path]:
    """Create a versioned plugin ZIP and its SHA-256 checksum file."""

    project_root = project_root.resolve()
    executable = executable.resolve()
    output_directory = output_directory.resolve()
    bundle_directory = project_root / BUNDLE_NAME

    if not executable.is_file():
        raise FileNotFoundError(f"Plugin executable does not exist: {executable}")
    if not bundle_directory.is_dir():
        raise FileNotFoundError(f"Plugin bundle does not exist: {bundle_directory}")

    version = _validated_version(project_root, tag)
    _validate_property_inspector_client(bundle_directory)
    manifest = json.loads((bundle_directory / "manifest.json").read_text(encoding="utf-8"))
    code_path = _validated_code_path(manifest)

    output_directory.mkdir(parents=True, exist_ok=True)
    archive_path = output_directory / f"WaveLink-{version}-windows-x64.zip"
    checksum_path = archive_path.with_suffix(f"{archive_path.suffix}.sha256")

    with zipfile.ZipFile(
        archive_path,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for source in sorted(path for path in bundle_directory.rglob("*") if path.is_file()):
            relative_path = source.relative_to(bundle_directory)
            if PurePosixPath(relative_path.as_posix()) == code_path:
                continue
            archive_name = (PurePosixPath(BUNDLE_NAME) / relative_path.as_posix()).as_posix()
            _write_file(archive, source, archive_name)

        executable_name = (PurePosixPath(BUNDLE_NAME) / code_path).as_posix()
        _write_file(archive, executable, executable_name)

    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    checksum_path.write_text(f"{digest}  {archive_path.name}\n", encoding="utf-8")
    return archive_path, checksum_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Package the Windows Stream Dock plugin")
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, default=PROJECT_ROOT / "release")
    parser.add_argument("--tag", help="Release tag; must equal v<project-version>")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        archive_path, checksum_path = create_release_package(
            PROJECT_ROOT,
            args.executable,
            args.output_directory,
            tag=args.tag,
        )
    except (FileNotFoundError, KeyError, TypeError, ValueError) as exc:
        print(f"Packaging failed: {exc}", file=sys.stderr)
        return 1

    print(archive_path)
    print(checksum_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
