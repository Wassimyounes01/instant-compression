"""Optional compatibility test. Run as a module with Hermes Agent's Python."""

import argparse
import copy
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .hermes import expand_record
from .profile import initialize


def require(condition, what):
    if not condition:
        raise RuntimeError(what)


def log_check(work, tokenizer_path=None):
    from hermes_cli.plugins import discover_plugins
    from tools.builtin.files.tracking import programmatic_file_read
    from tools.calls import handle_function_call
    from tools.schemas import get_tool_definitions

    discover_plugins()
    get_tool_definitions(
        enabled_toolsets=["file"], quiet_mode=True, skip_tool_search_assembly=True
    )

    def read(name, key, **kw):
        return handle_function_call(
            "read_file",
            {"path": str(work / name), **kw},
            task_id=key,
            session_id=key,
            turn_id="one",
            api_request_id="read",
            tool_call_id="tool",
            conversation_id=key,
            enabled_tools=["read_file"],
        )

    ok = "Inspection complete. No change to the manifest.\n"
    text = ok * 240 + "Crate 42 needs a label.\n" + ok * 200
    for name in ("report.log", "control.txt"):
        (work / name).write_bytes(text.encode())
    raw = read("control.txt", "control")
    packed = read("report.log", "log")
    require(expand_record(packed) == json.loads(raw), "Numbered rows changed")
    require("241|Crate 42 needs a label." in packed, "Missing exception")
    limited = json.loads(read("report.log", "limited", limit=120))
    require("content" in limited and "line_runs" not in limited, "Partial read changed")
    with programmatic_file_read():
        original = json.loads(read("report.log", "program"))
        control = json.loads(read("control.txt", "program-control"))
    require(
        original == control
        and original.get("content") == json.loads(raw)["content"]
        and "line_runs" not in original,
        "Programmatic read changed",
    )
    metrics = {
        "raw_bytes": len(raw.encode()),
        "packed_bytes": len(packed.encode()),
        "exact_record": True,
        "exception_line": 241,
        "limited_and_programmatic_raw": True,
    }
    if tokenizer_path:
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(tokenizer_path))
        for label, text in (("raw", raw), ("packed", packed)):
            metrics[label + "_tokens"] = len(
                tokenizer.encode(text, add_special_tokens=False).ids
            )
    return metrics


def background_check():
    # These are Hermes internals. A different release may need an updated test harness.
    from agent import auxiliary_client
    from agent.agent_init import _parse_compression_config
    from agent.compaction import prepared_compaction
    from agent.context_compressor import ContextCompressor
    from hermes_cli.config import load_config_readonly
    from hermes_cli.fallback_config import get_fallback_chain

    config = load_config_readonly()
    route = auxiliary_client._resolve_task_provider_model("compression")
    require(
        route[:3] == ("custom", "local-worker", "http://127.0.0.1:8080/v1"),
        "Unexpected compression route",
    )
    require(not get_fallback_chain(config), "Unexpected fallback provider")

    def trial(enabled, edit):
        calls = []

        def fake(engine, messages, *args, **kwargs):
            calls.append(
                "inline"
                if threading.current_thread() is threading.main_thread()
                else "background"
            )
            engine._previous_summary = "Inspection done. Retain the latest corrections."
            return engine._with_summary_prefix(engine._previous_summary)

        agent = SimpleNamespace(
            model="local-worker",
            provider="custom",
            api_mode="chat_completions",
            quiet_mode=True,
            compression_enabled=True,
        )
        settings = _parse_compression_config(agent, config)
        require(settings.enabled and settings.prepare_ahead, "Preparation disabled")
        with patch(
            "agent.context_compressor.get_model_context_length", return_value=40960
        ):
            engine = ContextCompressor(
                model=agent.model, protect_first_n=3, protect_last_n=5, quiet_mode=True
            )
        agent.context_compressor = engine
        engine.context_length = 40960
        engine.threshold_tokens = 20000
        engine.tail_token_budget = 2500
        engine.last_prompt_tokens = 19500
        engine._session_id = "synthetic"
        if enabled:
            engine.prepared_compaction = prepared_compaction.PreparedCompaction()
        history = [{"role": "system", "content": "Track the inspection."}]
        for i in range(30):
            history.append(
                {
                    "role": "assistant" if i % 2 else "user",
                    "content": f"Batch {i} " + "Inspection item. " * 75,
                }
            )
        before = copy.deepcopy(history)
        with patch.object(ContextCompressor, "_generate_summary", fake):
            job = prepared_compaction.maybe_prepare(agent, history, origin="tool-batch")
            if job:
                job.join(10)
                require(
                    not job.is_alive() and history == before,
                    "Preparation did not finish cleanly",
                )
            if edit:
                history[7]["role"] = "assistant"
            history.extend(
                [
                    {"role": "user", "content": "What's new?"},
                    {"role": "assistant", "content": "Crate 42 needs a label."},
                ]
            )
            tail = copy.deepcopy(history[-5:])
            compact = engine.compress(history, current_tokens=20001)
        for msg, saved in zip(compact[-5:], tail, strict=True):
            require(
                all(msg.get(k) == v for k, v in saved.items()), "Protected tail changed"
            )
        require(len(compact) < len(history), "Expected a shorter conversation")
        return calls

    observed = {
        "off": trial(False, False),
        "ready": trial(True, False),
        "edited": trial(True, True),
    }
    require(
        observed
        == {
            "off": ["inline"],
            "ready": ["background"],
            "edited": ["background", "inline"],
        },
        "Unexpected summary calls",
    )
    return {"summary": "stub", "calls": observed, "tail_preserved": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tokenizer",
        type=Path,
        help="Optional local tokenizer.json for tool result counts",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp).resolve()
        home = work / "home"
        initialize(home, "local-worker")
        os.environ.update(
            HERMES_HOME=str(home),
            HERMES_DISABLE_LAZY_INSTALLS="1",
            HERMES_NO_AUTO_INSTALL="1",
            HERMES_SKIP_UPDATE_CHECK="1",
            HF_HUB_OFFLINE="1",
            TERMINAL_CWD=str(work),
        )

        def offline(event, args):
            if event in {"socket.connect", "socket.getaddrinfo"}:
                raise RuntimeError("No network during this smoke test")

        sys.addaudithook(offline)
        print(
            json.dumps(
                {"logs": log_check(work, args.tokenizer), "native": background_check()},
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
