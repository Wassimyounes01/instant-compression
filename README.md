![Instant Compression — Fold repeats. Keep every line.](assets/instant.svg)

# Instant Compression

**Shrink repetitive logs and restore every byte.** A run of 240 identical lines becomes one readable line with a count. The one line that needs attention stays visible.

**[Download the offline browser app](../../releases/download/v1.0.0/instant-compression.html)** · [Python command-line app](../../releases/download/v1.0.0/instant-compression.pyz) · [Full source ZIP](../../releases/download/v1.0.0/instant-compression-1.0.0.zip)

## Where is the one line that changed?

A build prints `Waiting for worker` 80 times, then `Worker connected`, then 40 more waiting lines. The folded body has three entries. The two counts stay on opposite sides of the event, so you can still tell when it happened.

- **Debug a failed job** — Scan past routine messages to the first change. Restore the original log if a developer needs the exact sequence.
- **Shorten AI tool output** — Use the optional [Hermes integration](docs/hermes.md) for repetitive numbered output. Check how much the tool result shrinks before estimating savings for a whole conversation.

> [!TIP]
> Open the offline app and try the built-in sample. Save the `.iclog`, drop it back into the page and compare the restored file with the original.

The largest gains come from consecutive repeats. A log with a different timestamp on every line may barely shrink.

## Audit the exact order of a factory scanner log

A quick summary saying “one scan was rejected” loses where the rejection occurred. Removing duplicate lines by hand can also erase how many parts the scanner processed.

**Worked example** — Build a sample log with 120 identical `SCAN OK` lines, one `SCAN REJECTED` line and 79 more `SCAN OK` lines. Pack it and inspect the two separate runs. The rejection belongs at line **121** of 200. Unpack the file and compare it byte for byte with your original.

**What you gain** — The compact view keeps the exception easy to locate. Restoration lets a technician replay the exact sequence without relying on an AI paraphrase.

**When to keep it simple** — Keep the original if every scan includes a unique timestamp. Different lines may leave little to compress.

[Compare related tools](../../../genesis-suite/blob/codex/initial-release/TOOLS.md) · [Test against your current workflow](../../../genesis-suite/blob/codex/initial-release/WORKFLOWS.md)

## Just want to compress a file?

1. **Download** `instant-compression.html` and open it in a modern browser. The built-in sample is ready to try.
2. **Drop a UTF-8 log** onto the page. Check the preview and save the smaller `.iclog` file.
3. **Restore anytime** by dropping that `.iclog` onto the page. The app verifies its length and checksum before offering the original bytes for download.

The browser app runs offline. It needs **no installation, account, Python or model**. Both tools use the [same portable file format](docs/files.md). You can pack a file in the browser and restore it in Python, or go the other way.

## See the difference

The sample has **440 routine inspections and one exception**. This is the entire compressed body.

```text
[[repeat 240]] Inspection complete. No change to the manifest.
Crate 42 needs a label.
[[repeat 200]] Inspection complete. No change to the manifest.
```

| Measurement | Original | Compressed | Verified |
| --- | ---: | ---: | --- |
| Browser sample, including the saved file header | 21,144 bytes | **229 bytes** | Original bytes recovered |
| Python conversation, four messages | 21,636 bytes | **204 bytes** | Exact transcript restored |
| Hermes tool result, serialized JSON | 23,373 bytes | **344 bytes** | Every numbered line recovered |
| Same Hermes result, one local tokenizer | 5,333 tokens | **92 tokens** | Counted on tool output alone |

These are results for a deliberately repetitive fixture. Unique text may see no savings. Real token counts depend on your tokenizer. [Reproduce the Hermes checks](docs/hermes.md#verify-the-integration).

## Choose your setup

| I want to… | Use |
| --- | --- |
| Compress or restore one log | [Offline browser app](../../releases/download/v1.0.0/instant-compression.html) |
| Process local files from a terminal | [Single Python app](../../releases/download/v1.0.0/instant-compression.pyz) · [File guide](docs/files.md) |
| Prepare conversation context between turns | [Python wheel](../../releases/download/v1.0.0/instant_compression-1.0.0-py3-none-any.whl) · [Background API](docs/instant.md) |
| Automatically fold logs inside a local agent | [Optional Hermes setup](docs/hermes.md) |
| Inspect the source and run the tests | [Full ZIP](../../releases/download/v1.0.0/instant-compression-1.0.0.zip) · [Checksums](../../releases/download/v1.0.0/SHA256SUMS.txt) |

## Run the Python app

Download `instant-compression.pyz` and run these commands with **Python 3.11+**. The app uses only the standard library.

```sh
python instant-compression.pyz demo --runs 51
python instant-compression.pyz pack inspection.log inspection.iclog
python instant-compression.pyz unpack inspection.iclog restored.log
```

The demo uses its own fixture. For the next two commands, replace `inspection.log` with an existing log. The CLI refuses to overwrite a destination or save a packed file larger than the original.

### What makes context preparation instant?

Call `prepare(history)` at the end of a turn. On the next request, `consume(current)` reuses a ready checkpoint only if the conversation still matches. New messages stay intact. If the job is pending or an earlier message changed, the caller immediately gets the current history without waiting for the worker. Validation and copying still take time.

[See the complete Python example](docs/instant.md#connect-a-conversation) · [Enable prepared summaries in Hermes](docs/hermes.md#what-runs-in-the-background)

## Scope and privacy

- **Files** can contain up to 1 MiB and 16,384 lines of UTF-8 text. Compression targets consecutive identical nonblank lines with LF or CRLF endings. A run needs at least four copies.
- **Packed files remain readable.** They may contain private details from your source. Keep them as private as the original. The checksum helps detect accidental changes. It provides no encryption.
- **Log compression is reversible.** Hermes' optional model-generated summaries can omit information. The two features work independently.

## Verify from source

Unzip the source, open its top-level folder and run the offline checks.

```sh
python -m unittest discover -s tests
python -m instant_compression demo
```

To install the library into a virtual environment, run `python -m pip install .` from the source directory. [Build the downloads from a clean checkout](docs/files.md#build-the-downloads).
