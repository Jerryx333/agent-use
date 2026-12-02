"""Verify the native agy route with offline process fixtures."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "adapters/antigravity_adapter.py"

FAKE_AGY = r'''
import json
import os
from pathlib import Path
import sys
import time

args = sys.argv[1:]
for flag, value in {"--input-format": "stream-json", "--output-format": "stream-json",
                    "--model": "gemini-4-hydrogen-low",
                    "--log-file": "/dev/null"}.items():
    assert args[args.index(flag) + 1] == value
assert {"--sandbox", "--disable-slash-commands", "--print-timeout"} <= set(args)
assert "--mode" not in args
assert not list(Path.cwd().iterdir())
assert "ANTIGRAVITY_API_KEY" not in os.environ
message = json.loads(sys.stdin.read())
assert message["event"] == "user"
assert message["message"]["content"].endswith("\n--literal task")
home = Path.home()
scenario = (home / "scenario").read_text()
if scenario == "print-timeout":
    (home / "print-timeout").write_text(args[args.index("--print-timeout") + 1])
    print(json.dumps({"event": "result", "result": {"status": "ERROR",
                     "error": {"message": "Print timed out"}}}), flush=True)
    sys.exit(1)
calls = home / "calls"
with calls.open("a") as stream:
    print(args[args.index("--model") + 1], file=stream)
if scenario in ("tool", "subagent"):
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "discard me"}}), flush=True)
    print(json.dumps({"event": "step_update", "step_update": {"step_type": scenario}}), flush=True)
    time.sleep(30)
if scenario == "timeout":
    for _ in range(10):
        print(json.dumps({"event": "step_update"}))
    print(json.dumps({"event": "init", "content": "--literal task"}), flush=True)
    print(json.dumps({"event": "--literal task"}), flush=True)
    print(json.dumps({"event": "step_update", "step_update": {"content": "private text"}}), flush=True)
    time.sleep(30)
if scenario in ("invalid-model-stderr", "invalid-model-stream"):
    error = (
        'invalid model selection (--model "gemini-4-hydrogen-low" --effort ""): '
        'model is not recognized; available models: '
        'gemini-4-hydrogen-medium, gemini-4-hydrogen-high, gemini-4-hydrogen-xhigh'
    )
    if scenario == "invalid-model-stderr":
        sys.exit(error)
    print(json.dumps({"event": "result", "result": {"status": "ERROR",
                     "error": {"message": error}}}))
    sys.exit(1)
if scenario == "quota":
    sys.exit("Daily quota exhausted")
if scenario == "payment":
    sys.exit("HTTP 402 Payment required")
if scenario == "auth":
    sys.exit("Not signed in")
if scenario in ("capacity", "always-capacity"):
    if scenario == "always-capacity" or len(calls.read_text().splitlines()) < 3:
        print(json.dumps({"event": "result", "result": {"status": "ERROR",
                         "error": {"code": 503, "message": "Unavailable"}}}))
        sys.exit(1)
print(json.dumps({"event": "result", "result": {"status": "SUCCESS",
                 "response": "  " if scenario == "empty" else "offline answer"}}), flush=True)
if scenario == "inherited-stdout":
    import subprocess

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    (home / "child-pid").write_text(str(child.pid))
'''


@unittest.skipUnless(os.name == "posix", "native agy uses POSIX process controls")
class AntigravityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.agy = self.bin / "fake-agy"
        self.agy.write_text(f"#!{sys.executable}\n" + FAKE_AGY)
        self.agy.chmod(0o700)
        # Flag any attempt to list external processes.
        self.ps = self.bin / "ps"
        self.ps.write_text('#!/bin/sh\ntouch "$HOME/ps-called"\nexit 1\n')
        self.ps.chmod(0o700)
        self.task = self.home / "task"
        self.task.write_text("--literal task")
        self.env = dict(os.environ, HOME=str(self.home), TMPDIR=str(self.home),
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        ANTIGRAVITY_CLI_PATH=str(self.agy), ANTIGRAVITY_API_KEY="fixture-placeholder")

    def run_adapter(self, scenario, timeout=5, **overrides):
        (self.home / "scenario").write_text(scenario)
        request = {"task_file": str(self.task), "timeout": timeout, **overrides}
        run = subprocess.run([sys.executable, "-B", str(ADAPTER)], input=json.dumps(request),
                             capture_output=True, text=True, env=self.env, timeout=timeout + 3)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = json.loads(run.stdout)
        self.assertEqual(result["protocol_version"], 1)
        self.assertIs(result["accepted"], False)
        return result

    def test_success(self):
        result = self.run_adapter("success")
        self.assertEqual(result["state"], "staged_for_review")
        self.assertEqual(result["response"], "offline answer")
        self.assertFalse((self.home / "ps-called").exists())

    def test_result_finishes_with_inherited_stdout_open(self):
        start = time.monotonic()
        result = self.run_adapter("inherited-stdout", timeout=6)
        self.assertEqual(result["state"], "staged_for_review", result)
        self.assertEqual(result["response"], "offline answer")
        self.assertLess(time.monotonic() - start, 4)
        self.assertTrue((self.home / "child-pid").is_file())

    def test_print_timeout_leaves_cleanup_budget(self):
        for timeout, expected in ((20, "4s"), (5, "1s")):
            with self.subTest(timeout=timeout):
                self.assertEqual(self.run_adapter("print-timeout", timeout)["reason"], "timeout")
                self.assertEqual((self.home / "print-timeout").read_text(), expected)

    def test_registered_profile_and_tool_policy(self):
        config = json.loads((ROOT / "config/dispatcher.json").read_text())
        self.assertEqual(config["providers"]["antigravity"]["timeout"], 300)
        (self.home / "scenario").write_text("success")
        command = [sys.executable, "-B", str(ROOT / "scripts/run_agent.py"), str(self.task),
                   str(self.home / "run"), "--config", str(ROOT / "config/dispatcher.json"),
                   "--profile", "antigravity-only", "--expect-exact", "offline answer"]
        rejected = subprocess.run([*command, "--require-no-tools"], env=self.env,
                                  capture_output=True, text=True, timeout=5)
        self.assertEqual(rejected.returncode, 1)
        self.assertIn("does not guarantee disabled tools", rejected.stderr)
        self.assertFalse((self.home / "calls").exists())
        run = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["state"], "staged_for_review")

    def test_empty_reply(self):
        self.assertEqual(self.run_adapter("empty")["reason"], "empty_response")

    def test_terminates_for_tools_and_subagents(self):
        for event in ("tool", "subagent"):
            with self.subTest(event=event):
                start = time.monotonic()
                result = self.run_adapter(event)
                self.assertLess(time.monotonic() - start, 5)
                self.assertEqual(result["reason"], "unexpected_tool_use")
                self.assertNotIn("response", result)

    def test_quota_payment_and_login_classification(self):
        for scenario, reason in (("quota", "quota_exhausted"), ("payment", "payment_required"),
                                 ("auth", "auth_failed")):
            with self.subTest(scenario=scenario):
                self.assertEqual(self.run_adapter(scenario)["reason"], reason)
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 3)

    def test_capacity_retries_same_model_and_stops_after_two_retries(self):
        for scenario, expected in (("capacity", "staged_for_review"), ("always-capacity", "failed")):
            with self.subTest(scenario=scenario):
                calls = self.home / "calls"
                calls.unlink(missing_ok=True)
                result = self.run_adapter(scenario, timeout=20)
                self.assertEqual(result["state"], expected)
                if expected == "failed":
                    self.assertEqual(result["reason"], "capacity_unavailable")
                self.assertEqual(calls.read_text().splitlines(), ["gemini-4-hydrogen-low"] * 3)

    def test_invalid_model_reports_available_models(self):
        for scenario in ("invalid-model-stderr", "invalid-model-stream"):
            with self.subTest(scenario=scenario):
                result = self.run_adapter(scenario)
                self.assertEqual(result["reason"], "model_unavailable")
                self.assertEqual(
                    result["detail"],
                    "Available models: gemini-4-hydrogen-medium, gemini-4-hydrogen-high, gemini-4-hydrogen-xhigh",
                )

    def test_missing_cli(self):
        self.agy.unlink()
        result = self.run_adapter("success")
        self.assertEqual(result["reason"], "cli_not_found")
        self.assertIs(result["fatal"], True)

    def test_timeout(self):
        (self.home / "scenario").write_text("timeout")
        command = [sys.executable, "-B", str(ROOT / "scripts/run_agent.py"), str(self.task),
                   str(self.home / "run"), "--order", "antigravity", "--timeout", "5",
                   "--config", str(ROOT / "config/dispatcher.json")]
        run = subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=12)
        self.assertEqual(run.returncode, 1, run.stderr)
        status = json.loads((self.home / "run" / "status.json").read_text())
        attempt = status["attempts"][0]
        self.assertEqual(attempt["reason"], "timeout")
        self.assertEqual(attempt["detail"], "agy events before timeout: " + ", ".join(
            ["step_update"] * 5 + ["init", "other", "step_update"]))

    def test_unavailable_lock_is_reported_before_starting_agy(self):
        cache = self.home / ".cache/agent-use"
        cache.mkdir(parents=True)
        (cache / "antigravity-native.lock").mkdir()
        self.assertEqual(self.run_adapter("success")["reason"], "lock_unavailable")
        self.assertFalse((self.home / "calls").exists())

    def test_lock_wait_uses_the_same_deadline(self):
        import fcntl

        cache = self.home / ".cache/agent-use"
        cache.mkdir(parents=True)
        with (cache / "antigravity-native.lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.run_adapter("success", timeout=0.5)["reason"], "timeout")
            self.assertFalse((self.home / "calls").exists())
        self.assertEqual(self.run_adapter("success")["state"], "staged_for_review")

    @unittest.skipIf(os.geteuid() == 0, "root can write read-only files")
    def test_read_only_lock_still_serializes_calls(self):
        import fcntl

        cache = self.home / ".cache/agent-use"
        cache.mkdir(parents=True)
        lock_path = cache / "antigravity-native.lock"
        lock_path.touch(mode=0o400)
        with lock_path.open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.run_adapter("success", timeout=0.5)["reason"], "timeout")
            self.assertFalse((self.home / "calls").exists())
        self.assertEqual(self.run_adapter("success")["state"], "staged_for_review")


if __name__ == "__main__":
    unittest.main()
