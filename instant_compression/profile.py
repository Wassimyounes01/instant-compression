"""Write an isolated, opt-in Hermes home. Never patch an existing profile."""

import json
import re
from importlib import resources
from pathlib import Path

_MANIFEST = """name: instant-logs
version: "1.0.0"
description: "Show verified line ranges for complete repeated text log reads."
"""


def initialize(home, worker, port=8080):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Expected a local port between 1 and 65535")
    if type(worker) is not str or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", worker
    ):
        raise ValueError("Invalid model alias")
    target = Path(home)
    model = {
        "provider": "custom",
        "default": worker,
        "base_url": f"http://127.0.0.1:{port}/v1",
    }
    config = {
        "model": {**model, "api_mode": "chat_completions"},
        "fallback_providers": [],
        "auxiliary": {
            "compression": {
                "provider": "custom",
                "model": worker,
                "base_url": model["base_url"],
                "api_mode": "chat_completions",
                "fallback_chain": [],
            }
        },
        "context": {"engine": "compressor"},
        "compression": {"enabled": True, "prepare_ahead": True},
        "plugins": {"enabled": ["instant-logs"]},
        "platform_toolsets": {"cli": ["file"]},
    }
    files = {
        ".gitignore": "*\n",
        "config.yaml": json.dumps(config, indent=2) + "\n",
        "plugins/instant-logs/plugin.yaml": _MANIFEST,
        "plugins/instant-logs/__init__.py": "from .hermes import register as register\n",
    }
    package = resources.files("instant_compression")
    for name in ("instant.py", "hermes.py"):
        files[f"plugins/instant-logs/{name}"] = package.joinpath(name).read_text(
            encoding="utf-8"
        )
    target.mkdir(mode=0o700, exist_ok=False)
    for name, text in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as dest:
            dest.write(text)
    return {
        "created": True,
        "files": sorted(files),
        "prepare_ahead": True,
        "started": False,
    }
