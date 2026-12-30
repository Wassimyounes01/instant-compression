"""Portable, readable ICLOG/1 records with bounded restoration."""

from __future__ import annotations

import re
from hashlib import sha256

from .instant import expand_text, fold_text

LIMIT = 1 << 20
_HEADER = re.compile(rb"ICLOG/1 ([1-9][0-9]{0,6}) ([0-9a-f]{64})")


def _decode(data: bytes) -> str:
    if type(data) is not bytes or not 0 < len(data) <= LIMIT:
        raise ValueError("Expected a nonempty file up to 1 MiB.")
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise ValueError("Use a valid UTF-8 text file.") from None


def pack(data: bytes) -> bytes:
    """Return a smaller record, or reject an unsuitable input without changing it."""
    text = _decode(data)
    if text.startswith("ICLOG/1 "):
        raise ValueError("This looks like a packed file. Use unpack.")
    folded = fold_text(text)
    if folded is None:
        raise ValueError("No usable repeat runs. Keep the original file.")
    header = f"ICLOG/1 {len(data)} {sha256(data).hexdigest()}\n"
    packed = (header + folded).encode("utf-8")
    if len(packed) >= len(data):
        raise ValueError(
            "The savings would not cover the header. Keep the original file."
        )
    return packed


def unpack(data: bytes) -> bytes:
    """Validate length, content digest and canonical form before returning bytes."""
    if type(data) is not bytes or len(data) > LIMIT:
        raise ValueError("Packed file exceeds 1 MiB.")
    header, sep, payload = data.partition(b"\n")
    match = _HEADER.fullmatch(header)
    if not sep or not match or not len(data) < int(match[1]) <= LIMIT:
        raise ValueError("Invalid ICLOG/1 header or size.")
    restored = expand_text(_decode(payload)).encode("utf-8")
    if (
        len(restored) != int(match[1])
        or sha256(restored).hexdigest().encode() != match[2]
    ):
        raise ValueError("Length or checksum mismatch. No file was restored.")
    if pack(restored) != data:
        raise ValueError("Unexpected encoding. No file was restored.")
    return restored
