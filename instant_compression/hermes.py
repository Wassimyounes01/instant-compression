"""A small Hermes Agent hook for lossless, complete, numbered text log reads."""

from __future__ import annotations

import json
import re

from .instant import expand_text, fold_text

_FLAGS = {"truncated", "is_binary", "is_image", "not_found"}
_FIELDS = {"content", "total_lines", "file_size"} | _FLAGS
_KEY = "line_runs"
_LEGEND = "A-B|text means every numbered line A through B has exactly that text."
_RANGE = re.compile(r"([1-9][0-9]{0,3})(?:-([1-9][0-9]{0,3}))?")
_LIMIT = 1 << 20


def _unique(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate field")
    return obj


def _read(value: str, *, packed: bool) -> dict:
    if type(value) is not str or len(value) > _LIMIT or len(value.encode()) > _LIMIT:
        raise ValueError("Invalid tool result")
    info = json.loads(value, object_pairs_hook=_unique)
    if type(info) is not dict or info.keys() != (
        _FIELDS | {_KEY} if packed else _FIELDS
    ):
        raise ValueError("Unknown result format")
    if any(info[k] is not False for k in _FLAGS):
        raise ValueError("Expected a complete plain text read")
    if type(info["file_size"]) is not int or not 0 < info["file_size"] <= _LIMIT:
        raise ValueError("Invalid log size")
    if type(info["total_lines"]) is not int or not 1 <= info["total_lines"] <= 2000:
        raise ValueError("Invalid line count")
    content = info["content"]
    if type(content) is not str or "\r" in content or "\x00" in content:
        raise ValueError("Unsupported line format")
    return info


def expand_record(value: str) -> dict:
    """Restore the original decoded tool record, including all numbered rows."""
    info = _read(value, packed=True)
    if info.pop(_KEY) != _LEGEND:
        raise ValueError("Unknown line encoding")
    rows, size, source_bytes = [], 0, 0
    for line in info["content"].split("\n"):
        number, sep, body = line.partition("|")
        match = _RANGE.fullmatch(number)
        if not sep or not match:
            raise ValueError("Malformed line range")
        first, last = int(match[1]), int(match[2] or match[1])
        if first != len(rows) + 1 or not first <= last <= info["total_lines"]:
            raise ValueError("Invalid line range")
        run_bytes = (len(body.encode()) + 1) * (last - first + 1)
        source_bytes += run_bytes
        if source_bytes - 1 > info["file_size"]:
            raise ValueError("Restored text exceeds declared source size")
        size += run_bytes
        size += sum(len(str(i)) + (i > 1) for i in range(first, last + 1))
        if size > _LIMIT:
            raise ValueError("Expansion too large")
        rows.extend(f"{n}|{body}" for n in range(first, last + 1))
    if len(rows) != info["total_lines"]:
        raise ValueError("Incomplete log")
    info["content"] = "\n".join(rows)
    return info


def _pack(value: str) -> str | None:
    info = _read(value, packed=False)
    lines = info["content"].split("\n")
    if len(lines) != info["total_lines"]:
        return None
    bodies = []
    for n, line in enumerate(lines, 1):
        key, sep, body = line.partition("|")
        if not sep or key != str(n):
            return None
        bodies.append(body)
    raw = "\n".join(bodies)
    if len(raw.encode()) > info["file_size"]:
        return None
    folded = fold_text(raw + "\n")
    if not folded:
        return None
    ranges, n = [], 1
    for line in folded.splitlines(keepends=True):
        expanded = expand_text(line)
        count = expanded.count("\n")
        label = str(n) if count == 1 else f"{n}-{n + count - 1}"
        ranges.append(label + "|" + bodies[n - 1])
        n += count
    result = json.dumps(
        {**info, "content": "\n".join(ranges), _KEY: _LEGEND},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if len(result.encode()) < len(value.encode()) and expand_record(result) == info:
        return result
    return None


def transform(
    *,
    tool_name=None,
    args=None,
    result=None,
    status=None,
    error_type=None,
    error_message=None,
    **unused,
):
    """None lets the host keep its untouched result, including on unknown formats."""
    if tool_name != "read_file" or status != "ok" or error_type or error_message:
        return None
    if type(args) is not dict or not args.keys() <= {"path", "offset", "limit"}:
        return None
    path = args.get("path")
    if type(path) is not str or not path.casefold().endswith(".log"):
        return None
    for field, default in (("offset", 1), ("limit", 2000)):
        if field in args and (type(args[field]) is not int or args[field] != default):
            return None
    try:
        return _pack(result)
    except (ValueError, IndexError, RecursionError, OverflowError):
        return None


def register(ctx):
    def on_read(**event):
        try:
            from tools.builtin.files.tracking import is_programmatic_read

            if not is_programmatic_read():
                return transform(**event)
        except Exception:  # noqa: BLE001 - incompatible host hooks must leave reads untouched
            return None
        return None

    ctx.register_hook("transform_tool_result", on_read)
