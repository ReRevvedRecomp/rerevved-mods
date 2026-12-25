"""Focused custom civilization package checks."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from build_mods import (  # noqa: E402
    assemble_civilization,
    discover_civilizations,
    load_civilization_manifest,
    package_civilization,
    validate_civilization_definition,
    validate_civilization_tree,
)
from mod_content import build_fpk, encode_dds  # noqa: E402
from verify import verify_civilization_archive  # noqa: E402


def _mpeg_frame():
    # MPEG-1 Layer 3, 128 kbps at 44.1 kHz: 417 bytes per frame.
    return b"\xff\xfb\x90\x00" + bytes(417 - 4)


def _definition():
    cities = ",\n".join(f'    "City {index}"' for index in range(16))
    return (
        'civilization = "Example People"\n'
        'leader = "Example Leader"\n'
        'colour = "#123456"\n'
        f"cities = [\n{cities}\n]\n"
        'starting_bonus = "A Market."\n'
        'special_units = "Example Unit"\n'
        'leader_figure = "example_leader"\n\n'
        "[voice]\n"
        'stem = "examplevox"\n'
        'code = "EXAMPLE"\n'
        "entries = [1]\n\n"
        "[achievements]\n"
        'win = "achievement_win.dds"\n\n'
        "[era_bonuses]\n"
        'ancient = "Ancient"\n'
        'medieval = "Medieval"\n'
        'industrial = "Industrial"\n'
        'modern = "Modern"\n\n'
        "[unique_unit]\n"
        'base = "Riflemen"\n'
        'name = "Example Unit"\n'
        'army = "Example Army"\n'
    )


def write_civilization(root, package_id="example-civ"):
    package = root / "civilizations" / package_id
    package.mkdir(parents=True)
    (package / "mod.toml").write_text(
        """manifest_version = 2

[mod]
id = "example-civ"
name = "Example Civilization"
version = "1.0"

[content]
kind = "civilization"
definition = "civilization.toml"

[payload]
kind = "lua"
entry = "rules.lua"
api = "rerevved.rules"
api_version = 1
requires = ["civilization_terrain_yield"]
""".replace('id = "example-civ"', f'id = "{package_id}"'),
        encoding="ascii",
    )
    (package / "civilization.toml").write_text(_definition(), encoding="ascii")
    (package / "rules.lua").write_bytes(
        b"return { provider_id = 'example.civ', rules = {} }\n"
    )
    (package / "icon.dds").write_bytes(encode_dds(128, 128, bytes(128 * 128 * 4)))
    (package / "leader.dds").write_bytes(encode_dds(128, 128, bytes(128 * 128 * 4)))
    (package / "leader_large.dds").write_bytes(encode_dds(4, 348, bytes(4 * 348 * 4)))
    (package / "achievement_win.dds").write_bytes(
        encode_dds(128, 128, bytes(128 * 128 * 4))
    )
    (package / "music.mp3").write_bytes(_mpeg_frame())
    (package / "music_short.mp3").write_bytes(_mpeg_frame())
    (package / "voice").mkdir()
    (package / "voice/examplevox1.mp3").write_bytes(_mpeg_frame())
    (package / "content").mkdir()
    (package / "content/dlc.fpk").write_bytes(
        build_fpk([("example_leader.xml", b"xml")])
    )
    return package


class CivilizationPackagingTests(unittest.TestCase):
    def test_repository_canada_is_discovered(self):
        repository = Path(__file__).resolve().parents[1]
        self.assertEqual(
            discover_civilizations(repository / "civilizations"), ["canada"]
        )

    def test_assembly_and_archive_preserve_source_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = write_civilization(root)
            self.assertEqual(
                discover_civilizations(root / "civilizations"), ["example-civ"]
            )
            manifest = load_civilization_manifest(source / "mod.toml", "example-civ")
            assemble_civilization(root, "example-civ")
            runtime = root / "out/mods/example-civ"
            validate_civilization_tree(runtime, manifest, source_dir=source)
            for original in source.rglob("*"):
                if original.is_file():
                    relative = original.relative_to(source)
                    self.assertEqual(
                        (runtime / relative).read_bytes(), original.read_bytes()
                    )
            package_civilization(root, "example-civ")
            archive = root / "out/pkg/mods/example-civ.zip"
            verify_civilization_archive(archive, "example-civ", manifest, source)

    def test_assembled_archive_must_match_source_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = write_civilization(root)
            manifest = load_civilization_manifest(source / "mod.toml", "example-civ")
            assemble_civilization(root, "example-civ")
            archive = root / "out/mods/example-civ/content/dlc.fpk"
            data = bytearray(archive.read_bytes())
            data[-1] ^= 1
            archive.write_bytes(data)
            with self.assertRaisesRegex(RuntimeError, "differs from source"):
                validate_civilization_tree(
                    root / "out/mods/example-civ", manifest, source_dir=source
                )

    def test_content_definition_obeys_catalog_filename_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_civilization(Path(directory)) / "mod.toml"
            original = path.read_text()
            for name in ("canada.v1.toml", "Canada.toml", "c" * 59 + ".toml"):
                with self.subTest(name=name):
                    path.write_text(original.replace("civilization.toml", name))
                    with self.assertRaisesRegex(RuntimeError, "definition"):
                        load_civilization_manifest(path, "example-civ")

    def test_voice_directory_matches_archive(self):
        definition = _definition().replace("[voice]", '[voice]\ndirectory = "dialogue"')
        with self.assertRaisesRegex(RuntimeError, "voice.directory"):
            validate_civilization_definition(definition.encode("ascii"), "fixture")

    def test_voice_entries_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = write_civilization(root)
            (source / "voice/examplevox1.mp3").unlink()
            with self.assertRaisesRegex(RuntimeError, "lacks.*voice/examplevox1.mp3"):
                discover_civilizations(root / "civilizations")

    def test_voice_metadata_is_bounded(self):
        for replacement in (
            'code = "TOO_LONG_VOICE_CODE"',
            "entries = [0]",
            "entries = [10000]",
            "entries = [1, 1]",
            "entries = [" + ", ".join(str(index) for index in range(1, 22)) + "]",
        ):
            with self.subTest(replacement=replacement):
                definition = _definition().replace(
                    'code = "EXAMPLE"\nentries = [1]',
                    replacement,
                )
                with self.assertRaisesRegex(RuntimeError, "voice"):
                    validate_civilization_definition(
                        definition.encode("ascii"), "fixture"
                    )


if __name__ == "__main__":
    unittest.main()
