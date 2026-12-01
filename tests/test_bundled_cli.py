"""Exercise the bundled registrations against local fake executables."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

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
    sys.exit("No API key found for the selected model.")
if scenario == "rate":
    sys.exit("HTTP 429")
if scenario == "quota":
    sys.exit("Daily quota exhausted")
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
'''


class BundledCLITests(unittest.TestCase):
    providers = ("pi", "omp")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.task = self.root / "task.txt"
        self.task.write_text("--literal task")
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "marker").touch()
        self.fake = self.root / "fake"
        self.fake.write_text("#!" + sys.executable + "\n" + FAKE)
        self.fake.chmod(0o700)
        self.registry = json.loads((ROOT / "config/dispatcher.json").read_text())

    def invoke(self, provider, scenario="success", access="none", **overrides):
        spec = self.registry["providers"][provider]
        command = [arg.replace("{python}", sys.executable).replace("{config_dir}", str(ROOT / "config"))
                   for arg in spec["command"]]
        model = spec["default_model"]
        request = {"task_file": str(self.task), "model": model, "timeout": 0.2 if scenario == "timeout" else 4,
                   "access": access, "workdir": str(self.work) if access != "none" else None,
                   "options": spec["options"], **overrides}
        executable = self.root / "missing" if scenario == "missing" else self.fake
        environment = dict(os.environ, FAKE_SCENARIO=scenario, FAKE_PROVIDER=provider, FAKE_ACCESS=access)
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

    def test_catalog_loads_bundled_registry(self):
        output = subprocess.check_output([sys.executable, "-B", str(ROOT / "scripts/agent_use.py"),
                                          "list", "--config", str(ROOT / "config/dispatcher.json")])
        catalog = json.loads(output)
        bundled = (*self.providers, "codex", "claude", "opencode", "opencode-acp")
        self.assertLessEqual(set(bundled), {entry["provider"] for entry in catalog["providers"]})
        for provider in bundled:
            self.assertEqual(self.registry["profiles"][provider + "-only"], [provider])
            self.assertIs(self.registry["providers"][provider]["enabled"], True)
