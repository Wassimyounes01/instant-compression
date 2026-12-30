"""The portable file format must work outside any agent host."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from instant_compression.__main__ import main
from instant_compression.archive import LIMIT, pack, unpack

EVENT = b"Inspection complete. No change to the manifest.\n"
SAMPLE = EVENT * 240 + b"Crate 42 needs a label.\n" + EVENT * 200


def invoke(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = main(list(map(str, args)))
    return status, out.getvalue(), err.getvalue()


class PortableTests(unittest.TestCase):
    def test_browser_sample(self):
        record = pack(SAMPLE)
        self.assertEqual((len(SAMPLE), len(record)), (21144, 229))
        head, body = record.split(b"\n", 1)
        self.assertEqual(head, b"ICLOG/1 21144 " + sha256(SAMPLE).hexdigest().encode())
        self.assertEqual(
            body,
            b"[[repeat 240]] "
            + EVENT
            + b"Crate 42 needs a label.\n[[repeat 200]] "
            + EVENT,
        )
        self.assertEqual(unpack(record), SAMPLE)

    def test_mixed_unicode_and_line_endings(self):
        original = (
            "\ufeffHeader\r\n" + "Blue ☃ \t café\n" * 321 + "青\r\n" * 91 + "last"
        ).encode()
        self.assertEqual(unpack(pack(original)), original)

    def test_bounds_and_unsuitable_files(self):
        maximum = (b"A" * 255 + b"\n") * (LIMIT // 256)
        self.assertEqual(unpack(pack(maximum)), maximum)
        for source in (
            b"",
            b"\xff" + SAMPLE,
            b"no repetition\n",
            b"hello\n" * 4,
            b"ICLOG/1 bogus\n" + SAMPLE,
            b"[[repeat 9]] fake\n" + SAMPLE,
            SAMPLE + b"\0",
            maximum + b"x",
            b"event\n" * 16385,
        ):
            with self.assertRaises(ValueError):
                pack(source)

    def test_tampering_and_oversize(self):
        valid = pack(SAMPLE)
        for candidate in (
            valid[1:],
            valid[:-1],
            valid.replace(b"42", b"43"),
            valid.replace(b"21144", b"21143"),
            valid.replace(b"240", b"99999"),
            b"x" * (LIMIT + 1),
            valid.replace(b"[[repeat 240]]", b"[[repeat 02]]"),
        ):
            with self.assertRaises(ValueError):
                unpack(candidate)

    def test_noncanonical_record(self):
        original = EVENT * 40
        header = pack(original).split(b"\n", 1)[0]
        split_record = header + b"\n" + (b"[[repeat 20]] " + EVENT) * 2
        with self.assertRaises(ValueError):
            unpack(split_record)

    def test_cli_roundtrip_and_existing_destination(self):
        with TemporaryDirectory() as tmp:
            source, packed, restored = [
                Path(tmp) / file
                for file in ("input.log", "packed.iclog", "restored.log")
            ]
            source.write_bytes(SAMPLE)
            code, output, _ = invoke("pack", source, packed)
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(output)["verified"])
            self.assertEqual(invoke("pack", source, source)[0], 2)
            self.assertEqual(invoke("unpack", packed, restored)[0], 0)
            self.assertEqual(restored.read_bytes(), SAMPLE)
            self.assertEqual(invoke("unpack", packed, source)[0], 2)
            self.assertEqual(source.read_bytes(), SAMPLE)

    def test_cli_bad_file_no_output(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "bad.iclog"
            source.write_bytes(pack(SAMPLE)[:-2])
            target = Path(tmp) / "out.log"
            self.assertEqual(invoke("unpack", source, target)[0], 2)
            self.assertFalse(target.exists())
            self.assertEqual(invoke("pack", target, source)[0], 2)
            self.assertEqual(invoke("pack", tmp, target)[0], 2)
            self.assertFalse(target.exists())

    def test_repeated_demo(self):
        code, out, _ = invoke("demo", "--runs", "3")
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((report["before_bytes"], report["after_bytes"]), (21636, 204))
        self.assertTrue(report["round_trip"])
        self.assertIn("consume_ms_p95", report)
        for bad in (0, 101):
            self.assertEqual(invoke("demo", "--runs", str(bad))[0], 2)
