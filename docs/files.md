[Instant Compression](../README.md) / **File guide**

# From log to archive and back

For the simplest workflow, open the downloaded HTML file locally. The page includes a sample. Click **Save .iclog**, then drop the saved file onto the same page to recover the original. With your own file, choose **Save restored log** to download the verified text.

The preview may show only an excerpt. The exported file includes all supported rows. Close the page after working with sensitive data. The tool makes no network requests and uses no local storage. Your browser controls where downloads are saved.

## Run the same operation in Python

From an installed package or source directory, use the CLI or the byte-oriented API. This example requires no input files.

```python
from instant_compression.archive import pack, unpack

source = b"Routine inspection passed.\r\n" * 60 + b"Check crate 42."
packed = pack(source)
assert unpack(packed) == source
print(len(source), len(packed))
```

A successful CLI command prints JSON and returns code 0. Invalid inputs, unsuitable data and existing destinations return code 2. The Python API raises `ValueError` for invalid or unhelpful input. The file converter preserves UTF-8 byte order marks, line endings, whitespace, non-ASCII characters and a final line with no newline.

| If you see… | Try this |
| --- | --- |
| No space saved | Keep the source. Short runs or changing timestamps can make packing counterproductive. |
| Invalid encoding or control characters | Use plain UTF-8. Binary files, terminal escapes, bare carriage returns and Unicode line separators are unsupported. |
| Reserved markers | Raw files containing `[[repeat` or starting with `ICLOG/1 ` cannot be packed safely. |
| Checksum or size error | Recover a clean copy. Editing the packed file, including changing line endings, can invalidate it. |
| Browser checksum support unavailable | Use a current browser that enables Web Crypto for local files, or use the Python app. |

## File layout

The first line uses ASCII, with single spaces between fields and a final LF.

```text
ICLOG/1 <original byte count> <lowercase SHA-256 of original bytes>
```

The remaining UTF-8 body preserves each ordinary line. A line such as `[[repeat 25]] Ready` represents 25 occurrences of `Ready` with the encoded line ending. The visible line counts toward the total. The decoder checks the size before expanding, verifies the restored bytes and confirms that packing them again produces the exact input.

This format is for portable files. A [prepared conversation view](instant.md) tracks its own folded messages. The [Hermes plugin](hermes.md) uses numbered ranges in a tool result. Neither requires an intermediate archive.

## Build the downloads

Inside a clean Git checkout, use Python 3.11+ and Git. The standard library build script writes the HTML, Python app, source archive and checksums. The optional first command below builds a wheel using pip and setuptools. Omit it to skip the wheel.

```sh
python -m pip wheel --no-deps --wheel-dir dist .
python tools/build_release.py --out dist
```

The script reads an allowlist of committed files and excludes Git history. A matching wheel already in the output folder is added to the checksum list. Use a dedicated output folder. The builder replaces its own generated downloads on subsequent runs.

For a manual check, compare the downloaded file's SHA-256 with its line in `SHA256SUMS.txt`. Use `Get-FileHash ./instant-compression.html -Algorithm SHA256` in PowerShell, `shasum -a 256 instant-compression.html` on macOS or `sha256sum instant-compression.html` on Linux.
