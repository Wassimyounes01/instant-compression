"""Command-line interface for local logs and optional Hermes integration."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

from . import __version__, archive
from .instant import demo


def parser():
    root = argparse.ArgumentParser(
        prog="instant-compression",
        description="Keep one copy of repeated log lines. Restore the exact source bytes.",
    )
    root.add_argument("--version", action="version", version=__version__)
    cmds = root.add_subparsers(dest="command", required=True)
    show = cmds.add_parser("demo", help="Test prepared context with a synthetic log")
    show.add_argument(
        "--runs", type=int, default=1, help="Number of trials from 1 to 100"
    )
    for name, info in (
        ("pack", "Compress a UTF-8 file into a new .iclog"),
        ("unpack", "Verify and restore an .iclog into a new file"),
    ):
        sub = cmds.add_parser(name, help=info)
        sub.add_argument("source", type=Path)
        sub.add_argument("destination", type=Path)
    init = cmds.add_parser("hermes-init", help="Create a new, separate Hermes home")
    init.add_argument("home", type=Path)
    init.add_argument("--worker", required=True, help="Local model alias")
    init.add_argument(
        "--port", default=8080, type=int, help="Loopback port, default 8080"
    )
    return root


def measure(runs):
    if not 1 <= runs <= 100:
        raise ValueError("Use between 1 and 100 runs.")
    rows = [demo() for _ in range(runs)]
    report = {"runs": runs, **rows[0]}
    if runs > 1:
        for key in ("prepare_ms", "worker_ms", "consume_ms"):
            values = sorted(row[key] for row in rows)
            report.pop(key)
            report[key + "_median"] = round(statistics.median(values), 4)
            report[key + "_p95"] = values[math.ceil(runs * 0.95) - 1]
        if any(any(row[k] != v for k, v in report.items() if k in row) for row in rows):
            raise RuntimeError("Unexpected variation in verification results.")
    return report


def process(args):
    if args.command == "demo":
        return measure(args.runs)
    if args.command == "hermes-init":
        from .profile import initialize

        return initialize(args.home, args.worker, args.port)
    if not args.source.is_file():
        raise ValueError("Choose a regular input file.")
    with args.source.open("rb") as source:
        data = source.read(archive.LIMIT + 1)
    if args.command == "pack":
        output = archive.pack(data)
        if archive.unpack(output) != data:
            raise RuntimeError("Restoration check failed.")
    else:
        output = archive.unpack(data)
    with args.destination.open("xb") as dest:
        dest.write(output)
    return {
        "action": args.command,
        "input_bytes": len(data),
        "output_bytes": len(output),
        "verified": True,
    }


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        print(json.dumps(process(args), indent=2))
        return 0
    except FileExistsError:
        print("Destination already exists. Choose a new name.", file=sys.stderr)
    except OSError:
        print(
            "File operation failed. Check the path, permissions and available space.",
            file=sys.stderr,
        )
    except (ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
