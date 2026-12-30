[Instant Compression](../README.md) / **Hermes Agent**

# Shorten tool logs in Hermes

Use this optional integration when you want Hermes to show repeated log entries once and keep the original line numbers. The [standalone library](instant.md) runs without Hermes or a model server.

| Feature | What it does | Can I recover the original? |
| --- | --- | --- |
| **Log folding** | The `instant-logs` plugin collapses consecutive identical lines before a successful `read_file` result reaches the model. | Yes. It verifies the complete decoded tool record before replacing it. |
| **Background summarization** | Hermes' native compressor prepares a summary when conversation history approaches the context threshold. | Summaries can omit details. Keep original files and transcripts. |

## Create a fresh home

Use either command below. Replace `local-worker` and `8080` with the model ID and port served by your local chat endpoint.

**From the single-file download**

```sh
python instant-compression.pyz hermes-init instant-home --worker local-worker --port 8080
```

**From the source folder or installed Python package**

```sh
python -m instant_compression hermes-init instant-home --worker local-worker --port 8080
```

The command writes a new `instant-home` directory containing a JSON-formatted `config.yaml`, a self-contained plugin and a `.gitignore` that excludes the generated files. Keep this directory private. If the directory already exists, choose a fresh path. Existing homes stay untouched. The command starts no services.

Before launching, start your local chat-completions server and check that it accepts requests without a key. The generated configuration points chat and compression to `http://127.0.0.1:8080/v1` in the example. Both fallback lists are empty. Review environment overrides and upstream forwarding at your endpoint. The Hermes `file` toolset can access real files, so try this in a disposable work directory first.

**macOS or Linux**

```sh
HERMES_HOME="$PWD/instant-home" hermes
```

**PowerShell** — use a fresh shell and close it after the session.

```powershell
$env:HERMES_HOME = (Resolve-Path ./instant-home).Path
hermes
```

Some builds use a separate gateway. Check that it loads the same home. Return to your original shell to use your regular profile.

## Verify the integration

Run this from the source directory or after installing the package, using a Python environment that can import Hermes Agent. No live model is needed.

```sh
python -B -m instant_compression.check_hermes
```

The check creates a temporary home, blocks Python socket connections, and sends synthetic reads through the real tool dispatcher. **440 repeated inspections and one exception** should give three visible lines.

```text
1-240|Inspection complete. No change to the manifest.
241|Crate 42 needs a label.
242-441|Inspection complete. No change to the manifest.
```

Expect `exact_record` and `limited_and_programmatic_raw` to be `true`. The check restores the complete control record and confirms the exception stayed on line 241. To measure your own token counts, provide a local tokenizer file and the optional Python `tokenizers` package.

```sh
python -B -m instant_compression.check_hermes --tokenizer /path/to/tokenizer.json
```

The two counts cover just the serialized tool results. Chat templates, tool schemas, other messages, generated text and summary calls are excluded. Counts depend on the tokenizer and repetition in the input.

## What runs in the background?

The generated home selects `context.engine = compressor` and enables `compression.prepare_ahead`. When a prepared summary still fits the conversation, Hermes can reuse it on the next request. An unused summary still costs model work. The check exercises the actual engine with simulated token usage and a stand-in summarizer.

| Trial | Background calls | Calls during compression |
| --- | ---: | ---: |
| Preparation disabled | 0 | 1 |
| Summary ready | 1 | **0** |
| Earlier message role changed | 1 | 1 |

The final trial verifies stale work is replaced. All three trials check that the latest five messages survive. The harness uses internal APIs tested on Hermes Agent `v1.1.2`. Other versions may require compatibility changes. To use log folding alone, set `compression.prepare_ahead` to `false` in the new home. Ordinary inline conversation compression remains enabled.

## Recover a packed record

Use `instant_compression.hermes.expand_record(packed_json)` on a known packed tool result. It returns the original decoded dictionary, including numbering and metadata. The plugin only folds complete plain-text `.log` reads with default paging. It requires at least four identical consecutive nonblank rows, a smaller output and exact restoration. Partial, programmatic, unsupported and already packed reads pass through. The hook cannot recover bytes the host omitted before dispatch.
