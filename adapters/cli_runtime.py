"""Protocol entry point and bounded process I/O for the bundled CLI adapters."""

import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dispatcher_config import ConfigError, InvalidOptions, allow_paid, model_name, positive_timeout, workspace_options
from provider_process import MAX_BYTES, ProcessError, capture


def fail(reason, fatal=False):
    return {"state": "failed", "reason": reason, "fatal": fatal}


def upstream_failure(binary, diagnostic, *, paid=False):
    from opencode_adapter import classify

    if binary == "codebuddy" and re.search(
        r"\bmodel\s+\[[^\]\r\n]+\]\s+is not allowed for user type\b", diagnostic, re.IGNORECASE
    ):
        return fail("model_not_allowed")
    reason, fatal = classify(diagnostic, paid=paid)
    if reason == "credential_missing":
        return {**fail(reason, fatal), "missing_credential": binary + "-login"}
    return fail(reason, fatal)


def invoke(binary, args, task, timeout, cwd, env=None):
    executable = os.environ.get(binary.upper() + "_BIN") or binary
    # Resolve relative overrides before switching into the isolated directory.
    if os.path.dirname(executable):
        executable = os.path.abspath(executable)
    try:
        stdout, stderr, returncode = capture([executable, *args], task, timeout, env, cwd)
    except ProcessError as error:
        if error.category == "adapter_unavailable":
            if shutil.which(executable) is None:
                raise ProcessError("cli_not_found") from None
            raise ProcessError("cli_unavailable") from None
        raise
    return stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace"), returncode


def nested_environment(env):
    # Preserve the legacy marker for launchers that still recognize it.
    return dict(env, AGENT_USE_NESTED="1", AIW_NESTED="1")


def read_task(request):
    with Path(request["task_file"]).open("rb") as stream:
        task = stream.read(MAX_BYTES + 1)
    if len(task) > MAX_BYTES:
        raise ProcessError("input_limit")
    if not task.decode("utf-8").strip():
        raise ProcessError("invalid_request")
    return task


def request_inputs(request, allowed):
    options = request.get("options", {})
    if not isinstance(options, dict) or set(options) - allowed - {"allow_paid"}:
        raise ProcessError("unsupported_options")
    allow_paid(options)
    model = request.get("model")
    if model is not None:
        model_name(model)
        if model.startswith("-"):
            raise ProcessError("invalid_model")
    return read_task(request), model, positive_timeout(request["timeout"]), options


def interrupted(_signal, _frame):
    raise KeyboardInterrupt


def main(generate):
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ProcessError("input_limit")
        reply = generate(json.loads(raw))
    except InvalidOptions as error:
        reply = fail(error.category, True)
    except ProcessError as error:
        reply = fail(error.category, error.category == "cli_not_found")
    except KeyboardInterrupt:
        reply = fail("interrupted", True)
    except (ConfigError, ValueError, KeyError, TypeError, AttributeError, OSError):
        reply = fail("invalid_request", True)
    print(json.dumps({"protocol_version": 1, "accepted": False, **reply}, ensure_ascii=False))
