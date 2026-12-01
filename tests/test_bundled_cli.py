"""Exercise the bundled registrations against local fake executables."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "adapters"))
from workbuddy_adapter import free_gate, free_schedule

FAKE = '''
import json
import os
from pathlib import Path
import sys
import time

args = sys.argv[1:]
scenario = os.environ["FAKE_SCENARIO"]
provider = os.environ["FAKE_PROVIDER"]
if scenario == "timeout":
    time.sleep(30)
if scenario == "auth":
    if provider in ("pi", "omp"):
        sys.exit("No API key found for the selected model.")
    if provider == "workbuddy":
        print(json.dumps([{"type": "result", "subtype": "error", "is_error": True,
                           "result": "Authentication required. Please use /login"}]))
        sys.exit(0)
    sys.exit("Not logged in. Please run /login")
if scenario == "oversized":
    sys.stdout.write("x" * (4 * 1024 * 1024 + 1))
    sys.exit(0)
if scenario == "rate":
    sys.exit("HTTP 429")
if scenario == "quota":
    sys.exit("Daily quota exhausted")
if provider in ("pi", "omp"):
    access = os.environ["FAKE_ACCESS"]
    assert "--literal task" not in args
    assert sys.stdin.read() == "--literal task"
    if access == "none":
        assert "--no-tools" in args and not list(Path.cwd().iterdir())
    else:
        assert Path("marker").is_file() and "--no-tools" not in args
        if access == "ro":
            assert args[args.index("--tools") + 1] in ("read,grep,find,ls", "read,grep,glob")
        else:
            assert "--tools" not in args
            assert ("--auto-approve" in args) == (provider == "omp")
    assert ("--model" in args) == (scenario == "explicit_model")
    assert "--no-session" in args and "--no-extensions" in args and "--no-skills" in args
    print(json.dumps({"type": "agent_end", "messages": [{"role": "assistant", "stopReason": "stop",
         "content": [{"type": "text", "text": "offline answer"}]}]}))
else:
    task = sys.stdin.read()
    assert task == ("Explain quota and HTTP 429" if scenario in ("array_prompt", "array_failure") else "--literal task")
    mcp_config = args[args.index("--mcp-config") + 1]
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--setting-sources") + 1] == ""
    assert json.loads(args[args.index("--settings") + 1])["disableAllHooks"]
    assert {"-p", "--strict-mcp-config", "--no-session-persistence"} <= set(args)
    assert args[args.index("--max-turns") + 1] == "1"
    if provider == "qoder":
        config_path = Path(mcp_config)
        assert config_path.is_absolute() and config_path.parent == Path.cwd()
        assert list(Path.cwd().iterdir()) == [config_path]
        assert json.loads(config_path.read_text()) == {"mcpServers": {}}
        assert args[args.index("-o") + 1] == "json"
        assert args[args.index("--permission-mode") + 1] == "dont_ask"
    else:
        assert not list(Path.cwd().iterdir())
        assert json.loads(mcp_config) == {"mcpServers": {}}
        assert args[args.index("--output-format") + 1] == "json"
        assert args[args.index("--permission-mode") + 1] == "dontAsk"
        assert args[args.index("--effort") + 1] == ("high" if provider.endswith("-cn") else "max")
        assert os.environ["CODEBUDDY_INTERNET_ENVIRONMENT"] == ("internal" if provider.endswith("-cn") else "public")
        if scenario == "rotate" and args[args.index("--model") + 1] != "hy3":
            if args[args.index("--model") + 1] == "hy4-preview":
                sys.exit("400 model [hy4-preview] is not allowed for user type [personal_free_user]")
            sys.exit("Daily quota exhausted")
    assert os.environ["HOME"] == os.environ["FAKE_EXPECTED_HOME"]
    result = {"type": "result", "subtype": "success", "is_error": False, "result": "offline answer"}
    if scenario in ("array", "array_prompt", "array_failure", "array_denied"):
        events = [{"type": "result", "is_error": True, "result": "Daily quota exhausted"},
                  {"type": "user", "message": task}]
        if scenario == "array_failure":
            result.update(subtype="error", is_error=True, result="Service unavailable")
        if scenario == "array_denied":
            result.update(subtype="error", is_error=True,
                          result="400 model [hy3] is not allowed for user type [personal_free_user]")
        print(json.dumps([*events, result, {"type": "system"}]))
    else:
        print(json.dumps(result))
'''


class BundledCLITests(unittest.TestCase):
    providers = ("pi", "omp", "workbuddy", "workbuddy-cn", "qoder")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cn_home = self.root / ".local/share/agent-use/workbuddy-cn-home"
        self.cn_home.mkdir(parents=True)
        self.task = self.root / "task.txt"
        self.task.write_text("--literal task")
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "marker").touch()
        self.fake = self.root / "fake"
        self.fake.write_text("#!" + sys.executable + "\n" + FAKE)
        self.fake.chmod(0o700)
        self.registry = json.loads((ROOT / "config/dispatcher.json").read_text())

    def invoke(self, provider, scenario="success", access="none", env_overrides=None, **overrides):
        spec = self.registry["providers"][provider]
        command = [arg.replace("{python}", sys.executable).replace("{config_dir}", str(ROOT / "config"))
                   for arg in spec["command"]]
        model = "hy3" if provider == "workbuddy-cn" else spec["default_model"]
        request = {"task_file": str(self.task), "model": model, "timeout": 0.2 if scenario == "timeout" else 4,
                   "access": access, "workdir": str(self.work) if access != "none" else None,
                   "options": spec["options"], **overrides}
        executable = self.root / "missing" if scenario == "missing" else self.fake
        environment = dict(os.environ, HOME=str(self.root), FAKE_SCENARIO=scenario,
                           FAKE_PROVIDER=provider, FAKE_ACCESS=access)
        environment.pop("WORKBUDDY_HOME", None)
        environment.pop("WORKBUDDY_CN_HOME", None)
        environment.update(env_overrides or {})
        home = {"workbuddy": environment.get("WORKBUDDY_HOME", str(self.root)),
                "workbuddy-cn": environment.get("WORKBUDDY_CN_HOME", str(self.cn_home))}
        environment["FAKE_EXPECTED_HOME"] = home.get(provider, str(self.root))
        environment[spec["env_names"][0]] = str(executable)
        result = subprocess.run(command, env=environment, input=json.dumps(request), encoding="utf-8",
                                capture_output=True, check=True, timeout=8)
        return json.loads(result.stdout)

    def test_fake_cli_success_and_failures(self):
        for provider in self.providers:
            for scenario, reason in (("success", None), ("auth", "credential_missing"),
                                     ("rate", "rate_limited"), ("quota", "quota_exhausted"),
                                     ("timeout", "timeout"), ("missing", "cli_not_found")):
                with self.subTest(provider=provider, scenario=scenario):
                    result = self.invoke(provider, scenario)
                    self.assertIs(result["accepted"], False)
                    if reason:
                        self.assertEqual(result.get("reason"), reason)
                    else:
                        self.assertEqual(result.get("response"), "offline answer")
            with self.subTest(provider=provider, scenario="invalid"):
                self.assertEqual(self.invoke(provider, options={"unexpected": True})["reason"], "unsupported_options")

    def test_pi_modes_and_model_override(self):
        for provider in ("pi", "omp"):
            for access in ("ro", "rw"):
                with self.subTest(provider=provider, access=access):
                    result = self.invoke(provider, "explicit_model", access=access, model="test-model")
                    self.assertEqual(result.get("response"), "offline answer")

    def test_headless_result_arrays(self):
        self.assertEqual(self.invoke("workbuddy", "array").get("response"), "offline answer")
        self.task.write_text("Explain quota and HTTP 429")
        self.assertEqual(self.invoke("workbuddy", "array_prompt").get("response"), "offline answer")
        self.assertEqual(self.invoke("workbuddy", "array_failure").get("reason"), "upstream_failed")
        self.task.write_text("--literal task")
        denied = self.invoke("workbuddy-cn", "array_denied")
        self.assertEqual(denied.get("reason"), "model_not_allowed")
        self.assertIs(denied.get("fatal"), False)

    def test_workbuddy_login_homes(self):
        override = self.root / "override"
        override.mkdir()
        for provider, name in (("workbuddy", "WORKBUDDY_HOME"), ("workbuddy-cn", "WORKBUDDY_CN_HOME")):
            with self.subTest(provider=provider):
                self.assertIn(name, self.registry["providers"][provider]["env_names"])
                reply = self.invoke(provider, env_overrides={name: str(override)})
                self.assertEqual(reply.get("response"), "offline answer")
                for relative in ("private-dir", "~/private-dir", ""):
                    reply = self.invoke(provider, env_overrides={name: relative})
                    self.assertEqual(reply["reason"], "invalid_options")
                    self.assertIs(reply["fatal"], True)
                    self.assertIn(name, reply["detail"])
                    self.assertNotIn("private-dir", reply["detail"])
                private = self.root / "private-dir"
                for existing in (False, True):
                    if existing:
                        if os.geteuid() == 0:
                            continue
                        private.mkdir(mode=0)
                    try:
                        reply = self.invoke(provider, env_overrides={name: str(private)})
                        self.assertEqual(reply["reason"], "credential_missing")
                        self.assertIs(reply["fatal"], True)
                        self.assertIn(name, reply["detail"])
                        self.assertNotIn(str(private), reply["detail"])
                    finally:
                        if existing:
                            private.chmod(0o700)
                            private.rmdir()
        self.cn_home.rmdir()
        missing = self.invoke("workbuddy-cn")
        self.assertEqual(missing.get("reason"), "credential_missing")
        self.assertIs(missing.get("fatal"), True)
        self.assertIn("/login", missing["detail"])
        self.assertIn("~/.local/share/agent-use/workbuddy-cn-home", missing["detail"])
        self.assertNotIn(str(self.root), missing["detail"])

    def test_workbuddy_rotation_and_cn_validation(self):
        reply = self.invoke("workbuddy", "rotate")
        self.assertEqual(reply["metadata"]["selected_model"], "hy3")
        self.assertEqual(reply["metadata"]["model_switch_count"], 2)
        self.assertEqual([step.get("reason") for step in reply["metadata"]["model_attempts"]],
                         ["quota_exhausted", "model_not_allowed", None])
        for scenario, reason in (("rate", "rate_limited"), ("timeout", "timeout"), ("oversized", "output_limit")):
            with self.subTest(scenario=scenario):
                reply = self.invoke("workbuddy", scenario)
                self.assertEqual(reply["reason"], reason)
                self.assertEqual(reply["metadata"]["model_attempts"], [
                    {"requested_model": "deepseek-v4.1-flash", "state": "failed", "reason": reason},
                ])
        self.assertEqual(self.invoke("workbuddy-cn", model="paid-model")["reason"], "model_not_allowed")
        self.assertEqual(self.invoke("workbuddy-cn", options={"effort": "max"})["reason"], "invalid_effort")
        reply = self.invoke("workbuddy-cn", model="hy4-preview", options={
            "free_until": "2026-01-01T00:00:00+08:00"})
        self.assertEqual(reply["metadata"]["model_attempts"][0]["reason"], "promotion_expired")
        self.assertEqual(reply["metadata"]["selected_model"], "hy3")

    def test_free_window_budget_and_expiry(self):
        gate = lambda options, now, timeout: free_gate(free_schedule(options), now, timeout)
        at = lambda hour, minute: datetime(2026, 12, 1, hour, minute, tzinfo=timezone.utc)
        self.assertIsNone(gate({}, at(15, 0), 100))
        self.assertIsNone(gate({"free_windows": "23:00-08:00, 12:00-13:00 "}, at(4, 0), 100))
        self.assertEqual(gate({}, at(14, 59), 1), "outside_free_window")
        self.assertEqual(gate({}, at(23, 59), 1), "outside_free_window")
        self.assertEqual(gate({"free_until": "2026-12-01T23:01:00+08:00"},
                                   at(15, 0), 1), "outside_free_window")


    def test_catalog_loads_bundled_registry(self):
        output = subprocess.check_output([sys.executable, "-B", str(ROOT / "scripts/agent_use.py"),
                                          "list", "--config", str(ROOT / "config/dispatcher.json")])
        catalog = json.loads(output)
        bundled = (*self.providers, "codex", "claude", "opencode", "opencode-acp")
        self.assertLessEqual(set(bundled), {entry["provider"] for entry in catalog["providers"]})
        for provider in bundled:
            self.assertEqual(self.registry["profiles"][provider + "-only"], [provider])
            self.assertIs(self.registry["providers"][provider]["enabled"], True)
