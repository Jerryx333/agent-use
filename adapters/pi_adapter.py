#!/usr/bin/env python3
"""Run either Pi or Oh My Pi using the dispatcher workspace modes."""

import json
from pathlib import Path
import sys
import tempfile

from cli_runtime import allow_paid, fail, invoke, main, request_inputs, upstream_failure, workspace_options

EFFORTS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")
READ_TOOLS = {"pi": "read,grep,find,ls", "omp": "read,grep,glob"}


def final_message(stdout):
    fallback = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "agent_end":
            messages = event.get("messages")
            if isinstance(messages, list):
                fallback = next((message for message in reversed(messages)
                                 if isinstance(message, dict) and message.get("role") == "assistant"), None)
        elif event.get("type") == "message_end":
            message = event.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                fallback = message
    return fallback or {}


def generate(edition, request):
    cwd, access = workspace_options(request.get("workdir"), request.get("access", "none"))
    task, model, timeout, options = request_inputs(request, {"effort"})
    effort = options.get("effort", "medium")
    if effort not in EFFORTS:
        return fail("invalid_effort", True)
    args = ["-p", "--no-session", "--mode", "json", "--thinking", effort,
            "--no-extensions", "--no-skills"]
    if model is not None:
        args += ["--model", model]
    if edition == "pi":
        args += ["--no-prompt-templates", "--no-approve", "--no-mcp"]
    else:
        args += ["--no-lsp", "--no-title", "--max-time", f"{timeout:g}s"]
        if cwd == str(Path.home().resolve()):
            args += ["--allow-home"]
        if access == "rw":
            args += ["--auto-approve"]
    if access == "none":
        args += ["--no-tools"]
    elif access == "ro":
        args += ["--tools", READ_TOOLS[edition]]
    with tempfile.TemporaryDirectory(prefix="agent-use-pi-") as temporary:
        stdout, stderr, code = invoke(edition, args, task, timeout, cwd or temporary)
    message = final_message(stdout)
    content = message.get("content")
    text = "".join(part["text"] for part in content
                   if isinstance(part, dict) and part.get("type") == "text"
                   and isinstance(part.get("text"), str)) if isinstance(content, list) else ""
    if code or message.get("stopReason") != "stop" or not text.strip():
        if "No API key found for the selected model." in stderr:
            return {**fail("credential_missing", True), "missing_credential": edition + "-login"}
        return upstream_failure(edition, stdout + "\n" + stderr, paid=allow_paid(options))
    reported_model = message.get("model")
    reply = {"state": "staged_for_review", "response": text}
    if isinstance(reported_model, str):
        reply["metadata"] = {"actual_model": reported_model}
    return reply


if __name__ == "__main__":
    main(lambda request: generate(sys.argv[1], request))
