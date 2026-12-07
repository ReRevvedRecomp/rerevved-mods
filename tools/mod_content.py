"""Build and check a Lua mod's content/dlc.fpk from PNG sources.

Sources live in mods/<id>/content/ as 8-bit RGBA PNG files. Each becomes a
32-bit BGRA DDS texture, and the textures are packed into one FPK version 6
archive that the title registers at startup.
"""

import os
import re
import struct
import zlib
from pathlib import Path

CONTENT_DIRECTORY = "content"
ARCHIVE_NAME = "dlc.fpk"
SOURCE_NAME_RE = re.compile(r"^[a-z0-9_]+\.png$")
UPGRADE_PREFIX = "upgrade_"
UPGRADE_SIZE = 128
MAX_TEXTURE_SIZE = 1024
# The title refuses a larger mod archive.
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
# The title registers the archive as content name rr_mod_<id>, at most 42 characters.
MAX_CONTENT_PACKAGE_ID = 35
PACKAGE_KEY_RE = re.compile(r"^[a-z0-9_]{1,23}$")
NATIVE_ICON_TOKENS = frozenset(
    {
        "blitz",
        "infiltration",
        "guerilla",
        "loyalty",
        "engineer",
        "leadership",
        "march",
        "medic",
        "scout",
    }
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
FPK_VERSION = 6
FPK_MAGIC = b"FPK_"
FPK_HEADER_SIZE = 14
SCENARIO_DATA_RE = re.compile(r"^dlcscenariodata[0-9]+\.xml$", re.IGNORECASE)

DDS_MAGIC = b"DDS "
DDS_HEADER_SIZE = 124
# The retail icon flags. With the pitch bit 0x8 set the game reads the size field as a row pitch.
DDS_FLAGS = 0x00081007
DDS_PIXEL_FORMAT_FLAGS = 0x41
DDS_CAPS = 0x1000


def _decode_png_header(data, source):
    if not data.startswith(PNG_SIGNATURE):
        raise RuntimeError(f"{source}: not a PNG file")
    position = len(PNG_SIGNATURE)
    chunks = []
    while position < len(data):
        if position + 12 > len(data):
            raise RuntimeError(f"{source}: truncated PNG chunk")
        (length,) = struct.unpack_from(">I", data, position)
        kind = data[position + 4 : position + 8]
        body = data[position + 8 : position + 8 + length]
        end = position + 12 + length
        if end > len(data):
            raise RuntimeError(f"{source}: truncated PNG chunk")
        (crc,) = struct.unpack_from(">I", data, end - 4)
        if zlib.crc32(kind + body) != crc:
            raise RuntimeError(f"{source}: PNG chunk checksum mismatch")
        chunks.append((kind, body))
        position = end
        if kind == b"IEND":
            break
    if not chunks or chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13:
        raise RuntimeError(f"{source}: PNG must start with an IHDR chunk")
    if chunks[-1][0] != b"IEND" or position != len(data):
        raise RuntimeError(f"{source}: PNG must end with IEND and no trailing data")
    return chunks


def _unfilter(raw, width, height, source):
    stride = width * 4
    rows = bytearray()
    previous = bytes(stride)
    position = 0
    for _ in range(height):
        method = raw[position]
        line = bytearray(raw[position + 1 : position + 1 + stride])
        position += 1 + stride
        if method == 0:
            pass
        elif method == 1:
            for index in range(4, stride):
                line[index] = (line[index] + line[index - 4]) & 0xFF
        elif method == 2:
            for index in range(stride):
                line[index] = (line[index] + previous[index]) & 0xFF
        elif method == 3:
            for index in range(stride):
                left = line[index - 4] if index >= 4 else 0
                line[index] = (line[index] + ((left + previous[index]) >> 1)) & 0xFF
        elif method == 4:
            for index in range(stride):
                left = line[index - 4] if index >= 4 else 0
                up = previous[index]
                corner = previous[index - 4] if index >= 4 else 0
                estimate = left + up - corner
                distance_left = abs(estimate - left)
                distance_up = abs(estimate - up)
                distance_corner = abs(estimate - corner)
                if distance_left <= distance_up and distance_left <= distance_corner:
                    predictor = left
                elif distance_up <= distance_corner:
                    predictor = up
                else:
                    predictor = corner
                line[index] = (line[index] + predictor) & 0xFF
        else:
            raise RuntimeError(f"{source}: unknown PNG filter type {method}")
        rows += line
        previous = bytes(line)
    return bytes(rows)


def decode_png(data, source, *, name=None):
    """Return (width, height, rgba bytes) for an 8-bit RGBA non-interlaced PNG.

    The size limits depend on the file name: upgrade icons are exactly 128 x
    128, other textures are powers of two up to 1024.
    """
    chunks = _decode_png_header(data, source)
    width, height, depth, color, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", chunks[0][1]
    )
    if (depth, color) != (8, 6):
        raise RuntimeError(f"{source}: PNG must be 8-bit RGBA (color type 6)")
    if compression != 0 or filtering != 0:
        raise RuntimeError(f"{source}: unsupported PNG compression or filter method")
    if interlace != 0:
        raise RuntimeError(f"{source}: interlaced PNG is not supported")
    name = name if name is not None else Path(str(source)).name
    if name.startswith(UPGRADE_PREFIX):
        if (width, height) != (UPGRADE_SIZE, UPGRADE_SIZE):
            raise RuntimeError(
                f"{source}: upgrade icon must be {UPGRADE_SIZE} x {UPGRADE_SIZE}, "
                f"found {width} x {height}"
            )
    else:
        for value in (width, height):
            if not 0 < value <= MAX_TEXTURE_SIZE or value & (value - 1):
                raise RuntimeError(
                    f"{source}: width and height must be powers of two up to "
                    f"{MAX_TEXTURE_SIZE}, found {width} x {height}"
                )
    compressed = b"".join(body for kind, body in chunks if kind == b"IDAT")
    expected = height * (1 + width * 4)
    inflater = zlib.decompressobj()
    try:
        raw = inflater.decompress(compressed, expected + 1)
    except zlib.error as error:
        raise RuntimeError(f"{source}: invalid PNG image data: {error}") from error
    if len(raw) != expected or not inflater.eof or inflater.unused_data:
        raise RuntimeError(f"{source}: PNG image data has the wrong length")
    return width, height, _unfilter(raw, width, height, source)


def encode_dds(width, height, rgba):
    """Return a 32-bit BGRA DDS texture without mipmaps."""
    bgra = bytearray(len(rgba))
    bgra[0::4] = rgba[2::4]
    bgra[1::4] = rgba[1::4]
    bgra[2::4] = rgba[0::4]
    bgra[3::4] = rgba[3::4]
    header = struct.pack(
        "<4s7I11I8I5I",
        DDS_MAGIC,
        DDS_HEADER_SIZE,
        DDS_FLAGS,
        height,
        width,
        width * height * 4,
        0,
        0,
        *([0] * 11),
        32,
        DDS_PIXEL_FORMAT_FLAGS,
        0,
        32,
        0x00FF0000,
        0x0000FF00,
        0x000000FF,
        0xFF000000,
        DDS_CAPS,
        0,
        0,
        0,
        0,
    )
    return header + bytes(bgra)


def _check_entry_name(name, source):
    if (
        not name
        or not name.isascii()
        or any(not 0x21 <= ord(char) <= 0x7E or char in "/\\" for char in name)
    ):
        raise RuntimeError(f"{source}: invalid archive entry name {name!r}")
    if SCENARIO_DATA_RE.fullmatch(name):
        raise RuntimeError(f"{source}: reserved archive entry name {name!r}")


def build_fpk(entries, source="archive"):
    """Pack (name, payload) pairs, in the given order, as FPK version 6."""
    if not entries:
        raise RuntimeError(f"{source}: archive must not be empty")
    seen = set()
    for name, _ in entries:
        _check_entry_name(name, source)
        if name.lower() in seen:
            raise RuntimeError(f"{source}: duplicate archive entry name {name!r}")
        seen.add(name.lower())
    table = bytearray()
    records = sum(20 + (len(name) + 3) // 4 * 4 for name, _ in entries)
    offset = FPK_HEADER_SIZE + records
    for name, payload in entries:
        encoded = name.encode("ascii")
        padded = encoded.ljust((len(encoded) + 3) // 4 * 4, b"\0")
        table += struct.pack("<I", len(encoded)) + padded
        table += struct.pack("<IIII", 0, 0, len(payload), offset)
        offset += len(payload)
    header = struct.pack("<I4s2xI", FPK_VERSION, FPK_MAGIC, len(entries))
    return header + bytes(table) + b"".join(payload for _, payload in entries)


def parse_fpk(data, source="archive"):
    """Return the (name, payload) pairs of a strict FPK version 6 archive."""
    if len(data) < FPK_HEADER_SIZE:
        raise RuntimeError(f"{source}: archive is too short")
    version, magic, zeros, count = struct.unpack_from("<I4s2sI", data)
    if version != FPK_VERSION or magic != FPK_MAGIC or zeros != b"\0\0":
        raise RuntimeError(f"{source}: not an FPK version {FPK_VERSION} archive")
    if count == 0:
        raise RuntimeError(f"{source}: archive must not be empty")
    position = FPK_HEADER_SIZE
    records = []
    for _ in range(count):
        if position + 4 > len(data):
            raise RuntimeError(f"{source}: truncated archive table")
        (length,) = struct.unpack_from("<I", data, position)
        padded = (length + 3) // 4 * 4
        end = position + 20 + padded
        if length == 0 or end > len(data):
            raise RuntimeError(f"{source}: truncated or invalid archive table")
        raw = data[position + 4 : position + 4 + padded]
        if any(raw[length:]):
            raise RuntimeError(f"{source}: nonzero entry name padding")
        try:
            name = raw[:length].decode("ascii")
        except UnicodeDecodeError as error:
            raise RuntimeError(f"{source}: entry name is not ASCII") from error
        _check_entry_name(name, source)
        reserved_a, reserved_b, size, payload_offset = struct.unpack_from(
            "<IIII", data, position + 4 + padded
        )
        if reserved_a or reserved_b:
            raise RuntimeError(f"{source}: nonzero reserved record words")
        records.append((name, size, payload_offset))
        position = end
    seen = set()
    entries = []
    for name, size, payload_offset in records:
        if name.lower() in seen:
            raise RuntimeError(f"{source}: duplicate archive entry name {name!r}")
        seen.add(name.lower())
        if payload_offset != position:
            raise RuntimeError(f"{source}: payload of {name!r} is not contiguous")
        position += size
        if position > len(data):
            raise RuntimeError(f"{source}: payload of {name!r} is truncated")
        entries.append((name, data[payload_offset:position]))
    if position != len(data):
        raise RuntimeError(f"{source}: trailing bytes after the last payload")
    return entries


def list_sources(content_dir):
    """Return the PNG source paths of a content directory, sorted by name."""
    sources = []
    for entry in sorted(os.scandir(content_dir), key=lambda item: item.name):
        path = Path(entry.path)
        if not entry.is_file(follow_symlinks=False):
            raise RuntimeError(f"content must hold only PNG files: {path}")
        if not SOURCE_NAME_RE.fullmatch(entry.name):
            raise RuntimeError(
                f"content file must be a lowercase [a-z0-9_] name ending in .png: "
                f"{path}"
            )
        sources.append(path)
    if not sources:
        raise RuntimeError(f"content directory has no PNG files: {content_dir}")
    return sources


def check_package_id(package_id):
    """Require an ID short enough for the title to register the archive."""
    if len(package_id) > MAX_CONTENT_PACKAGE_ID:
        raise RuntimeError(
            f"mod {package_id!r} has content but its ID is {len(package_id)} "
            f"characters; the limit is {MAX_CONTENT_PACKAGE_ID}"
        )


def build_archive(content_dir):
    """Convert each PNG under content_dir to DDS and pack them sorted by name."""
    entries = []
    for path in list_sources(content_dir):
        width, height, rgba = decode_png(path.read_bytes(), path, name=path.name)
        entries.append((path.stem + ".dds", encode_dds(width, height, rgba)))
    data = build_fpk(sorted(entries), content_dir)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise RuntimeError(
            f"{content_dir}: archive of {len(data)} bytes exceeds "
            f"{MAX_ARCHIVE_BYTES} bytes"
        )
    return data


def check_archive(data, content_dir, source):
    """Require data to be a valid archive equal to the one built from sources."""
    parse_fpk(data, source)
    if data != build_archive(content_dir):
        raise RuntimeError(f"{source}: archive differs from the content sources")


def check_icon_keys(content_dir, lua_source, source):
    """Require each upgrade_<key>.png to name a valid key the Lua entry uses."""
    for path in list_sources(content_dir):
        if not path.name.startswith(UPGRADE_PREFIX):
            continue
        key = path.stem[len(UPGRADE_PREFIX) :]
        if not PACKAGE_KEY_RE.fullmatch(key):
            raise RuntimeError(f"{path}: icon key {key!r} is not a valid package key")
        if key in NATIVE_ICON_TOKENS:
            raise RuntimeError(f"{path}: icon key {key!r} is a native icon token")
        quoted = (f"'{key}'".encode("ascii"), f'"{key}"'.encode("ascii"))
        if not any(token in lua_source for token in quoted):
            raise RuntimeError(f"{path}: icon key {key!r} is not used in {source}")
