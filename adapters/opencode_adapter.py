#!/usr/bin/env python3
"""Wrap OpenCode free models in the agent-use protocol with guarded tools.

Run: python3 -B adapters/opencode_adapter.py < request.json
Requires the official CLI (no Zen login required).
Protocol: docs/DISPATCHER.md
"""
from datetime import datetime, timezone
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cli_runtime import InvalidOptions, allow_paid, nested_environment
from claude_adapter import classify as classify_claude
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from trajectory import Trajectory, timestamp, write_trajectory

LIMIT = 4 * 1024 * 1024
DEFAULT_MODEL = "deepseek-v4.1-flash-free"
PREAMBLE = '[Execution constraints] This is text-only generation: you have no available tools and cannot access any files, repositories, terminals, or networks; all tool calls will be rejected. Everything needed to complete the task is provided below. Do not call tools or start with statements such as "working on it"; output the final answer directly.\n\n'


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


def classify(text, *, paid=False):
    text = (text or "").lower()
    if "free tier can only be used from within opencode" in text:
        return "free_tier_rejected", not paid
    if re.search(r"\b(?:http|status|code|error)[\s:=]*402\b|\b402\s+payment|"
                 r"payment required|insufficient (?:balance|funds|credits?)|"
                 r"余额不足|请充值|需要付费|开通会员|付费会员", text):
        return "payment_required", False
    return classify_claude(1, text)


def parse_events(stdout, trajectory=None):
    texts, sessions = [], set()
    calls, error = 0, None
    for line in (stdout or "").splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict):
            continue
        session = event.get("sessionID")
        if isinstance(session, str) and session:
            sessions.add(session)
        part = event.get("part") or {}
        if event.get("type") == "text" and isinstance(part, dict) and isinstance(part.get("text"), str):
            texts.append(part["text"])
        elif event.get("type") == "tool_use":
            calls += 1
            if trajectory is not None and isinstance(part, dict):
                state = part.get("state")
                if isinstance(state, dict) and isinstance(part.get("tool"), str):
                    stamp = event.get("timestamp")
                    # OpenCode event timestamps are Unix milliseconds.
                    if type(stamp) in (int, float) and 0 <= stamp < float("inf"):
                        try:
                            stamp = datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat()
                        except (ValueError, OverflowError, OSError):
                            stamp = None
                    stamp = timestamp(stamp)
                    if stamp is not None:
                        value = state.get("input", {})
                        trajectory.append({"ts": stamp, "tool": part["tool"],
                                           "input": (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))[:2000], "rejected": True})
            texts.clear()
        elif event.get("type") == "error" and error is None:
            detail = event.get("error") or {}
            data = (detail.get("data") or {}) if isinstance(detail, dict) else {}
            error = str(data.get("message", "")) if isinstance(data, dict) else ""
    return "".join(texts), calls, sessions, error


def step_usage(stdout):
    """所有 step_finish 的 part.tokens 相加，换成 agent-use 口径。OpenCode 的 input 不含缓存读写、
    output 不含 reasoning；没有一步报数、或任一步缺 input/output 返回 None（未知，不估算）。"""
    count = lambda value: value if type(value) is int and value >= 0 else None
    totals, steps, open_step = dict(input=0, output=0, reasoning=0, read=0, write=0), 0, False
    for line in (stdout or "").splitlines():
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(event, dict) and event.get("type") == "step_start":
            open_step = True
        if not isinstance(event, dict) or event.get("type") != "step_finish":
            continue
        tokens = (event.get("part") or {}).get("tokens") if isinstance(event.get("part"), dict) else None
        cache = tokens.get("cache") if isinstance(tokens, dict) and isinstance(tokens.get("cache"), dict) else {}
        # 换算要用到的五项缺一项就未知：缓存写并进 input、reasoning 并进 output
        values = [count(tokens.get(k)) if isinstance(tokens, dict) else None for k in ("input", "output", "reasoning")]
        values += [count(cache.get(k)) for k in ("read", "write")]
        if None in values:
            return None
        steps, open_step = steps + 1, False
        for key, value in zip(("input", "output", "reasoning", "read", "write"), values):
            totals[key] += value
    # 开始了却没结束的一步（超时、中断）用量不明，整次未知
    if not steps or open_step:
        return None
    return {"input_tokens": totals["input"] + totals["write"], "output_tokens": totals["output"] + totals["reasoning"],
            "thinking_tokens": totals["reasoning"], "cache_read_tokens": totals["read"], "cache_write_tokens": totals["write"]}


def stop_process(proc):
    # The new session PID is its group ID; stop the entire group to avoid orphaned children.
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        try:
            return proc.communicate(timeout=2)
        finally:
            # Kill surviving descendants even if the parent has exited and closed its pipes.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    except subprocess.TimeoutExpired:
        return proc.communicate()


def cleanup_sessions(binary, stdout, env, workdir):
    was_interrupted = False
    try:
        deadline = time.monotonic() + 10
        for session in sorted(parse_events(stdout)[2]):
            remaining = deadline - time.monotonic()
            if remaining < 1:
                break
            try:
                subprocess.run([binary, "session", "delete", session], env=env, cwd=str(workdir),
                               capture_output=True, text=True, timeout=remaining)
            except (OSError, subprocess.TimeoutExpired):
                pass
    except KeyboardInterrupt:
        was_interrupted = True
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return was_interrupted


def attempt(binary, model, task, output, env, timeout, usages=None, trajectory=None, *, paid=False):
    workdir = Path(tempfile.mkdtemp(prefix="opencode-adapter-", dir=str(output)))
    proc = None
    stdout, stderr = "", ""
    reason, fatal = None, False
    try:
        # Keep the free route's database and logs separate from installed OpenCode state.
        if not paid:
            env = {**env, "XDG_DATA_HOME": str(workdir / "data")}
        proc = subprocess.Popen([binary, "run", "--pure", "-m", model if "/" in model else "opencode/" + model, "--format", "json"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, cwd=str(workdir), env=env, start_new_session=True)
        try:
            stdout, stderr = proc.communicate(input=PREAMBLE + task, timeout=timeout)
        except subprocess.TimeoutExpired:
            stdout, stderr = stop_process(proc)
            reason = "timeout"
        except KeyboardInterrupt:
            stdout, stderr = stop_process(proc)
            reason = "interrupted"
        except Exception:
            stdout, stderr = stop_process(proc)
            raise
        text, calls, sessions, error = parse_events(stdout, trajectory)
        if usages is not None:
            usages.append(step_usage(stdout))
        if reason is None:
            if error is not None or proc.returncode != 0:
                reason, fatal = classify((error or "") + "\n" + (stderr or ""), paid=paid)
            elif not text.strip():
                reason = "tool_use_rejected" if calls else "empty_response"
    finally:
        # Repeated communicate returns all output after timeout or interruption, including session IDs.
        if cleanup_sessions(binary, stdout, env, workdir):
            reason, fatal = "interrupted", False
    return text, calls, reason, fatal


def generate(request):
    response = {"protocol_version": 1, "state": "failed", "accepted": False}
    output = Path(request["output"]).resolve()
    output.mkdir(parents=True, exist_ok=True)

    def failed(reason, fatal, missing=None):
        response.update(reason=reason, fatal=fatal)
        if missing:
            response["missing_credential"] = missing
        write_trajectory(output, response.get("metadata"), response)
        stored = {k: v for k, v in response.items() if k != "metadata"}
        if "actual_model" in response.get("metadata", {}):
            for name in ("actual_model", "model_source", "model_attempts"):
                stored[name] = response["metadata"][name]
        (output / "status.json").write_text(json.dumps(stored), encoding="utf-8")
        return response

    options = request.get("options", {})
    try:
        paid = allow_paid(options) if isinstance(options, dict) else False
    except InvalidOptions as error:
        return failed(error.category, True)
    binary = os.environ.get("OPENCODE_BIN") or shutil.which("opencode") or str(Path.home() / ".opencode/bin/opencode")
    if not Path(binary).is_file():
        return failed("cli_not_found", True)
    binary = str(Path(binary).resolve())
    model = request.get("model") or DEFAULT_MODEL
    pattern = (r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._:/-]*)?"
               if paid else r"[A-Za-z0-9][A-Za-z0-9._-]*-free")
    valid_model = lambda value: isinstance(value, str) and re.fullmatch(pattern, value)
    if not isinstance(options, dict) or set(options) - {"fallback_models", "allow_paid"} or not valid_model(model):
        return failed("invalid_request", True)
    fallback = options.get("fallback_models", "")
    if not isinstance(fallback, str):
        return failed("invalid_request", True)
    candidates = [item.strip() for item in fallback.split(",")] if fallback else []
    if any(not valid_model(item) for item in candidates):
        return failed("invalid_request", True)
    models = list(dict.fromkeys([model, *candidates]))
    timeout = float(request.get("timeout", 180))
    if not math.isfinite(timeout) or timeout <= 0:
        return failed("invalid_request", True)
    task = Path(request["task_file"]).read_text(encoding="utf-8")
    env = nested_environment(os.environ)
    env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"share": "disabled", "autoupdate": False, "permission": {"*": "ask"}})
    started = time.monotonic()
    attempts, calls, usages = [], 0, []
    trajectory = Trajectory()
    reason, fatal = "timeout", False
    for candidate in models:
        remaining = timeout - (time.monotonic() - started)
        if remaining < 5:
            break
        attempt_started = time.monotonic()
        text, count, reason, fatal = attempt(binary, candidate, task, output, env, remaining, usages, trajectory, **({"paid": True} if paid else {}))
        calls += count
        attempts.append({"model": candidate, "reason": reason or "ok", "allow_paid": paid,
                         "elapsed_s": round(time.monotonic() - attempt_started, 2)})
        if reason is None:
            elapsed = round(time.monotonic() - started, 2)
            metadata = {"transport": "opencode_cli", "elapsed_s": elapsed, "served_model": candidate, "actual_model": candidate, "tool_calls_rejected": calls}
            metadata["model_source"] = "requested"
            metadata.update(trajectory.metadata())
            metadata["model_attempts"] = [
                {"requested_model": item["model"],
                 "state": "staged_for_review" if item["reason"] == "ok" else "failed",
                 **({"reason": item["reason"]} if item["reason"] != "ok" else {}),
                 "elapsed_s": item["elapsed_s"], "allow_paid": paid}
                for item in attempts]
            metadata["model_switch_count"] = len(attempts) - 1
            # 整次运行合计（含失败的备选模型）；任一次没报用量就整体省略
            if len(usages) == len(attempts) and all(usages):
                metadata["usage"] = {key: sum(item[key] for item in usages) for key in usages[0]}
            status = {"state": "staged_for_review", "accepted": False, "requested_model": model, **metadata, "attempts": attempts}
            status.pop("trajectory", None)
            write_trajectory(output, metadata, status)
            (output / "response.txt").write_text(text, encoding="utf-8")
            (output / "status.json").write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
            response.update(state="staged_for_review", response=text, metadata=metadata)
            return response
        if fatal or reason == "interrupted":
            break
    if not paid and reason != "interrupted" and any(item["reason"] == "payment_required" for item in attempts):
        reason, fatal = "payment_required", False
    if trajectory:
        response["metadata"] = trajectory.metadata()
    if attempts:
        response.setdefault("metadata", {}).update(
            actual_model=attempts[-1]["model"], model_source="requested",
            model_attempts=[{"requested_model": item["model"], "state": "failed",
                             "reason": item["reason"], "elapsed_s": item["elapsed_s"],
                             "allow_paid": paid} for item in attempts])
    return failed(reason, fatal, "opencode-login" if reason == "credential_missing" else None)


def main():
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("request too large")
        request = json.loads(raw)
        if not isinstance(request, dict) or request.get("protocol_version") != 1:
            raise ValueError("invalid protocol")
        result = generate(request)
    except (Exception, KeyboardInterrupt):
        result = {"protocol_version": 1, "state": "failed", "accepted": False, "reason": "invalid_request", "fatal": True}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["state"] == "staged_for_review" else 1


if __name__ == "__main__":
    sys.exit(main())
