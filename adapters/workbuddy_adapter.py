#!/usr/bin/env python3
"""Adapt the public CodeBuddy CLI for international and China routes."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sys
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cli_runtime import ProcessError, allow_paid, fail, main, request_inputs, workspace_options
from headless_cli import run

CN_POOL = ("hy4-preview", "hy3")
INTL_POOL = ("deepseek-v4.1-flash", *CN_POOL)
MARGIN_SECONDS = 60
WINDOW = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d")


def free_schedule(options):
    zone = ZoneInfo(options.get("free_timezone", "Asia/Shanghai"))
    expiration = options.get("free_until", "")
    until = datetime.fromisoformat(expiration) if expiration != "" else None
    if until is not None and until.utcoffset() is None:
        raise ValueError
    windows = []
    for window in options.get("free_windows", "23:00-08:00").split(","):
        window = window.strip()
        if not WINDOW.fullmatch(window):
            raise ValueError
        start, end = (datetime.strptime(value, "%H:%M").time() for value in window.split("-"))
        if start == end:
            raise ValueError
        windows.append((start, end))
    return zone, until, windows


def free_gate(schedule, now, timeout):
    zone, until, windows = schedule
    if until is not None and now >= until:
        return "promotion_expired"
    spans = []
    today = now.astimezone(zone).date()
    for start, end in windows:
        for offset in (-1, 0, 1):
            day = today + timedelta(days=offset)
            first = datetime.combine(day, start, zone).astimezone(timezone.utc)
            last = datetime.combine(day + timedelta(days=end < start), end, zone).astimezone(timezone.utc)
            spans.append((first, last))
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    required = now + timedelta(seconds=timeout + MARGIN_SECONDS)
    for start, end in merged:
        if until is not None:
            end = min(end, until)
        if start <= now < end and required <= end:
            return None
    return "outside_free_window"


def generate(edition, request):
    _, access = workspace_options(request.get("workdir"), request.get("access", "none"))
    if access != "none":
        return fail("invalid_access", True)
    cn = edition == "cn"
    allowed = {"effort", "fallback_models"}
    if cn:
        allowed |= {"free_timezone", "free_windows", "free_until"}
    task, model, timeout, options = request_inputs(request, allowed)
    paid = allow_paid(options)
    if cn:
        try:
            schedule = free_schedule(options)
        except (AttributeError, OSError, TypeError, ValueError, ZoneInfoNotFoundError):
            return fail("free_window_invalid", True)
    pool = CN_POOL if cn else INTL_POOL
    effort = options.get("effort", "high" if cn else "max")
    if effort not in (("high",) if cn else ("minimal", "low", "medium", "high", "xhigh", "max")):
        return fail("invalid_effort", True)
    if cn and not paid and model not in pool:
        return fail("model_not_allowed", True)
    fallback = options.get("fallback_models", ",".join(pool))
    if not isinstance(fallback, str):
        return fail("invalid_fallback_models", True)
    backups = fallback.split(",") if fallback else []
    valid_backup = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*").fullmatch if paid else pool.__contains__
    if len(set(backups)) != len(backups) or any(not valid_backup(candidate) for candidate in backups):
        return fail("invalid_fallback_models", True)
    candidates = [model]
    if paid or model in pool:
        candidates += [candidate for candidate in backups if candidate != model]
    env = dict(os.environ, CODEBUDDY_INTERNET_ENVIRONMENT="internal" if cn else "public")
    home_var = "WORKBUDDY_CN_HOME" if cn else "WORKBUDDY_HOME"
    home_override = os.environ.get(home_var)
    if home_override is not None and not Path(home_override).is_absolute():
        return {**fail("invalid_options", True), "detail": f"{home_var} must be an absolute path."}
    home = Path(home_override) if home_override is not None else Path.home()
    home_label = home_var if home_override is not None else "HOME"
    if cn and home_override is None:
        home = home / ".local/share/agent-use/workbuddy-cn-home"
        home_label = "~/.local/share/agent-use/workbuddy-cn-home"
    try:
        readable = home.is_dir() and os.access(home, os.R_OK | os.X_OK)
    except (OSError, ValueError):
        readable = False
    if not readable:
        return {**fail("credential_missing", True),
                "missing_credential": "WorkBuddy login. See docs/guide.md",
                "detail": f"Ensure {home_label} points to a readable directory, then start CodeBuddy "
                          "with that HOME and enter /login. See docs/guide.md."}
    env["HOME"] = str(home)
    deadline = time.monotonic() + timeout
    attempts = []
    reply = None
    for candidate in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            reply = fail("timeout")
            break
        if cn and not paid and candidate == "hy4-preview":
            reason = free_gate(schedule, datetime.now(timezone.utc), remaining)
            if reason:
                attempts.append({"requested_model": candidate, "state": "skipped", "reason": reason})
                if reply is None:
                    reply = fail(reason)
                continue
        try:
            reply = run("codebuddy", task, remaining, candidate, effort=effort, env=env, paid=paid)
        except ProcessError as error:
            reply = fail(error.category, error.category == "cli_not_found")
        attempt = {"requested_model": candidate, "state": reply["state"]} if candidate else {"state": reply["state"]}
        if "reason" in reply:
            attempt["reason"] = reply["reason"]
        attempts.append(attempt)
        if reply.get("reason") not in {"quota_exhausted", "model_not_allowed"}:
            break
    metadata = reply.setdefault("metadata", {})
    metadata["model_attempts"] = attempts
    metadata["model_source"] = "reported" if "actual_model" in metadata else "requested"
    for step in reversed(attempts):
        if step["state"] != "skipped":
            metadata.setdefault("actual_model", step.get("requested_model"))
            break
    if metadata.get("actual_model") is None and model is None:
        metadata["model_source"] = "cli_default"
    if reply["state"] == "staged_for_review" and candidate is not None:
        reply["metadata"]["selected_model"] = candidate
    reply["metadata"]["model_switch_count"] = max(0, len(attempts) - 1)
    return reply


if __name__ == "__main__":
    main(lambda request: generate(sys.argv[1], request))
