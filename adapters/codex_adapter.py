#!/usr/bin/env python3
"""Wrap Codex CLI in the agent-use protocol with a read-only sandbox.

Run: python3 -B adapters/codex_adapter.py < request.json
Requires the official CLI (`codex login`).
Protocol: docs/DISPATCHER.md
"""
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

from cli_runtime import MAX_BYTES, InvalidOptions, ProcessError, allow_paid, invoke, nested_environment, read_task

EFFORTS = {"minimal", "low", "medium", "high", "xhigh"}


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


def classify(returncode, stderr):
    text = (stderr or "").lower()
    if any(k in text for k in ("not logged in", "login required", "please run `codex login`", "codex login", "unauthorized")) or re.search(r"\b401\b", text):
        return "credential_missing", True
    if re.search(r"quota|usage.?limit|hit your .*limit|limit.{0,24}resets|"
                 r"per.?(day|week|month)|daily|weekly|monthly", text):
        return "quota_exhausted", False
    if re.search(r"rate.?limit|too many requests|per.?(second|sec|minute|min)\b|\b[rt]pm\b|\b429\b", text):
        return "rate_limited", False
    if any(k in text for k in ("network", "connection", "timed out", "timeout", "dns")) or re.search(r"\b50[023]\b", text):
        return "network_failed", False
    return "upstream_failed", False


def read_answer(answer):
    with answer.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ProcessError("output_limit")
    return raw.decode("utf-8")


def generate(request):
    response = {"protocol_version": 1, "state": "failed", "accepted": False}
    options = request.get("options") or {}
    if not isinstance(options, dict) or set(options) - {"effort", "allow_paid"}:
        response.update(reason="invalid_request", fatal=True)
        return response
    try:
        allow_paid(options)
    except InvalidOptions as error:
        return {**response, "reason": error.category, "fatal": True}
    effort = str(options.get("effort", "low"))
    if effort not in EFFORTS:
        response.update(reason="invalid_request", fatal=True)
        return response
    model = str(request.get("model") or "gpt-6.1-sol")
    timeout = max(5, int(request.get("timeout", 60)))
    task = read_task(request)
    output = Path(request["output"]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    answer = output / "response.txt"
    # Use an empty directory, read-only sandbox, and ephemeral session; send the task via stdin.
    workdir = Path(tempfile.mkdtemp(prefix="codex-adapter-", dir=str(output)))
    argv = ["exec", "-m", model, "-c", f'model_reasoning_effort="{effort}"',
            "--cd", str(workdir), "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral",
            "-o", str(answer), "-"]
    started = time.monotonic()
    try:
        _, stderr, code = invoke("codex", argv, task, timeout, None, nested_environment(os.environ))
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    elapsed = round(time.monotonic() - started, 2)
    text = read_answer(answer) if answer.exists() else ""
    if code != 0 or not text.strip():
        reason, fatal = classify(code, stderr)
        if code == 0 and not text.strip():
            reason, fatal = "empty_response", False
        response.update(reason=reason, fatal=fatal)
        if reason == "credential_missing":
            response["missing_credential"] = "codex-login"
        return response
    status = {"state": "staged_for_review", "accepted": False, "requested_model": model, "effort": effort,
              "elapsed_s": elapsed, "transport": "codex_cli"}
    (output / "status.json").write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    response.update(state="staged_for_review", response=text, metadata={"transport": "codex_cli", "elapsed_s": elapsed})
    return response


def main():
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ProcessError("input_limit")
        request = json.loads(raw)
        if not isinstance(request, dict) or request.get("protocol_version") != 1:
            raise ValueError("invalid protocol")
        result = generate(request)
    except ProcessError as error:
        result = {"protocol_version": 1, "state": "failed", "accepted": False,
                  "reason": error.category, "fatal": error.category in {"cli_not_found", "invalid_request"}}
    except KeyboardInterrupt:
        result = {"protocol_version": 1, "state": "failed", "accepted": False, "reason": "interrupted", "fatal": False}
    except Exception:
        result = {"protocol_version": 1, "state": "failed", "accepted": False, "reason": "invalid_request", "fatal": True}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["state"] == "staged_for_review" else 1


if __name__ == "__main__":
    sys.exit(main())
