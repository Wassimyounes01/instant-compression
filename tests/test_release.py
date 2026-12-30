"""Validate the portable downloads without requiring a Git checkout."""

import contextlib
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "build_release", ROOT / "tools/build_release.py"
)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class ReleaseTests(unittest.TestCase):
    def test_reproducible_downloads_and_independent_cli(self):
        names = builder.MODULES | {"pyproject.toml", builder.HTML}
        source = {name: (ROOT / name).read_bytes() for name in names}
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            out = Path(tmp)
            with patch.object(builder, "snapshot", return_value=source):
                builder.build(out)
            sums = (out / "SHA256SUMS.txt").read_bytes()
            reordered = dict(reversed(list(source.items())))
            with patch.object(builder, "snapshot", return_value=reordered):
                builder.build(out)
            self.assertEqual((out / "SHA256SUMS.txt").read_bytes(), sums)
            for line in sums.decode().splitlines():
                digest, filename = line.split("  ")
                self.assertEqual(
                    hashlib.sha256((out / filename).read_bytes()).hexdigest(), digest
                )
            self.assertEqual((out / builder.HTML).read_bytes(), source[builder.HTML])

            with zipfile.ZipFile(out / f"{builder.PREFIX}.zip") as archive:
                self.assertEqual(
                    {name: archive.read(name) for name in archive.namelist()},
                    {f"{builder.PREFIX}/{name}": data for name, data in source.items()},
                )
            app = out / "instant-compression.pyz"
            with zipfile.ZipFile(app) as archive:
                self.assertEqual(
                    set(archive.namelist()), builder.MODULES | {"__main__.py"}
                )
                for member in archive.infolist():
                    self.assertFalse(member.extra or member.comment)
                    self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
            result = subprocess.check_output(
                [sys.executable, "-I", "-B", str(app), "demo"], cwd=out
            )
            self.assertTrue(json.loads(result)["round_trip"])

    def test_mismatched_wheel_does_not_get_a_checksum(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            with zipfile.ZipFile(out / builder.WHEEL, "w") as wheel:
                wheel.writestr("instant_compression/__init__.py", "stale")
            source = dict.fromkeys(builder.MODULES | {builder.HTML}, b"sample")
            with (
                patch.object(builder, "snapshot", return_value=source),
                self.assertRaisesRegex(ValueError, "Wheel package differs"),
            ):
                builder.build(out)
            self.assertFalse((out / "SHA256SUMS.txt").exists())
