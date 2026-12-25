#!/usr/bin/env python3
"""Assemble and package ReRevved Lua mods."""

import argparse
import os
import re
import shutil
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath

import mod_content

PACKAGE_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
PACKAGE_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+$")
MANIFEST_TOP_LEVEL_KEYS = {"manifest_version", "mod", "payload"}
MANIFEST_CONTENT_KEYS = {"kind", "definition"}
MANIFEST_KEYS = {
    "id",
    "name",
    "version",
    "author",
    "description",
    "min_game_version",
}
OPTIONAL_PACKAGE_FILES = {"icon.png", "README.md"}
ASSET_DIRECTORY = "assets"
CONTENT_ARCHIVE = (
    PurePosixPath(mod_content.CONTENT_DIRECTORY) / mod_content.ARCHIVE_NAME
)
CIVILIZATIONS_DIRECTORY = "civilizations"
CIVILIZATION_CONTENT_KIND = "civilization"
CIVILIZATION_VOICE_STEM_RE = re.compile(r"^[a-z0-9_]{1,31}$")
CIVILIZATION_VOICE_CODE_RE = re.compile(r"^[A-Z0-9]{1,15}$")
CIVILIZATION_IMAGE_FILES = {
    "icon.dds": (False, "icon"),
    "leader.dds": (False, "leader portrait"),
    "leader_large.dds": (True, "large leader portrait"),
}
CIVILIZATION_SMALL_IMAGE = "achievement_win.dds"
CIVILIZATION_MUSIC_FILES = {"music.mp3", "music_short.mp3"}
CIVILIZATION_FILE_SIZE_LIMIT = 1 << 20
CIVILIZATION_MUSIC_SIZE_LIMIT = 71136
CIVILIZATION_CITY_COUNT = 16
CIVILIZATION_NAME_LIMIT = 63
CIVILIZATION_LINE_LIMIT = 120
CIVILIZATION_ERA_BONUS_LIMIT = 80
CIVILIZATION_LEADER_FIGURE_LIMIT = 31
LUA_PAYLOAD_KEYS = {"kind", "entry", "api", "api_version", "requires"}
LUA_SOURCE_LIMIT = 256 * 1024
NATIVE_SOURCE_SUFFIXES = {
    ".c",
    ".cc",
    ".cmake",
    ".cpp",
    ".cxx",
    ".c++",
    ".h",
    ".hh",
    ".hpp",
    ".hxx",
    ".h++",
}
NATIVE_BINARY_SUFFIXES = {
    ".dll",
    ".so",
    ".dylib",
    ".exe",
    ".o",
    ".obj",
    ".a",
    ".lib",
    ".bin",
    ".pdb",
}


def _warn_unknown(path, scope, keys, allowed):
    for key in sorted(set(keys) - allowed):
        print(
            f"warning: {path}: unknown {scope} field {key!r}",
            file=sys.stderr,
        )


def _require_string(value, field, path, *, nonempty=False):
    if not isinstance(value, str) or (nonempty and not value.strip()):
        state = "nonempty " if nonempty else ""
        raise RuntimeError(f"{path}: {field} must be a {state}string")
    return value


def _validate_version(
    value, field, path, version_re=VERSION_RE, syntax="numeric major.minor.patch"
):
    _require_string(value, field, path)
    if not version_re.fullmatch(value):
        raise RuntimeError(f"{path}: {field} must use {syntax} syntax")


def parse_manifest_data(value, source, expected_id=None):
    """Return validated first-party Lua metadata with its payload table."""
    if not isinstance(value, dict):
        raise RuntimeError(f"{source}: manifest must be a TOML table")
    version = value.get("manifest_version")
    if type(version) is int and version == 1:
        raise RuntimeError(
            f"{source}: first-party packages are Lua; use manifest_version = 2"
        )
    if type(version) is not int or version != 2:
        raise RuntimeError(f"{source}: manifest_version must be integer 2")
    _warn_unknown(source, "top-level", value.keys(), MANIFEST_TOP_LEVEL_KEYS)
    mod = value.get("mod")
    if not isinstance(mod, dict):
        raise RuntimeError(f"{source}: [mod] table is required")
    native = sorted(_native_fields(value))
    if native:
        raise RuntimeError(
            f"{source}: native field(s) not allowed in version 2: {', '.join(native)}"
        )
    _warn_unknown(source, "[mod]", mod.keys(), MANIFEST_KEYS)

    required = {"id", "name", "version"}
    missing = sorted(required - mod.keys())
    if missing:
        raise RuntimeError(f"{source}: missing [mod] field(s): {', '.join(missing)}")

    package_id = _require_string(mod["id"], "[mod].id", source, nonempty=True)
    if not PACKAGE_ID_RE.fullmatch(package_id) or len(package_id) > 63:
        raise RuntimeError(f"{source}: [mod].id is not a valid package ID")
    if expected_id is not None and package_id != expected_id:
        raise RuntimeError(
            f"{source}: [mod].id {package_id!r} does not match {expected_id!r}"
        )
    _require_string(mod["name"], "[mod].name", source, nonempty=True)
    _validate_version(
        mod["version"],
        "[mod].version",
        source,
        PACKAGE_VERSION_RE,
        "numeric major.minor",
    )
    for field in ("author", "description"):
        if field in mod:
            _require_string(mod[field], f"[mod].{field}", source)
    if "min_game_version" in mod:
        _validate_version(mod["min_game_version"], "[mod].min_game_version", source)
    payload = _validate_lua_payload(value.get("payload"), source)
    return {**mod, "payload": payload}


def parse_civilization_manifest_data(value, source, expected_id=None):
    """Return validated Lua metadata for a custom civilization package."""
    if not isinstance(value, dict):
        raise RuntimeError(f"{source}: manifest must be a TOML table")
    content = value.get("content")
    if not isinstance(content, dict):
        raise RuntimeError(f"{source}: [content] table is required for a civilization")
    _reject_unknown(source, "[content]", content, MANIFEST_CONTENT_KEYS)
    if content.get("kind") != CIVILIZATION_CONTENT_KIND:
        raise RuntimeError(
            f"{source}: [content].kind must be {CIVILIZATION_CONTENT_KIND}"
        )
    definition = _require_string(
        content.get("definition"), "[content].definition", source, nonempty=True
    )
    if (
        not re.fullmatch(r"[a-z0-9_-]{1,58}\.toml", definition)
        or not definition.endswith(".toml")
        or any(char in definition for char in "/\\:<>" + '"|?*')
        or any(ord(char) < 32 for char in definition)
        or PureWindowsPath(definition).is_reserved()
        or PurePosixPath(definition).name != definition
    ):
        raise RuntimeError(
            f"{source}: [content].definition must be one safe direct-child .toml filename"
        )
    base = dict(value)
    base.pop("content")
    mod = parse_manifest_data(base, source, expected_id)
    return {**mod, "content": {"kind": content["kind"], "definition": definition}}


def _native_fields(value):
    """Return native field names anywhere in a TOML value, as the SDK rejects."""
    found = set()
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"code", "plugin_abi"}:
                found.add(key)
            found |= _native_fields(child)
    elif isinstance(value, list):
        for child in value:
            found |= _native_fields(child)
    return found


def _reject_unknown(source, scope, fields, allowed):
    unknown = sorted(set(fields) - allowed)
    if unknown:
        raise RuntimeError(f"{source}: unknown {scope} field(s): {', '.join(unknown)}")


def _validate_lua_payload(payload, source):
    if not isinstance(payload, dict):
        raise RuntimeError(f"{source}: exactly one [payload] table is required")
    _reject_unknown(source, "[payload]", payload, LUA_PAYLOAD_KEYS)
    missing = sorted(LUA_PAYLOAD_KEYS - payload.keys())
    if missing:
        raise RuntimeError(
            f"{source}: missing [payload] field(s): {', '.join(missing)}"
        )
    if payload["kind"] != "lua":
        raise RuntimeError(f"{source}: [payload].kind must be lua")
    entry = _require_string(payload["entry"], "[payload].entry", source, nonempty=True)
    if (
        len(entry) <= len(".lua")
        or not entry.endswith(".lua")
        or any(char in entry for char in '/\\:<>"|?*')
        or any(ord(char) < 32 for char in entry)
        or PureWindowsPath(entry).is_reserved()
        or PurePosixPath(entry).name != entry
    ):
        raise RuntimeError(
            f"{source}: [payload].entry must be one safe direct-child .lua filename"
        )
    _require_string(payload["api"], "[payload].api", source, nonempty=True)
    if (
        type(payload["api_version"]) is not int
        or not 0 < payload["api_version"] <= 0xFFFFFFFF
    ):
        raise RuntimeError(
            f"{source}: [payload].api_version must be a positive integer"
        )
    requires = payload["requires"]
    if (
        not isinstance(requires, list)
        or not requires
        or any(
            not isinstance(domain, str) or not re.fullmatch(r"[a-z0-9_-]{1,63}", domain)
            for domain in requires
        )
        or len(set(requires)) != len(requires)
    ):
        raise RuntimeError(
            f"{source}: [payload].requires must be distinct nonempty domain names "
            "of 1 to 63 lowercase letters, digits, underscores or hyphens"
        )
    return payload


def validate_lua_source(data, source):
    if len(data) > LUA_SOURCE_LIMIT:
        raise RuntimeError(f"{source}: Lua entry exceeds 256 KiB")
    if data.startswith(b"\x1bLua"):
        raise RuntimeError(f"{source}: Lua bytecode is not allowed")
    if data.startswith(b"\xef\xbb\xbf"):
        raise RuntimeError(f"{source}: UTF-8 BOM is not allowed")
    if not data.isascii():
        raise RuntimeError(f"{source}: Lua entry must be ASCII")
    if b"\r" in data or not data.endswith(b"\n"):
        raise RuntimeError(
            f"{source}: Lua entry requires LF line endings and a final newline"
        )
    if b"\t" in data or any(line.rstrip(b" \t") != line for line in data.split(b"\n")):
        raise RuntimeError(f"{source}: Lua entry forbids tabs and trailing whitespace")


def _read_lua_source(path):
    if _is_reparse_point(path) or not path.is_file():
        raise RuntimeError(f"Lua entry must be a regular file: {path}")
    with path.open("rb") as entry:
        data = entry.read(LUA_SOURCE_LIMIT + 1)
    validate_lua_source(data, path)


def _validate_lua_relative(path, entry):
    if (
        "code" in path.parts
        or path.name.lower() == "cmakelists.txt"
        or path.suffix.lower() in NATIVE_SOURCE_SUFFIXES
    ):
        raise RuntimeError(f"native source or code/ in Lua package: {path}")
    if path.suffix.lower() in NATIVE_BINARY_SUFFIXES or ".so." in path.name.lower():
        raise RuntimeError(f"native binary in Lua package: {path}")
    if path == PurePosixPath(entry):
        return
    _validate_runtime_relative(path)


def validate_lua_binary_header(data, source):
    # Check executable signatures as well as extensions, including renamed assets.
    if data.startswith(
        (
            b"MZ",
            b"\x7fELF",
            b"!<arch>\n",
            b"\xfe\xed\xfa\xce",
            b"\xce\xfa\xed\xfe",
            b"\xfe\xed\xfa\xcf",
            b"\xcf\xfa\xed\xfe",
            b"\xca\xfe\xba\xbe",
            b"\xbe\xba\xfe\xca",
            b"\xca\xfe\xba\xbf",
            b"\xbf\xba\xfe\xca",
        )
    ):
        raise RuntimeError(f"native binary in Lua package: {source}")


def load_manifest(path, expected_id=None):
    try:
        value = tomllib.loads(path.read_text(encoding="ascii"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise RuntimeError(f"{path}: invalid TOML: {error}") from error
    return parse_manifest_data(value, path, expected_id)


def load_civilization_manifest(path, expected_id=None):
    try:
        value = tomllib.loads(path.read_text(encoding="ascii"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise RuntimeError(f"{path}: invalid TOML: {error}") from error
    return parse_civilization_manifest_data(value, path, expected_id)


def _read_u32(data, offset):
    return int.from_bytes(data[offset : offset + 4], "little")


def validate_civilization_dds(data, source, *, large=False):
    """Validate one of the uncompressed A8R8G8B8 civilization portraits."""
    if len(data) > CIVILIZATION_FILE_SIZE_LIMIT:
        raise RuntimeError(
            f"{source}: DDS file exceeds {CIVILIZATION_FILE_SIZE_LIMIT} bytes"
        )
    if (
        len(data) < 128
        or data[:4] != b"DDS "
        or _read_u32(data, 4) != 124
        or _read_u32(data, 76) != 32
        or (_read_u32(data, 80) & 0x41) != 0x41
        or _read_u32(data, 88) != 32
        or _read_u32(data, 92) != 0x00FF0000
        or _read_u32(data, 96) != 0x0000FF00
        or _read_u32(data, 100) != 0x000000FF
        or _read_u32(data, 104) != 0xFF000000
    ):
        raise RuntimeError(
            f"{source}: expected an uncompressed 32-bit A8R8G8B8 DDS file"
        )
    width, height = _read_u32(data, 16), _read_u32(data, 12)
    if (
        width == 0
        or height == 0
        or width > 4096
        or height > 4096
        or len(data) - 128 != width * height * 4
    ):
        raise RuntimeError(f"{source}: DDS pixels have the wrong length")
    if large:
        valid = height == 348 and width <= 512
        expected = "height 348 and width up to 512"
    else:
        valid = width == 128 and height == 128
        expected = "128 x 128"
    if not valid:
        raise RuntimeError(f"{source}: DDS is {width} x {height}, expected {expected}")


def validate_mpeg_layer3(data, source):
    """Validate a complete sequence of MPEG audio Layer 3 frames."""
    if not data or len(data) > CIVILIZATION_MUSIC_SIZE_LIMIT:
        raise RuntimeError(
            f"{source}: MP3 must be 1 to {CIVILIZATION_MUSIC_SIZE_LIMIT} bytes"
        )
    bitrate_v1 = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
    bitrate_v2 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
    sample_rates_v1 = (44100, 48000, 32000)
    position = 0
    while position < len(data):
        if len(data) - position < 4:
            raise RuntimeError(f"{source}: MP3 has a truncated frame header")
        version = (data[position + 1] >> 3) & 3
        layer = (data[position + 1] >> 1) & 3
        bitrate = data[position + 2] >> 4
        rate = (data[position + 2] >> 2) & 3
        if (
            data[position] != 0xFF
            or (data[position + 1] & 0xE0) != 0xE0
            or version == 1
            or layer != 1
            or bitrate in (0, 15)
            or rate == 3
        ):
            raise RuntimeError(f"{source}: MP3 is not whole MPEG audio Layer 3 frames")
        mpeg1 = version == 3
        kbps = (bitrate_v1 if mpeg1 else bitrate_v2)[bitrate]
        sample_rate = sample_rates_v1[rate] >> (
            0 if mpeg1 else 1 if version == 2 else 2
        )
        padding = (data[position + 2] >> 1) & 1
        frame_length = (144 if mpeg1 else 72) * kbps * 1000 // sample_rate + padding
        if frame_length > len(data) - position:
            raise RuntimeError(f"{source}: MP3 has a truncated frame")
        position += frame_length


def _civilization_text(value, field, source, limit, *, nonempty=True):
    if (
        not isinstance(value, str)
        or (nonempty and not value)
        or len(value) > limit
        or not value.isascii()
        or any(ord(char) < 32 or char in "@%" for char in value)
    ):
        state = "nonempty " if nonempty else ""
        raise RuntimeError(
            f"{source}: {field} must be {state}printable ASCII text of at most {limit} characters"
        )
    return value


def validate_civilization_definition(data, source):
    """Parse and validate the title-facing civilization definition."""
    if len(data) > CIVILIZATION_FILE_SIZE_LIMIT:
        raise RuntimeError(
            f"{source}: definition exceeds {CIVILIZATION_FILE_SIZE_LIMIT} bytes"
        )
    try:
        definition = tomllib.loads(data.decode("ascii"))
    except (UnicodeError, tomllib.TOMLDecodeError) as error:
        raise RuntimeError(f"{source}: invalid TOML: {error}") from error
    for field in ("civilization", "leader"):
        _civilization_text(
            definition.get(field), field, source, CIVILIZATION_NAME_LIMIT
        )
    colour = definition.get("colour")
    if not isinstance(colour, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", colour):
        raise RuntimeError(f"{source}: colour must use #RRGGBB syntax")
    cities = definition.get("cities")
    if not isinstance(cities, list) or len(cities) != CIVILIZATION_CITY_COUNT:
        raise RuntimeError(
            f"{source}: cities must contain {CIVILIZATION_CITY_COUNT} names"
        )
    for index, city in enumerate(cities, 1):
        _civilization_text(
            city,
            f"cities[{index}]",
            source,
            CIVILIZATION_NAME_LIMIT,
        )
    eras = definition.get("era_bonuses")
    if not isinstance(eras, dict):
        raise RuntimeError(f"{source}: era_bonuses must be a table")
    for era in ("ancient", "medieval", "industrial", "modern"):
        _civilization_text(
            eras.get(era),
            f"era_bonuses.{era}",
            source,
            CIVILIZATION_ERA_BONUS_LIMIT,
        )
    for field in ("starting_bonus", "special_units"):
        if field in definition:
            _civilization_text(
                definition[field],
                field,
                source,
                CIVILIZATION_LINE_LIMIT,
                nonempty=False,
            )
    if "leader_figure" in definition:
        figure = definition["leader_figure"]
        if (
            not isinstance(figure, str)
            or not 1 <= len(figure) <= CIVILIZATION_LEADER_FIGURE_LIMIT
            or not CIVILIZATION_VOICE_STEM_RE.fullmatch(figure)
        ):
            raise RuntimeError(
                f"{source}: leader_figure must be 1 to "
                f"{CIVILIZATION_LEADER_FIGURE_LIMIT} lowercase letters, digits or underscores"
            )
    achievements = definition.get("achievements")
    if achievements is not None:
        if not isinstance(achievements, dict):
            raise RuntimeError(f"{source}: achievements must be a table")
        if "win" in achievements and achievements["win"] != CIVILIZATION_SMALL_IMAGE:
            raise RuntimeError(
                f"{source}: achievements.win must be {CIVILIZATION_SMALL_IMAGE}"
            )
    unique_unit = definition.get("unique_unit")
    if unique_unit is not None:
        if not isinstance(unique_unit, dict):
            raise RuntimeError(f"{source}: unique_unit must be a table")
        for field in ("base", "name", "army"):
            _civilization_text(
                unique_unit.get(field),
                f"unique_unit.{field}",
                source,
                CIVILIZATION_NAME_LIMIT,
            )
    voice = definition.get("voice")
    if voice is not None:
        if not isinstance(voice, dict):
            raise RuntimeError(f"{source}: voice must be a table")
        if voice.get("directory", "voice") != "voice":
            raise RuntimeError(f"{source}: voice.directory must be voice")
        stem = voice.get("stem")
        code = voice.get("code")
        entries = voice.get("entries")
        if not isinstance(stem, str) or not CIVILIZATION_VOICE_STEM_RE.fullmatch(stem):
            raise RuntimeError(f"{source}: voice.stem is invalid")
        if not isinstance(code, str) or not CIVILIZATION_VOICE_CODE_RE.fullmatch(code):
            raise RuntimeError(f"{source}: voice.code is invalid")
        if (
            not isinstance(entries, list)
            or not entries
            or len(entries) > 20
            or any(
                type(entry) is not int or not 1 <= entry <= 9999 for entry in entries
            )
            or len(set(entries)) != len(entries)
        ):
            raise RuntimeError(
                f"{source}: voice.entries must contain at most 20 distinct integers from 1 to 9999"
            )
    return definition


def _civilization_voice_paths(definition):
    voice = definition.get("voice")
    if voice is None:
        return set()
    stem = voice["stem"]
    return {PurePosixPath("voice") / f"{stem}{entry}.mp3" for entry in voice["entries"]}


def _civilization_required_paths(manifest, definition):
    required = {
        PurePosixPath("mod.toml"),
        PurePosixPath(manifest["content"]["definition"]),
        PurePosixPath(manifest["payload"]["entry"]),
        *(PurePosixPath(name) for name in CIVILIZATION_IMAGE_FILES),
        *_civilization_voice_paths(definition),
    }
    achievements = definition.get("achievements", {})
    if "win" in achievements:
        required.add(PurePosixPath(CIVILIZATION_SMALL_IMAGE))
    return required


def discover_mods(source_root):
    """Return Lua package IDs discovered under the source root."""
    mods = []
    for entry in sorted(source_root.iterdir()):
        if not entry.is_dir():
            continue
        if _is_reparse_point(entry):
            raise RuntimeError(f"reparse point in Lua package: {entry}")
        if not PACKAGE_ID_RE.fullmatch(entry.name) or len(entry.name) > 63:
            raise RuntimeError(f"invalid package source directory: {entry.name}")
        manifest = entry / "mod.toml"
        if _is_reparse_point(manifest):
            raise RuntimeError(f"reparse point in Lua package: {manifest}")
        if not manifest.is_file():
            raise RuntimeError(f"mod has no manifest: {entry.name}")
        mod = load_manifest(manifest, entry.name)
        validate_runtime_tree(entry, mod)
        mods.append(entry.name)
    return mods


def discover_civilizations(source_root):
    """Return civilization package IDs discovered under the source root."""
    source_root = Path(source_root)
    if not source_root.exists():
        return []
    if _is_reparse_point(source_root) or not source_root.is_dir():
        raise RuntimeError(
            f"civilization source root is not a directory: {source_root}"
        )
    civilizations = []
    for entry in sorted(source_root.iterdir()):
        if not entry.is_dir():
            raise RuntimeError(f"invalid civilization source entry: {entry}")
        if _is_reparse_point(entry):
            raise RuntimeError(f"reparse point in civilization package: {entry}")
        if not PACKAGE_ID_RE.fullmatch(entry.name) or len(entry.name) > 63:
            raise RuntimeError(f"invalid civilization source directory: {entry.name}")
        manifest = entry / "mod.toml"
        if _is_reparse_point(manifest) or not manifest.is_file():
            raise RuntimeError(f"civilization has no manifest: {entry.name}")
        parsed = load_civilization_manifest(manifest, entry.name)
        validate_civilization_tree(entry, parsed)
        civilizations.append(entry.name)
    return civilizations


def _is_reparse_point(path):
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if is_junction is not None and is_junction():
        return True
    try:
        attributes = path.stat(follow_symlinks=False).st_file_attributes
    except (FileNotFoundError, AttributeError):
        return False
    return bool(attributes & 0x400)


def _reparse_points(root):
    pending = [root]
    while pending:
        current = pending.pop()
        try:
            entries = list(os.scandir(current))
        except FileNotFoundError:
            continue
        for entry in entries:
            child = Path(entry.path)
            if _is_reparse_point(child):
                yield child
                continue
            if entry.is_dir(follow_symlinks=False):
                pending.append(child)


def _validate_civilization_file(relative, data, manifest, definition, source):
    entry = PurePosixPath(manifest["payload"]["entry"])
    definition_path = PurePosixPath(manifest["content"]["definition"])
    if relative == entry:
        validate_lua_source(data, source)
    elif relative == definition_path:
        validate_civilization_definition(data, source)
    elif relative in {PurePosixPath(name) for name in CIVILIZATION_IMAGE_FILES}:
        validate_civilization_dds(
            data, source, large=CIVILIZATION_IMAGE_FILES[relative.name][0]
        )
    elif relative == PurePosixPath(CIVILIZATION_SMALL_IMAGE):
        validate_civilization_dds(data, source)
    elif (
        relative.name in CIVILIZATION_MUSIC_FILES
        or relative in _civilization_voice_paths(definition)
    ):
        validate_mpeg_layer3(data, source)
    elif relative == CONTENT_ARCHIVE:
        if len(data) > mod_content.MAX_ARCHIVE_BYTES:
            raise RuntimeError(
                f"{source}: archive of {len(data)} bytes exceeds "
                f"{mod_content.MAX_ARCHIVE_BYTES} bytes"
            )
        mod_content.parse_fpk(data, source)


def validate_civilization_tree(mod_dir, manifest=None, source_dir=None):
    """Validate a civilization source tree or an assembled runtime tree."""
    mod_dir = Path(mod_dir)
    if not mod_dir.is_dir() or _is_reparse_point(mod_dir):
        raise RuntimeError(f"civilization package directory is missing: {mod_dir}")
    linked = next(_reparse_points(mod_dir), None)
    if linked is not None:
        raise RuntimeError(f"reparse point in civilization package: {linked}")
    manifest_path = mod_dir / "mod.toml"
    actual_manifest = load_civilization_manifest(manifest_path, mod_dir.name)
    if manifest is not None and actual_manifest != manifest:
        raise RuntimeError(f"civilization manifest differs from source: {mod_dir}")
    manifest = actual_manifest
    definition_path = mod_dir / manifest["content"]["definition"]
    if _is_reparse_point(definition_path) or not definition_path.is_file():
        raise RuntimeError(f"civilization definition is missing: {definition_path}")
    definition = validate_civilization_definition(
        definition_path.read_bytes(), definition_path
    )
    required = _civilization_required_paths(manifest, definition)
    files = []
    for path in sorted(mod_dir.rglob("*")):
        relative = PurePosixPath(path.relative_to(mod_dir).as_posix())
        if _is_reparse_point(path):
            raise RuntimeError(f"reparse point in civilization package: {relative}")
        if path.is_dir():
            if relative not in {
                PurePosixPath("content"),
                PurePosixPath("voice"),
            }:
                raise RuntimeError(
                    f"unsupported directory in civilization package: {relative}"
                )
            continue
        if not path.is_file():
            raise RuntimeError(f"non-regular civilization package entry: {relative}")
        allowed = relative in required
        if relative.name in CIVILIZATION_MUSIC_FILES and len(relative.parts) == 1:
            allowed = True
        if relative == CONTENT_ARCHIVE:
            allowed = True
        if not allowed:
            raise RuntimeError(f"unsupported civilization package entry: {relative}")
        data = path.read_bytes()
        if relative == PurePosixPath("mod.toml"):
            try:
                data.decode("ascii")
            except UnicodeDecodeError as error:
                raise RuntimeError(f"{path}: manifest must be ASCII") from error
        _validate_civilization_file(relative, data, manifest, definition, path)
        if source_dir is not None:
            source = Path(source_dir) / relative
            if not source.is_file() or source.read_bytes() != data:
                raise RuntimeError(
                    f"{path}: assembled file differs from source package"
                )
        files.append((relative, path))
    missing = sorted(required - {relative for relative, _ in files})
    if missing:
        raise RuntimeError(f"civilization package lacks {missing[0]}: {mod_dir}")
    if PurePosixPath("music_short.mp3") in {
        relative for relative, _ in files
    } and PurePosixPath("music.mp3") not in {relative for relative, _ in files}:
        raise RuntimeError("civilization package has music_short.mp3 without music.mp3")
    voice_paths = {
        relative for relative, _ in files if relative.parts[:1] == ("voice",)
    }
    if voice_paths != _civilization_voice_paths(definition):
        raise RuntimeError(
            "civilization package voice files do not match civilization.toml"
        )
    content_paths = {
        relative for relative, _ in files if relative.parts[:1] == ("content",)
    }
    if content_paths and content_paths != {CONTENT_ARCHIVE}:
        raise RuntimeError("civilization content must contain only content/dlc.fpk")
    return files


def _remove_generated_directory(path, generated_root, *, base=None):
    generated_root = Path(generated_root)
    if base is not None:
        base = Path(base)
        if not generated_root.is_relative_to(base):
            raise RuntimeError(
                f"generated package root is outside {base}: {generated_root}"
            )
        relative = generated_root.relative_to(base)
        for depth in range(1, len(relative.parts) + 1):
            link = base.joinpath(*relative.parts[:depth])
            if _is_reparse_point(link):
                raise RuntimeError(f"generated package root is a reparse point: {link}")
    if _is_reparse_point(generated_root):
        raise RuntimeError(
            f"generated package root is a reparse point: {generated_root}"
        )
    resolved_root = generated_root.resolve(strict=False)
    if not PACKAGE_ID_RE.fullmatch(path.name) or len(path.name) > 63:
        raise RuntimeError(f"invalid generated package directory: {path}")
    if path.parent.resolve(strict=False) != resolved_root:
        raise RuntimeError(
            f"generated package path is outside {generated_root}: {path}"
        )
    if _is_reparse_point(path):
        raise RuntimeError(f"refusing to remove reparse point: {path}")
    resolved_path = path.resolve(strict=False)
    if resolved_path.parent != resolved_root or not resolved_path.is_relative_to(
        resolved_root
    ):
        raise RuntimeError(
            f"generated package path is outside {generated_root}: {path}"
        )
    if path.exists():
        if not path.is_dir():
            raise RuntimeError(f"generated package path is not a directory: {path}")
        reparse_points = list(_reparse_points(path))
        if reparse_points:
            raise RuntimeError(
                f"refusing to remove package tree containing reparse point: {reparse_points[0]}"
            )
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def assemble_lua_mod(root, package_id):
    source_dir = root / "mods" / package_id
    if _is_reparse_point(source_dir):
        raise RuntimeError(f"reparse point in Lua package: {source_dir}")
    linked = next(_reparse_points(source_dir), None)
    if linked is not None:
        raise RuntimeError(f"reparse point in Lua package: {linked}")
    mod = load_manifest(source_dir / "mod.toml", package_id)
    files = validate_runtime_tree(source_dir, mod)
    content_dir = source_dir / mod_content.CONTENT_DIRECTORY
    destination = root / "out" / "mods" / package_id
    _remove_generated_directory(destination, root / "out" / "mods", base=root)
    for relative, source in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    if content_dir.is_dir():
        archive = destination / CONTENT_ARCHIVE
        archive.parent.mkdir()
        archive.write_bytes(mod_content.build_archive(content_dir))
    validate_runtime_tree(destination, mod, source_dir=source_dir)


def assemble_civilization(root, package_id):
    source_dir = root / CIVILIZATIONS_DIRECTORY / package_id
    if _is_reparse_point(source_dir):
        raise RuntimeError(f"reparse point in civilization package: {source_dir}")
    linked = next(_reparse_points(source_dir), None)
    if linked is not None:
        raise RuntimeError(f"reparse point in civilization package: {linked}")
    manifest = load_civilization_manifest(source_dir / "mod.toml", package_id)
    files = validate_civilization_tree(source_dir, manifest)
    destination = root / "out" / "mods" / package_id
    _remove_generated_directory(destination, root / "out" / "mods", base=root)
    for relative, source in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    validate_civilization_tree(destination, manifest, source_dir=source_dir)


def _validate_runtime_relative(path):
    """Validate the manifest and optional runtime file paths."""
    if path.is_absolute() or "\\" in path.as_posix() or ".." in path.parts:
        raise RuntimeError(f"invalid runtime path: {path}")
    parts = path.parts
    if len(parts) == 1:
        if parts[0] == "mod.toml" or parts[0] in OPTIONAL_PACKAGE_FILES:
            return None
        if parts[0].startswith("LICENSE"):
            return None
        raise RuntimeError(f"source or unsupported file in runtime package: {path}")
    if len(parts) >= 2 and parts[0] == ASSET_DIRECTORY:
        return None
    if path == CONTENT_ARCHIVE:
        return None
    raise RuntimeError(f"unsupported runtime package path: {path}")


def validate_runtime_tree(mod_dir, mod, source_dir=None):
    """Validate a source tree, or a packaged tree when source_dir is given.

    A source tree may hold content/*.png; a packaged tree may hold only
    content/dlc.fpk, which must equal the archive built from source_dir.
    """
    packaged = source_dir is not None
    if not mod_dir.is_dir() or mod_dir.is_symlink():
        raise RuntimeError(f"runtime package directory is missing: {mod_dir}")
    files = []
    if _is_reparse_point(mod_dir):
        raise RuntimeError(f"reparse point in Lua package: {mod_dir}")
    linked = next(_reparse_points(mod_dir), None)
    if linked is not None:
        raise RuntimeError(f"reparse point in Lua package: {linked}")
    for path in sorted(mod_dir.rglob("*")):
        relative = PurePosixPath(path.relative_to(mod_dir).as_posix())
        if path.is_symlink():
            raise RuntimeError(f"symlink in runtime package: {relative}")
        if relative.parts[0] == mod_content.CONTENT_DIRECTORY and not (
            packaged and path.is_file()
        ):
            continue
        if path.is_dir():
            if "code" in relative.parts or relative.parts[0] != ASSET_DIRECTORY:
                raise RuntimeError(
                    f"unsupported directory or code/ in Lua package: {relative}"
                )
            continue
        if not path.is_file():
            raise RuntimeError(f"non-regular runtime package entry: {relative}")
        _validate_lua_relative(relative, mod["payload"]["entry"])
        with path.open("rb") as runtime_file:
            validate_lua_binary_header(runtime_file.read(8), path)
        files.append((relative, path))
    if not any(relative == PurePosixPath("mod.toml") for relative, _ in files):
        raise RuntimeError(f"runtime package has no mod.toml: {mod_dir}")
    entry = mod_dir / mod["payload"]["entry"]
    _read_lua_source(entry)
    _validate_content(mod_dir, entry, files, source_dir, mod["id"])
    return files


def _validate_content(mod_dir, entry, files, source_dir, package_id):
    """Check content/ sources, or the packaged archive built from them."""
    content_dir = mod_dir / mod_content.CONTENT_DIRECTORY
    if source_dir is None:
        if content_dir.is_dir():
            mod_content.check_package_id(package_id)
            mod_content.build_archive(content_dir)
            mod_content.check_icon_keys(content_dir, entry.read_bytes(), entry.name)
        elif content_dir.exists():
            raise RuntimeError(f"content must be a directory: {content_dir}")
        return
    source_content = source_dir / mod_content.CONTENT_DIRECTORY
    has_archive = any(relative == CONTENT_ARCHIVE for relative, _ in files)
    if has_archive or source_content.is_dir():
        mod_content.check_package_id(package_id)
    if has_archive and not source_content.is_dir():
        raise RuntimeError(f"content archive without content sources: {mod_dir}")
    if source_content.is_dir():
        if not has_archive:
            raise RuntimeError(f"package has no {CONTENT_ARCHIVE}: {mod_dir}")
        archive = mod_dir / CONTENT_ARCHIVE
        mod_content.check_archive(archive.read_bytes(), source_content, archive)


def package_mod(root, package_id):
    package_dir = root / "out" / "pkg" / "mods"
    package_dir.mkdir(parents=True, exist_ok=True)
    mod_dir = root / "out" / "mods" / package_id
    mod = load_manifest(mod_dir / "mod.toml", package_id)
    files = validate_runtime_tree(mod_dir, mod, source_dir=root / "mods" / package_id)
    archive = package_dir / f"{package_id}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for relative, path in files:
            archive_path = PurePosixPath("mods") / package_id / relative
            output.write(path, archive_path.as_posix())
    print(f"Packaged {archive}")


def package_civilization(root, package_id):
    package_dir = root / "out" / "pkg" / "mods"
    package_dir.mkdir(parents=True, exist_ok=True)
    source_dir = root / CIVILIZATIONS_DIRECTORY / package_id
    mod_dir = root / "out" / "mods" / package_id
    manifest = load_civilization_manifest(mod_dir / "mod.toml", package_id)
    files = validate_civilization_tree(mod_dir, manifest, source_dir=source_dir)
    archive = package_dir / f"{package_id}.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        for relative, path in files:
            archive_path = PurePosixPath("mods") / package_id / relative
            output.write(path, archive_path.as_posix())
    print(f"Packaged {archive}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mod", action="append", dest="mods", metavar="ID")
    parser.add_argument(
        "--list", action="store_true", help="List discovered mods and exit"
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    mods = discover_mods(root / "mods")
    civilizations = discover_civilizations(root / CIVILIZATIONS_DIRECTORY)
    duplicate_ids = sorted(set(mods) & set(civilizations))
    if duplicate_ids:
        raise RuntimeError(
            "package ID is declared by both mods and civilizations: "
            + ", ".join(duplicate_ids)
        )
    available = sorted((*mods, *civilizations))
    if args.list:
        for name in available:
            print(name)
        return

    selected = args.mods or available
    unknown = sorted(set(selected) - set(available))
    if unknown:
        raise RuntimeError(f"unknown mod(s): {', '.join(unknown)}")
    if not selected:
        print("No packages found under mods/ or civilizations/.")
        return

    for name in selected:
        if name in mods:
            assemble_lua_mod(root, name)
        else:
            assemble_civilization(root, name)

    for name in selected:
        if name in mods:
            package_mod(root, name)
        else:
            package_civilization(root, name)
    print(f"Built {len(selected)} package(s): {', '.join(selected)}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, UnicodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
