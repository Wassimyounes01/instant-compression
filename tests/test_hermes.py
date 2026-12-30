"""Synthetic numbered log reads and isolated homes. No running host is required."""

import importlib.util
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import Mock, patch

from instant_compression.hermes import expand_record, register, transform
from instant_compression.profile import initialize

_FLAGS = ("truncated", "is_binary", "is_image", "not_found")
_TRACKING = "tools.builtin.files.tracking"
_CHECK = "Label checked | destination confirmed."
_LINES = [_CHECK] * 20 + ["  Crate 42 | café\t ", ""] + [_CHECK] * 10


def record(lines):
    return {
        "content": "\n".join(f"{n}|{body}" for n, body in enumerate(lines, 1)),
        "total_lines": len(lines),
        "file_size": len(("\n".join(lines) + "\n").encode()),
        **dict.fromkeys(_FLAGS, False),
    }


def read(**changes):
    return {
        "tool_name": "read_file",
        "args": {"path": "inspection.log"},
        "status": "ok",
        "result": json.dumps(record(_LINES), ensure_ascii=False),
        **changes,
    }


class NumberedLogTests(unittest.TestCase):
    def test_exact_decoded_record_and_visible_exception(self):
        event = read(args={"path": "inspection.LOG", "offset": 1, "limit": 2000})
        packed = transform(**event)
        self.assertLess(len(packed.encode()), len(event["result"].encode()))
        self.assertEqual(
            json.loads(packed)["content"],
            f"1-20|{_CHECK}\n21|  Crate 42 | café\t \n22|\n23-32|{_CHECK}",
        )
        self.assertEqual(expand_record(packed), record(_LINES))
        self.assertIsNone(transform(**read(result=packed)))

    def test_maximum_complete_read(self):
        source = record([_CHECK] * 2000)
        packed = transform(**read(result=json.dumps(source)))
        self.assertEqual(expand_record(packed), source)

    def test_ineligible_tools_and_partial_reads_pass_through(self):
        for changes in (
            {"tool_name": "search"},
            {"status": "error"},
            {"status": None},
            {"error_message": "interrupted"},
            {"error_type": "timeout"},
            {"args": None},
            {"args": {}},
            {"args": {"path": "inspection.log.txt"}},
            {"args": {"path": "inspection.log", "offset": 2}},
            {"args": {"path": "inspection.log", "offset": True}},
            {"args": {"path": "inspection.log", "limit": 20}},
            {"args": {"path": "inspection.log", "limit": 2000.0}},
            {"args": {"path": "inspection.log", "unknown": None}},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(transform(**read(**changes)))

    def test_metadata_is_strict(self):
        source = record(_LINES)
        invalid = [
            {**source, field: value} for field in _FLAGS for value in (True, 0, None)
        ]
        invalid.extend(
            {k: v for k, v in source.items() if k != field} for field in source
        )
        invalid.extend(
            dict(source, **changes)
            for changes in (
                {"file_size": True},
                {"file_size": 0},
                {"file_size": 1},
                {"file_size": (1 << 20) + 1},
                {"total_lines": 2001},
                {"total_lines": False},
                {"total_lines": 32.0},
                {"total_lines": 31},
                {"unknown": "field"},
                {"content": []},
            )
        )
        for info in invalid:
            with self.subTest(fields=info.keys()):
                self.assertIsNone(transform(**read(result=json.dumps(info))))

    def test_malformed_raw_or_ambiguous_log_passes_through(self):
        raw = read()["result"]
        for value in (
            None,
            {},
            "[]",
            "{",
            '{"truncated":false,' + raw[1:],
            raw + " " * (1 << 20),
            raw.replace("1|Label", "01|Label", 1),
            raw.replace("2|Label", "3|Label", 1),
            raw.replace("1|Label", "1Label", 1),
            raw.replace("Crate", r"\rCrate"),
            raw.replace("Crate", r"\u0000Crate"),
            json.dumps(record([*_LINES, "[[repeat 8]] Crate"])),
            json.dumps(record(["checked"] * 4)),
            json.dumps(record(["a", "b"] * 20)),
        ):
            self.assertIsNone(transform(**read(result=value)))

    def test_ranges_are_contiguous_complete_and_bounded(self):
        packed = json.loads(transform(**read()))
        for content in (
            "1-33|past the end",
            "1-31|missing",
            "2-32|start",
            "1-10|a\n12-32|gap",
            "1-10|a\n10-32|overlap",
            "1-10|a\n11-9|backwards",
            "01-32|leading zero",
            "1-32",
            "1-32|a\n",
            "1-9000000000|oversize",
            "1-32|" + "青" * 11_000,
        ):
            with self.assertRaises(ValueError):
                expand_record(
                    json.dumps(dict(packed, content=content), ensure_ascii=False)
                )
        for changes in (
            {"line_runs": "new format"},
            {"truncated": True},
            {"total_lines": 0},
            {"file_size": 1},
        ):
            with self.assertRaises(ValueError):
                expand_record(json.dumps(dict(packed, **changes)))

    def test_expansion_budget_includes_numbered_prefixes_and_separators(self):
        packed = json.loads(transform(**read()))
        # The source fits in 1 MiB. Adding 2,000 line numbers would exceed it.
        packed.update(
            total_lines=2000, file_size=2000 * 523, content="1-2000|" + "x" * 522
        )
        with self.assertRaises(ValueError):
            expand_record(json.dumps(packed))

    def test_host_tracking_must_confirm_interactive_read(self):
        ctx = Mock()
        register(ctx)
        ctx.register_hook.assert_called_once()
        name, callback = ctx.register_hook.call_args.args
        self.assertEqual(name, "transform_tool_result")
        tracking = ModuleType(_TRACKING)
        tracking.is_programmatic_read = Mock(return_value=False)
        with patch.dict(sys.modules, {_TRACKING: tracking}):
            self.assertEqual(expand_record(callback(**read())), record(_LINES))
            tracking.is_programmatic_read.return_value = True
            self.assertIsNone(callback(**read()))
            tracking.is_programmatic_read.side_effect = RuntimeError
            self.assertIsNone(callback(**read()))
        with patch.dict(sys.modules, {_TRACKING: None}):
            self.assertIsNone(callback(**read()))


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())) / "isolated"

    def test_local_profile_and_standalone_plugin(self):
        report = initialize(self.home, "inspection-model", port=9137)
        self.assertTrue(report["created"])
        self.assertFalse(report["started"])
        files = sorted(
            path.relative_to(self.home).as_posix()
            for path in self.home.rglob("*")
            if path.is_file()
        )
        self.assertEqual(files, report["files"])
        config = json.loads((self.home / "config.yaml").read_text(encoding="utf-8"))
        model = config["model"]
        self.assertEqual(model["base_url"], "http://127.0.0.1:9137/v1")
        self.assertEqual(model["default"], "inspection-model")
        self.assertEqual(config["context"]["engine"], "compressor")
        self.assertEqual(config["fallback_providers"], [])
        aux = config["auxiliary"]["compression"]
        self.assertEqual(aux["base_url"], model["base_url"])
        self.assertEqual(aux["model"], model["default"])
        self.assertEqual(aux["fallback_chain"], [])
        self.assertTrue(config["compression"]["prepare_ahead"])
        self.assertIn("instant-logs", config["plugins"]["enabled"])

        plugin = self.home / "plugins" / "instant-logs"
        self.assertIn(
            "instant-logs", (plugin / "plugin.yaml").read_text(encoding="utf-8")
        )
        spec = importlib.util.spec_from_file_location(
            "synthetic_plugin", plugin / "__init__.py"
        )
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: module}):
            spec.loader.exec_module(module)
            ctx = Mock()
            module.register(ctx)
            ctx.register_hook.assert_called_once()
            hook = sys.modules[spec.name + ".hermes"]
            self.assertEqual(
                hook.expand_record(hook.transform(**read())), record(_LINES)
            )

    def test_plugin_sources_load_from_a_zipapp(self):
        package = Path(__file__).resolve().parents[1] / "instant_compression"
        archive = self.home.parent / "isolated.pyz"
        with zipfile.ZipFile(archive, "w") as app:
            app.writestr(
                "__main__.py",
                "from instant_compression.profile import initialize\n"
                "initialize('isolated', 'test-model')\n",
            )
            app.writestr("instant_compression/__init__.py", "")
            for name in ("profile.py", "instant.py", "hermes.py"):
                app.write(package / name, "instant_compression/" + name)
        subprocess.run(
            [sys.executable, "-I", "-B", archive.name],
            check=True,
            cwd=archive.parent,
            timeout=15,
        )
        for name in ("instant.py", "hermes.py"):
            resource = self.home / "plugins" / "instant-logs" / name
            self.assertEqual(
                resource.read_text(encoding="utf-8"),
                (package / name).read_text(encoding="utf-8"),
            )

    def test_never_overwrite_existing_home(self):
        self.home.mkdir()
        with self.assertRaises(FileExistsError):
            initialize(self.home, "model")
        existing = self.home / "config.yaml"
        existing.write_bytes(b"preserve this profile\n")
        with self.assertRaises(FileExistsError):
            initialize(self.home, "another", port=8081)
        self.assertEqual(list(self.home.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"preserve this profile\n")

    def test_invalid_settings_leave_no_files(self):
        for worker, port in (
            ("model", 0),
            ("model", True),
            ("model", 65536),
            ("model", "8080"),
            ("", 8080),
            ("model\nother", 8080),
            ("x" * 129, 8080),
            (None, 8080),
        ):
            with self.subTest(worker=worker, port=port), self.assertRaises(ValueError):
                initialize(self.home, worker, port)
            self.assertFalse(self.home.exists())
