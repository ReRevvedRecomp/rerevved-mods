#!/usr/bin/env python3
"""Check locks, public-file safety and formatting, then build and verify mod packages."""

import argparse
import json
import re
import stat
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

import mod_content
from build_mods import (
    CIVILIZATION_MUSIC_FILES,
    CIVILIZATIONS_DIRECTORY,
    CONTENT_ARCHIVE,
    LUA_SOURCE_LIMIT,
    _civilization_required_paths,
    _civilization_voice_paths,
    _validate_civilization_file,
    _validate_lua_relative,
    discover_civilizations,
    discover_mods,
    load_civilization_manifest,
    load_manifest,
    parse_civilization_manifest_data,
    parse_manifest_data,
    validate_civilization_definition,
    validate_civilization_tree,
    validate_lua_binary_header,
    validate_lua_source,
)
from format_lua import main as format_lua_main
from verify_asset_packs import verify_asset_packs
from verify_map_packs import verify_map_packs

TEXT_SUFFIXES = {
    ".json",
    ".lua",
    ".md",
    ".py",
    ".toml",
    ".yaml",
    ".yml",
}
FORBIDDEN_TRACKED_SUFFIXES = {
    ".bin",
    ".iso",
    ".xex",
    ".xexp",
    ".dll",
    ".dylib",
    ".exe",
    ".pdb",
    ".so",
    ".zip",
}
FORBIDDEN_TEXT = (
    "agent-" + "islands",
    "docs/ai_agents/" + "local",
    "Documents/" + "Repos",
    "Documents" + "\\Repos",
)


def run(command, cwd, capture=False):
    result = subprocess.run(
        command,
        cwd=cwd,
        check=True,
        text=True,
        capture_output=capture,
    )
    return result.stdout if capture else ""


def tracked_files(root):
    output = run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        root,
        capture=True,
    )
    return [
        root / item for item in output.split("\0") if item and (root / item).is_file()
    ]


def load_lock(path, repository):
    value = json.loads(path.read_text(encoding="ascii"))
    if value.get("repository") != repository:
        raise RuntimeError(
            f"unexpected repository in {path.name}: {value.get('repository')}"
        )
    commit = value.get("commit", "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError(f"invalid commit in {path.name}: {commit}")
    return value


def verify_locks(root):
    sdk = load_lock(
        root / "rexglue-sdk.lock.json",
        "https://github.com/ReRevvedRecomp/rerevved-sdk",
    )
    title = load_lock(
        root / "rerevved-api.lock.json", "https://github.com/ReRevvedRecomp/rerevved"
    )
    expected_suffixes = {f".g{sdk['commit'][:length]}" for length in (7, 8)}
    version = sdk.get("version", "")
    # Untagged builds carry the commit suffix; a tagged release is a plain version.
    if not (
        any(version.endswith(suffix) for suffix in expected_suffixes)
        or re.fullmatch(r"\d+\.\d+\.\d+(\.\d+)?", version)
    ):
        raise RuntimeError(
            f"SDK version does not match its commit: {sdk.get('version')}"
        )
    return sdk, title


def verify_public_tree(root, files):
    for path in files:
        relative = path.relative_to(root).as_posix()
        if path.suffix.lower() in FORBIDDEN_TRACKED_SUFFIXES:
            raise RuntimeError(f"forbidden tracked retail file: {relative}")
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="ascii")
        for marker in FORBIDDEN_TEXT:
            if marker in text:
                raise RuntimeError(f"private path marker in {relative}: {marker}")


def verify_manifests(root):
    mods = discover_mods(root / "mods")
    if not mods:
        raise RuntimeError("no mods found under mods/")
    return mods


def verify_civilization_manifests(root):
    """Validate civilization manifests and source trees."""
    return discover_civilizations(root / CIVILIZATIONS_DIRECTORY)


def verify_title_checkout(title_dir, title_lock):
    actual = run(["git", "rev-parse", "HEAD"], title_dir, capture=True).strip()
    if actual != title_lock["commit"]:
        raise RuntimeError(
            f"title checkout mismatch: expected {title_lock['commit']}, found {actual}"
        )


def verify_python(root):
    run([sys.executable, "-m", "ruff", "check", "tools", "tests"], root)
    run(
        [sys.executable, "-m", "ruff", "format", "--check", "tools", "tests"],
        root,
    )


def verify_focused_tests(root):
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "discover",
            "-s",
            "tests",
            "-p",
            "test_*.py",
        ],
        root,
    )


def _zip_entry_path(archive, name):
    if not name or name.endswith("/") or "\\" in name or "//" in name:
        raise RuntimeError(f"malformed archive entry in {archive.name}: {name}")
    if any(part in {".", ".."} for part in name.split("/")):
        raise RuntimeError(f"archive entry escapes its root in {archive.name}: {name}")
    path = PurePosixPath(name)
    if path.is_absolute():
        raise RuntimeError(f"archive entry escapes its root in {archive.name}: {name}")
    return path


def verify_package_archive(archive, package_id, source_mod, source_dir=None):
    """Check a package; source_dir is the mod source holding content/."""
    content_dir = None if source_dir is None else source_dir / "content"
    if content_dir is not None and not content_dir.is_dir():
        content_dir = None
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        seen = set()
        manifest_entry = PurePosixPath("mods") / package_id / "mod.toml"
        for info in entries:
            if info.filename in seen:
                raise RuntimeError(f"duplicate package entry: {info.filename}")
            seen.add(info.filename)
            mode = info.external_attr >> 16
            if info.is_dir() or stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise RuntimeError(f"non-regular package entry: {info.filename}")
            path = _zip_entry_path(archive, info.filename)
            if path.parts[:2] != ("mods", package_id):
                raise RuntimeError(
                    f"package entry is not rooted at mods/{package_id}/: {info.filename}"
                )
        if manifest_entry.as_posix() not in seen:
            raise RuntimeError(f"package has no manifest: {archive.name}")
        try:
            manifest = tomllib.loads(
                package.read(manifest_entry.as_posix()).decode("ascii")
            )
        except (UnicodeError, tomllib.TOMLDecodeError) as error:
            raise RuntimeError(
                f"invalid package manifest in {archive.name}: {error}"
            ) from error
        mod = parse_manifest_data(
            manifest, f"{archive.name}:{manifest_entry}", package_id
        )
        if mod != source_mod:
            raise RuntimeError(
                f"package manifest differs from source manifest: {archive.name}"
            )

        root = PurePosixPath("mods") / package_id
        for info in entries:
            path = _zip_entry_path(archive, info.filename)
            relative = PurePosixPath(*path.parts[len(root.parts) :])
            _validate_lua_relative(relative, mod["payload"]["entry"])
            with package.open(info) as runtime_file:
                validate_lua_binary_header(runtime_file.read(8), info.filename)
        entry = (root / mod["payload"]["entry"]).as_posix()
        if entry not in seen:
            raise RuntimeError(f"package has no Lua entry: {entry}")
        with package.open(entry) as script:
            script_data = script.read(LUA_SOURCE_LIMIT + 1)
        validate_lua_source(script_data, entry)
        packaged_archive = (root / CONTENT_ARCHIVE).as_posix()
        if packaged_archive in seen or content_dir is not None:
            mod_content.check_package_id(package_id)
        if packaged_archive in seen and content_dir is None:
            raise RuntimeError(
                f"{archive.name}: {packaged_archive} without content sources"
            )
        if content_dir is not None:
            if packaged_archive not in seen:
                raise RuntimeError(f"{archive.name}: missing {packaged_archive}")
            mod_content.check_archive(
                package.read(packaged_archive), content_dir, packaged_archive
            )
            mod_content.check_icon_keys(content_dir, script_data, entry)


def verify_civilization_archive(archive, package_id, source_mod, source_dir=None):
    """Check a civilization package archive and its source files."""
    source_files = None
    if source_dir is not None:
        source_files = validate_civilization_tree(source_dir, source_mod)
    with zipfile.ZipFile(archive) as package:
        entries = package.infolist()
        seen = set()
        root = PurePosixPath("mods") / package_id
        manifest_entry = root / "mod.toml"
        for info in entries:
            if info.filename in seen:
                raise RuntimeError(f"duplicate package entry: {info.filename}")
            seen.add(info.filename)
            mode = info.external_attr >> 16
            if info.is_dir() or stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise RuntimeError(f"non-regular package entry: {info.filename}")
            path = _zip_entry_path(archive, info.filename)
            if path.parts[:2] != ("mods", package_id):
                raise RuntimeError(
                    f"package entry is not rooted at mods/{package_id}/: {info.filename}"
                )
        if manifest_entry.as_posix() not in seen:
            raise RuntimeError(f"package has no manifest: {archive.name}")
        try:
            manifest = tomllib.loads(
                package.read(manifest_entry.as_posix()).decode("ascii")
            )
        except (UnicodeError, tomllib.TOMLDecodeError) as error:
            raise RuntimeError(
                f"invalid package manifest in {archive.name}: {error}"
            ) from error
        parsed = parse_civilization_manifest_data(
            manifest, f"{archive.name}:{manifest_entry}", package_id
        )
        if parsed != source_mod:
            raise RuntimeError(
                f"package manifest differs from source manifest: {archive.name}"
            )
        definition_path = PurePosixPath(parsed["content"]["definition"])
        definition_entry = (root / definition_path).as_posix()
        if definition_entry not in seen:
            raise RuntimeError(
                f"package has no civilization definition: {archive.name}"
            )
        definition = validate_civilization_definition(
            package.read(definition_entry), definition_entry
        )
        required = _civilization_required_paths(parsed, definition)
        for info in entries:
            path = _zip_entry_path(archive, info.filename)
            relative = PurePosixPath(*path.parts[len(root.parts) :])
            allowed = relative in required
            if relative.name in CIVILIZATION_MUSIC_FILES and len(relative.parts) == 1:
                allowed = True
            if relative == CONTENT_ARCHIVE:
                allowed = True
            if not allowed:
                raise RuntimeError(
                    f"unsupported civilization package entry: {relative}"
                )
            data = package.read(info)
            _validate_civilization_file(
                relative, data, parsed, definition, info.filename
            )
        missing = sorted(
            required
            - {
                PurePosixPath(
                    *_zip_entry_path(archive, info.filename).parts[len(root.parts) :]
                )
                for info in entries
            }
        )
        if missing:
            raise RuntimeError(f"civilization package lacks {missing[0]}: {archive}")
        relative_entries = {
            PurePosixPath(
                *_zip_entry_path(archive, info.filename).parts[len(root.parts) :]
            )
            for info in entries
        }
        if (
            PurePosixPath("music_short.mp3") in relative_entries
            and PurePosixPath("music.mp3") not in relative_entries
        ):
            raise RuntimeError(
                "civilization package has music_short.mp3 without music.mp3"
            )
        if {
            relative
            for relative in relative_entries
            if relative.parts[:1] == ("voice",)
        } != _civilization_voice_paths(definition):
            raise RuntimeError(
                "civilization package voice files do not match civilization.toml"
            )
        content_paths = {
            relative
            for relative in relative_entries
            if relative.parts[:1] == ("content",)
        }
        if content_paths and content_paths != {CONTENT_ARCHIVE}:
            raise RuntimeError("civilization content must contain only content/dlc.fpk")
        if source_files is not None:
            source_map = {relative: path for relative, path in source_files}
            if relative_entries != set(source_map):
                raise RuntimeError(
                    f"package file set differs from source package: {archive.name}"
                )
            for relative, source in source_map.items():
                if package.read((root / relative).as_posix()) != source.read_bytes():
                    raise RuntimeError(
                        f"package file differs from source package: {archive.name}:{relative}"
                    )


def verify_packages(root, mods, civilizations=()):
    for name in mods:
        archive = root / "out" / "pkg" / "mods" / f"{name}.zip"
        if not archive.is_file():
            raise RuntimeError(f"missing package: {archive}")
        source_mod = load_manifest(root / "mods" / name / "mod.toml", name)
        verify_package_archive(archive, name, source_mod, root / "mods" / name)
    for name in civilizations:
        archive = root / "out" / "pkg" / "mods" / f"{name}.zip"
        if not archive.is_file():
            raise RuntimeError(f"missing package: {archive}")
        source_mod = load_civilization_manifest(
            root / CIVILIZATIONS_DIRECTORY / name / "mod.toml", name
        )
        verify_civilization_archive(
            archive,
            name,
            source_mod,
            root / CIVILIZATIONS_DIRECTORY / name,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title-dir", type=Path)
    parser.add_argument(
        "--skip-lua-format",
        action="store_true",
        help="skip CodeFormat on hosts without a pinned asset; retain Lua source checks",
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    files = tracked_files(root)
    sdk_lock, title_lock = verify_locks(root)
    verify_public_tree(root, files)
    mods = verify_manifests(root)
    civilizations = verify_civilization_manifests(root)
    asset_packs = verify_asset_packs(root)
    map_packs = verify_map_packs(root)
    if args.skip_lua_format:
        print("Lua formatter check explicitly skipped; Lua source checks retained.")
    elif format_lua_main(["check"]):
        raise RuntimeError("Lua formatter check failed; see the diagnostic above")
    run(["git", "diff", "--check"], root)
    verify_python(root)
    verify_focused_tests(root)

    if args.title_dir:
        verify_title_checkout(args.title_dir.resolve(), title_lock)
    run([sys.executable, str(root / "tools" / "build_mods.py")], root)
    verify_packages(root, mods, civilizations)
    run(
        [
            sys.executable,
            str(root / "tools" / "build_asset_packs.py"),
            "--package",
        ],
        root,
    )
    verify_asset_packs(root, check_packages=True)
    inventory = [
        *(f"{name} (lua)" for name in mods),
        *(f"{name} (civilization)" for name in civilizations),
    ]
    print("Package inventory: " + ", ".join(inventory))

    print(
        f"Verified {len(mods) + len(civilizations)} package(s), "
        f"{len(asset_packs)} asset pack(s) and "
        f"{len(map_packs)} map pack(s) with recorded SDK {sdk_lock['version']}."
    )


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        RuntimeError,
        subprocess.CalledProcessError,
        UnicodeError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
