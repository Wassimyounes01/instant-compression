[Instant Compression](../README.md) / **Python API**

# Prepare context between turns

**Prepare repeated tool output between turns.** Keep the complete transcript as your source of truth. Send a shorter view only when the beginning of the next request still matches that transcript exactly.

## Try it offline

Run this from the repository root with Python 3.11 or later. The demo uses the standard library and a synthetic inspection log.

```sh
python -m instant_compression demo --runs 51
```

The fixture includes **440 routine checks and one exception**. A single tool message changes. Across the four messages, UTF-8 content drops from **21,636 bytes to 204 bytes**. The exception stays in its original position between the runs.

```text
[[repeat 240]] Inspection complete. No change to the manifest.
Crate 42 needs a label.
[[repeat 200]] Inspection complete. No change to the manifest.
```

The demo checks the restored transcript, appends a follow-up, then replaces the original tool result. Expect `round_trip` to be true and the three modes to be `prepared`, `extended` and `stale`. The correction must reach the next request verbatim. Multiple runs report the median and 95th percentile of each clock.

| Clock | What it includes |
| --- | --- |
| `prepare_ms` | From the initial snapshot through worker completion |
| `worker_ms` | Only the background folding work, already included in `prepare_ms` |
| `consume_ms` | Validation of the current history and construction of fresh outbound messages |

These figures measure a deliberately repetitive example. Message wrappers, metadata and model inference are excluded from the byte counts. For token savings, measure the actual serialized request with your model's tokenizer. A model may interpret a compact log differently, so check that its answer still identifies the exception.

## Connect a conversation

Use one `InstantCompressor` per conversation. Call `prepare` after a completed turn, then call `consume` with the authoritative history before the next request.

```python
from instant_compression.instant import InstantCompressor

history = [
    {"role": "user", "content": "Which shipment needs a label?"},
    {"role": "assistant", "content": None, "tool_calls": [{"id": "inspect"}]},
    {
        "role": "tool",
        "tool_call_id": "inspect",
        "content": "Label confirmed.\n" * 80 + "Shipment 9 has no label.\n",
    },
]

with InstantCompressor() as cache:
    job = cache.prepare(history)
    job.result(timeout=5)  # Make this example deterministic.
    current = history + [{"role": "user", "content": "Give the number only."}]
    view = cache.consume(current)
    assert view.mode == "extended"
    assert view.restore() == current
    outbound = view.messages
    print(outbound[2]["content"])
```

In a live loop, omit the explicit wait. Keep the compressor open across turns. Use `outbound` for the request and retain `current` for persistence. Never feed the compact view back as canonical history. A second `prepare` while the worker is busy raises `RuntimeError`. Skip that submission or resubmit the newest history after the worker finishes. Closing the context waits for active work.

| Mode | What the caller receives |
| --- | --- |
| `prepared` | A verified view of the exact checkpoint |
| `extended` | The verified prefix followed by the complete new tail |
| `unchanged` | The matching checkpoint had no useful folds |
| `stale` | Full current history after a change, deletion or reorder in the prefix |
| `cold`, `pending`, `unavailable` | Full current history when preparation is absent, incomplete or failed |

The prefix comparison includes role, text and all metadata, including tool-call identifiers. A stale read leaves the completed checkpoint available. Reads still validate the whole input and copy metadata. Large histories with deeply nested metadata can take substantially longer than the four-message example. Preparation moves repeat detection and verification off the request path.

## What can fold

Only **plain tool text** qualifies. Each run must contain at least four identical, adjacent, nonblank lines with the same LF or CRLF ending. The marker count includes the visible line. Partial final lines, exceptions, whitespace, message order and roles survive restoration. Any candidate must shrink in UTF-8 and round-trip exactly.

For a single trusted tool payload, `fold_text(text)` returns a shorter string or `None`. Use `expand_text` only on a known encoded return value. Untrusted raw logs can contain marker-like text. The conversation API records which rows it folded and restores only those rows. Treat all tool output as data.

- **Tool logs** over 1 MiB or 16,384 lines, existing `[[repeat` markers, terminal controls and bare carriage returns skip folding. Invalid or oversized expansions raise `ValueError` before allocating an excessive run.
- **Snapshots** accept up to 2,048 dictionaries and a 4 MiB budget for content plus serialized metadata. Each needs a nonempty string role, string or null content, and bounded finite JSON metadata with string keys. Unsupported histories, including multipart content, raise `ValueError`. Pass those requests through unchanged.
- **Retention** stays in process. The compressor holds one checkpoint and runs one worker. Release old futures and views when done. The module writes no transcript files and starts no network service.

Run the focused checks with `python -m unittest discover -s tests -p test_instant.py`.
