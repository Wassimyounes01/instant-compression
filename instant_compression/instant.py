"""Background preparation of reversible tool-output views for a local conversation."""

from __future__ import annotations

import json
import math
import re
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from itertools import groupby
from threading import Lock
from time import perf_counter_ns
from typing import Any, Self

_MAX_LOG = 1 << 20
_MAX_LINES = 16_384
_MAX_ROWS = 2_048
_MAX_HISTORY = 4 << 20
_MIN_RUN = 4
_MARKER = "[[repeat"
_RUN = re.compile(r"\[\[repeat ([1-9][0-9]{0,4})\]\] ([^\r\n]+\r?\n)")
_UNSAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]|\r(?!\n)")


def _plain(text: str) -> bool:
    if type(text) is not str or len(text) > _MAX_LOG or _UNSAFE.search(text):
        return False
    try:
        return (
            len(text.encode("utf-8")) <= _MAX_LOG
            and text.count("\n") + int(bool(text) and not text.endswith("\n"))
            <= _MAX_LINES
        )
    except UnicodeError:
        return False


def expand_text(folded: str) -> str:
    """Restore this module's output. Bound decoded size before allocating a run."""
    if not _plain(folded):
        raise ValueError("Unsupported or oversized log")
    result = []
    byte_count = line_count = 0
    for line in folded.splitlines(keepends=True):
        count = 1
        if _MARKER in line:
            match = _RUN.fullmatch(line)
            if not match:
                raise ValueError("Malformed repeat marker")
            count, line = int(match[1]), match[2]
            if count < _MIN_RUN or _MARKER in line or not line.strip():
                raise ValueError("Invalid repeat run")
        byte_count += len(line.encode("utf-8")) * count
        line_count += count
        if byte_count > _MAX_LOG or line_count > _MAX_LINES:
            raise ValueError("Expansion exceeds log limit")
        result.append(line * count)
    return "".join(result)


def fold_text(text: str) -> str | None:
    """Return a shorter, verified representation or None to retain the input."""
    if not _plain(text) or _MARKER in text or text.count("\n") < _MIN_RUN:
        return None
    parts = []
    for line, run in groupby(text.splitlines(keepends=True)):
        count = sum(1 for _ in run)
        if count >= _MIN_RUN and line.strip() and line.endswith("\n"):
            packed = f"[[repeat {count}]] {line}"
            if len(packed.encode()) < len(line.encode()) * count:
                parts.append(packed)
                continue
        parts.append(line * count)
    folded = "".join(parts)
    if len(folded.encode()) < len(text.encode()) and expand_text(folded) == text:
        return folded
    return None


def _validate(value: Any, depth: int, budget: list[int]) -> None:
    """Allow finite JSON metadata. Avoid implicit type conversions and cycles."""
    budget[0] -= 1
    if budget[0] < 0 or depth > 12:
        raise ValueError("Metadata is too complex")
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("Expected string keys")
            _validate(key, depth + 1, budget)
            _validate(item, depth + 1, budget)
    elif type(value) is list:
        for item in value:
            _validate(item, depth + 1, budget)
    elif type(value) is str:
        budget[1] -= len(value)
        if budget[1] < 0:
            raise ValueError("Metadata is too long")
    elif (
        value is None
        or type(value) is bool
        or (type(value) is int and value.bit_length() <= 256)
        or (type(value) is float and math.isfinite(value))
    ):
        return
    else:
        raise ValueError("Expected finite JSON metadata")


@dataclass(frozen=True, slots=True, repr=False)
class _Row:
    role: str
    text: str | None
    metadata: bytes

    def unpack(self, *, restore: bool = False) -> dict:
        row = json.loads(self.metadata)
        row["content"] = expand_text(self.text) if restore else self.text
        return row


def _snapshot(history: list[dict]) -> tuple[_Row, ...]:
    if type(history) is not list or len(history) > _MAX_ROWS:
        raise ValueError("Expected a bounded message list")
    rows = []
    total = 0
    for item in history:
        if type(item) is not dict or len(item) > 128 or "content" not in item:
            raise ValueError("Expected a message object with content")
        role, text = item.get("role"), item["content"]
        if (
            type(role) is not str
            or not role
            or (text is not None and type(text) is not str)
        ):
            raise ValueError("Expected a role and plain text or null content")
        if text is not None:
            if len(text) > _MAX_HISTORY:
                raise ValueError("History exceeds byte budget")
            total += len(text.encode("utf-8"))
        # Keep string references immutable and copy nested mutable metadata by value.
        extra = dict(item, content=None)
        _validate(extra, 0, [2048, 65_536])
        meta = json.dumps(
            extra, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
        total += len(meta)
        if total > _MAX_HISTORY:
            raise ValueError("History exceeds byte budget")
        rows.append(_Row(role, text, meta))
    return tuple(rows)


@dataclass(frozen=True, slots=True)
class View:
    """A detached view. Only rows encoded by this instance can be expanded."""

    mode: str
    _rows: tuple[_Row, ...] = field(repr=False)
    _changed: frozenset[int] = field(default_factory=frozenset, repr=False)

    @property
    def messages(self) -> list[dict]:
        return [row.unpack() for row in self._rows]

    @property
    def folded_messages(self) -> int:
        return len(self._changed)

    def restore(self) -> list[dict]:
        return [
            row.unpack(restore=i in self._changed) for i, row in enumerate(self._rows)
        ]


@dataclass(frozen=True, slots=True)
class _Prepared:
    original: tuple[_Row, ...] = field(repr=False)
    view: View
    worker_ms: float


def _prepare(rows: tuple[_Row, ...]) -> _Prepared:
    start = perf_counter_ns()
    active = list(rows)
    changes = set()
    for index, row in enumerate(rows):
        if row.role != "tool" or not row.text:
            continue
        folded = fold_text(row.text)
        if folded is not None:
            active[index] = replace(row, text=folded)
            changes.add(index)
    view = View(
        "prepared" if changes else "unchanged", tuple(active), frozenset(changes)
    )
    return _Prepared(rows, view, (perf_counter_ns() - start) / 1e6)


class InstantCompressor:
    """Keep one checkpoint per conversation and never queue a second pending job."""

    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="prepare")
        self._lock = Lock()
        self._job: Future[_Prepared] | None = None
        self._closed = False

    def prepare(self, history: list[dict]) -> Future[_Prepared]:
        """Snapshot the completed turn, then fold eligible rows in the background."""
        with self._lock:
            if self._closed:
                raise RuntimeError("Compressor closed")
            if self._job is not None and not self._job.done():
                raise RuntimeError("Preparation already in progress")
            self._job = self._pool.submit(_prepare, _snapshot(history))
            return self._job

    def consume(self, history: list[dict]) -> View:
        """Read a matching snapshot without waiting for the background worker."""
        with self._lock:
            if self._closed:
                raise RuntimeError("Compressor closed")
            job = self._job
        current = _snapshot(history)
        if job is None:
            return View("cold", current)
        if not job.done():
            return View("pending", current)
        if job.cancelled() or job.exception() is not None:
            return View("unavailable", current)
        prepared = job.result()
        boundary = len(prepared.original)
        if current[:boundary] != prepared.original:
            return View("stale", current)
        view = prepared.view
        if len(current) == boundary:
            return view
        return View("extended", view._rows + current[boundary:], view._changed)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._job = None
        self._pool.shutdown(wait=True, cancel_futures=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def demo() -> dict:
    """Run a synthetic turn, appended follow-up and correction without a model."""
    event = "Inspection complete. No change to the manifest.\r\n"
    history = [
        {"role": "system", "content": "Report the exception."},
        {"role": "user", "content": "Which package needs attention?"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "inspection"}]},
        {
            "role": "tool",
            "tool_call_id": "inspection",
            "content": event * 240 + "Crate 42 needs a label.\r\n" + event * 200,
        },
    ]
    with InstantCompressor() as memory:
        start = perf_counter_ns()
        prepared = memory.prepare(history).result(timeout=10)
        ready = perf_counter_ns()
        view = memory.consume(history)
        messages = view.messages
        used = perf_counter_ns()
        extra = history + [{"role": "assistant", "content": "Crate 42."}]
        appended = memory.consume(extra)
        changed = [
            *history[:-1],
            dict(history[-1], content="Correction. Crate 17 instead."),
        ]
        stale = memory.consume(changed)
        intact = (
            view.restore() == history
            and appended.restore() == extra
            and stale.messages == changed
        )
        if not intact or view.folded_messages != 1 or stale.mode != "stale":
            raise RuntimeError("Checkpoint validation failed")

    def size(rows):
        return sum(len((item["content"] or "").encode("utf-8")) for item in rows)

    before, after = size(history), size(messages)
    return {
        "before_bytes": before,
        "after_bytes": after,
        "saved_bytes": before - after,
        "folded_messages": view.folded_messages,
        "round_trip": intact,
        "mode": view.mode,
        "append_mode": appended.mode,
        "stale_mode": stale.mode,
        "prepare_ms": round((ready - start) / 1e6, 4),
        "worker_ms": round(prepared.worker_ms, 4),
        "consume_ms": round((used - ready) / 1e6, 4),
    }
