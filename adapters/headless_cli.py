"""Run a single tool-free JSON request on the official headless CLIs."""

import json
from pathlib import Path
import tempfile

from cli_runtime import fail, invoke, upstream_failure


def run(binary, task, timeout, model, *, effort=None, env=None):
    qoder = binary == "qodercli"
    args = ["-p", "-o" if qoder else "--output-format", "json",
            "--tools", "", "--permission-mode", "dont_ask" if qoder else "dontAsk",
            "--strict-mcp-config",
            "--setting-sources", "", "--settings", '{"disableAllHooks":true}',
            "--no-session-persistence", "--max-turns", "1"]
    if model is not None:
        args += ["--model", model]
    if effort is not None:
        args += ["--reasoning-effort" if qoder else "--effort", effort]
    with tempfile.TemporaryDirectory(prefix="agent-use-headless-") as temporary:
        cwd = Path(temporary).resolve()
        mcp_config = '{"mcpServers":{}}'
        if qoder:
            config_path = cwd / "mcp.json"
            config_path.write_text(mcp_config, encoding="utf-8")
            mcp_config = str(config_path)
        args += ["--mcp-config", mcp_config]
        stdout, stderr, code = invoke(binary, args, task, timeout, cwd, env)
    try:
        result = json.loads(stdout)
    except ValueError:
        result = None
    if (not code and isinstance(result, dict) and result.get("type") == "result"
            and result.get("is_error") is False and result.get("subtype") == "success"):
        text = result.get("result")
        if isinstance(text, str) and text.strip():
            return {"state": "staged_for_review", "response": text}
        return fail("empty_response")
    return upstream_failure(binary, stdout + "\n" + stderr)
