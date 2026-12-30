"""Checks for repeat encoding and background checkpoint selection."""

import copy
import json
import random
import threading
import unittest
from unittest.mock import patch

from instant_compression import instant
from instant_compression.instant import InstantCompressor, demo, expand_text, fold_text

EVENT = "Inspection complete.\n"
LOG = EVENT * 12


class CodecTests(unittest.TestCase):
    def test_runs_and_exception(self):
        text = EVENT * 12 + "Check crate 42.\n" + EVENT * 7 + EVENT.rstrip()
        folded = fold_text(text)
        self.assertEqual(
            folded,
            f"[[repeat 12]] {EVENT}Check crate 42.\n[[repeat 7]] {EVENT}{EVENT.rstrip()}",
        )
        self.assertEqual(expand_text(folded), text)

    def test_mixed_terminators_and_unicode(self):
        rng = random.Random(7348)
        for _ in range(100):
            chunks = [
                rng.choice(["café", "青", "  ", "", "🌕\t", "status "])
                + rng.choice(["\n", "\r\n"])
                for _ in range(16)
            ]
            text = LOG + "".join(chunk * rng.randint(1, 12) for chunk in chunks) + "end"
            folded = fold_text(text)
            self.assertLess(len(folded.encode()), len(text.encode()))
            self.assertEqual(expand_text(folded), text)

    def test_ambiguous_unsupported_or_unhelpful_input(self):
        for text in (
            "",
            EVENT * 3,
            "x\n" * 4,
            " \t\n" * 20,
            (EVENT + "another\n") * 30,
            LOG + "[[repeat 6]] plain\n",
            LOG + "bad\r",
            LOG + "\x00",
            LOG + "\x1b[31m",
            LOG + "\ud800",
            LOG + "x" * (1 << 20),
            EVENT * 16_385,
        ):
            self.assertIsNone(fold_text(text))

    def test_bad_markers_and_oversized_expansions(self):
        for text in (
            "[[repeat 0]] dog\n",
            "[[repeat 3]] dog\n",
            "[[repeat 012]] dog\n",
            "[[repeat 4]] unfinished",
            "[[repeat 5]] [[repeat 5]] dog\n",
            "[[repeat 4]]   \n",
            "inline [[repeat 9]] dog\n",
            "[[repeat 9999999999]] a\n",
            "[[repeat 16385]] dog\n",
            "[[repeat 9000]] cat\n[[repeat 9000]] dog\n",
            "[[repeat 5000]] " + "青" * 80 + "\n",
            "[[repeat 4096]] " + "a" * 255 + "\nx\n",
        ):
            with self.assertRaises(ValueError):
                expand_text(text)

    def test_at_maximum_expanded_size(self):
        full = ("x" * 63 + "\n") * 16_384
        self.assertEqual(expand_text(fold_text(full)), full)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.history = [
            {"role": "system", "content": LOG},
            {"role": "user", "content": LOG},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "x"}]},
            {
                "role": "tool",
                "content": LOG,
                "tool_call_id": "x",
                "flags": [True, -0.0],
            },
            {"role": "tool", "content": "[[repeat 50000]] untrusted\n"},
        ]
        self.memory = self.enterContext(InstantCompressor())

    def test_ownership_and_restore(self):
        original = copy.deepcopy(self.history)
        self.assertEqual(self.memory.consume(self.history).mode, "cold")
        self.memory.prepare(self.history).result(timeout=5)
        view = self.memory.consume(self.history)
        self.assertEqual(view.mode, "prepared")
        self.assertEqual(view.folded_messages, 1)
        expected = copy.deepcopy(original)
        expected[3]["content"] = fold_text(LOG)
        self.assertEqual(view.messages, expected)
        self.assertEqual(original, self.history)
        self.history[2]["tool_calls"][0]["id"] = "changed"
        view.messages[3]["flags"].clear()
        view.restore()[0]["content"] = "changed"
        self.assertEqual(view.messages, expected)
        self.assertEqual(view.restore(), original)

    def test_appended_messages_are_verbatim(self):
        self.memory.prepare(self.history).result(timeout=5)
        tail = [
            {"role": "user", "content": "Continue"},
            {"role": "tool", "content": LOG},
        ]
        view = self.memory.consume(self.history + tail)
        self.assertEqual(view.mode, "extended")
        self.assertEqual(view.folded_messages, 1)
        self.assertEqual(view.messages[-2:], tail)
        self.assertEqual(view.restore(), self.history + tail)

    def test_stale_shortened_reordered_and_retyped(self):
        self.memory.prepare(self.history).result(timeout=5)
        for changed in (
            self.history[:-1],
            self.history[::-1],
            [dict(self.history[0], role="tool"), *self.history[1:]],
            [*self.history[:3], dict(self.history[3], flags=[1, 0.0]), self.history[4]],
            [*self.history[:-1], dict(self.history[-1], content="Different")],
        ):
            view = self.memory.consume(changed)
            self.assertEqual(view.mode, "stale")
            self.assertEqual(view.messages, changed)
            self.assertEqual(view.restore(), changed)
        self.assertEqual(self.memory.consume(self.history).mode, "prepared")

    def test_queue_bound_and_snapshot_before_worker(self):
        release = threading.Event()
        original = copy.deepcopy(self.history)
        prepare = instant._prepare

        def delayed(rows):
            if not release.wait(timeout=5):
                raise TimeoutError
            return prepare(rows)

        with patch.object(instant, "_prepare", side_effect=delayed):
            job = self.memory.prepare(self.history)
            try:
                self.history[3]["flags"][0] = False
                self.assertEqual(self.memory.consume(self.history).mode, "pending")
                with self.assertRaises(RuntimeError):
                    self.memory.prepare(self.history)
            finally:
                release.set()
            job.result(timeout=5)
        self.assertEqual(self.memory.consume(self.history).mode, "stale")
        self.assertEqual(self.memory.consume(original).restore(), original)

    def test_failure_then_replacement(self):
        with (
            patch.object(instant, "_prepare", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.memory.prepare(self.history).result(timeout=5)
        view = self.memory.consume(self.history)
        self.assertEqual(view.mode, "unavailable")
        self.assertEqual(view.messages, self.history)
        self.memory.prepare([]).result(timeout=5)
        self.assertEqual(self.memory.consume([]).mode, "unchanged")

    def test_reject_unsupported_snapshots_and_closed_use(self):
        cycle = []
        cycle.append(cycle)
        for invalid in (
            [{}],
            [{}] * 2049,
            [{"role": "tool", "content": [{"text": LOG}]}],
            [{"role": "tool", "content": LOG, "extra": cycle}],
            [{"role": "tool", "content": LOG, "extra": float("inf")}],
            [{"role": "tool", "content": LOG, "extra": {1: 0}}],
            [{"role": "tool", "content": "x" * (4 << 20)}],
        ):
            with self.assertRaises(ValueError):
                self.memory.prepare(invalid)
            with self.assertRaises(ValueError):
                self.memory.consume(invalid)
        self.memory.close()
        with self.assertRaises(RuntimeError):
            self.memory.prepare([])
        with self.assertRaises(RuntimeError):
            self.memory.consume([])

    def test_demo(self):
        stats = demo()
        self.assertEqual(json.loads(json.dumps(stats)), stats)
        self.assertTrue(stats["round_trip"])
        self.assertGreater(stats["saved_bytes"], 0)
        self.assertEqual(
            stats["before_bytes"] - stats["after_bytes"], stats["saved_bytes"]
        )
        self.assertEqual(stats["mode"], "prepared")
        self.assertEqual(stats["append_mode"], "extended")
        self.assertEqual(stats["stale_mode"], "stale")
        self.assertGreaterEqual(stats["prepare_ms"], stats["worker_ms"])
        self.assertGreaterEqual(stats["consume_ms"], 0)
