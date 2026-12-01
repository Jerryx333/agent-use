"""Exercise paid opt-in with local fixtures and mocked provider processes."""

from datetime import datetime, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import test_acp_adapter
import test_adapters
import test_bundled_cli
import agent_use
import opencode_adapter
import dispatcher_config
import run_agent
import workbuddy_adapter


class PaidOptionTests(unittest.TestCase):
    def fixture(self, case):
        fixture = case()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        return fixture

    def test_registry_and_request_overrides(self):
        registry = dispatcher_config.load_config(ROOT / "config/dispatcher.json")
        for provider in ("codex", "claude", "opencode", "opencode-acp", "workbuddy",
                         "workbuddy-cn", "qoder", "pi", "omp"):
            with self.subTest(provider=provider):
                spec = registry["providers"][provider]
                route = dispatcher_config.resolve(registry, requested=[provider])[0]
                self.assertIs(route["options"]["allow_paid"], False)
                for paid in (True, False):
                    spec["options"]["allow_paid"] = not paid
                    request = {"provider": provider, "options": {"allow_paid": paid}}
                    route = dispatcher_config.resolve(registry, requested=[request])[0]
                    self.assertIs(route["options"]["allow_paid"], paid)
                for invalid in (0, "true", None, []):
                    request["options"]["allow_paid"] = invalid
                    with self.assertRaises(dispatcher_config.InvalidOptions):
                        dispatcher_config.resolve(registry, requested=[request])
        spec["options"]["allow_paid"] = "false"
        with self.assertRaises(dispatcher_config.InvalidOptions):
            dispatcher_config.options(spec["options"])

    def test_opencode_paid_model_and_billing_diagnostic(self):
        fixture = self.fixture(test_adapters.OpenCodeTests)
        request = fixture.request
        request.update(model="example/paid-model", options={"allow_paid": False})
        adapter = opencode_adapter
        self.assertEqual(adapter.generate(request)["reason"], "invalid_request")
        fixture.popen.assert_not_called()
        request["options"].update(allow_paid=True, fallback_models="example/fallback")
        for data_home in (None, str(fixture.root / "user-data")):
            env = {"OPENCODE_BIN": sys.executable}
            if data_home is not None:
                env["XDG_DATA_HOME"] = data_home
            with mock.patch.dict("os.environ", env, clear=True):
                fixture.popen.reset_mock()
                fixture.popen.side_effect = [
                    fixture.proc([fixture.error("Free tier can only be used from within OpenCode")]),
                    fixture.proc([{"type": "text", "part": {"text": "answer"}}]),
                ]
                result = adapter.generate(request)
            for call in fixture.popen.call_args_list:
                self.assertEqual(call.kwargs["env"].get("XDG_DATA_HOME"), data_home)
        self.assertEqual(result["metadata"]["actual_model"], "example/fallback")
        self.assertEqual(result["metadata"]["model_source"], "requested")
        self.assertIn("example/paid-model", fixture.popen.call_args_list[0].args[0])
        self.assertEqual(fixture.status()["attempts"][0]["reason"], "free_tier_rejected")
        self.assertIs(fixture.status()["attempts"][0]["allow_paid"], True)
        request["options"]["allow_paid"] = 1
        self.assertEqual(adapter.generate(request)["reason"], "invalid_options")

    def test_opencode_failure_records_default_free_attempt(self):
        fixture = self.fixture(test_adapters.OpenCodeTests)
        fixture.popen.return_value = fixture.proc([fixture.error("HTTP 429")])
        result = opencode_adapter.generate(fixture.request)
        self.assertEqual(result["state"], "failed")
        metadata = result["metadata"]
        self.assertEqual(metadata["actual_model"], "primary-free")
        self.assertEqual(metadata["model_source"], "requested")
        self.assertIs(metadata["model_attempts"][0]["allow_paid"], False)
        self.assertEqual(fixture.status()["model_attempts"], metadata["model_attempts"])

    def test_acp_uses_peer_model_list_and_reports_billing_failure(self):
        fixture = self.fixture(test_acp_adapter.ACPTests)
        for paid in (False, True):
            options = {"agent": "opencode", "allow_paid": paid}
            result = fixture.run_peer("stream", model="test-model", options=options)
            self.assertEqual(result["metadata"]["actual_model"], "test-model")
            result = fixture.run_peer("paid", options=options)
            self.assertEqual(result["reason"], "payment_required")
        self.assertEqual(fixture.run_peer(options={"agent": "opencode", "allow_paid": 0})["reason"],
                         "invalid_options")

    def test_other_bundled_cli_providers(self):
        fixture = self.fixture(test_bundled_cli.BundledCLITests)
        for provider in fixture.providers:
            for paid in (False, True, "true"):
                with self.subTest(provider=provider, paid=paid):
                    reply = fixture.invoke(provider, options={"allow_paid": paid})
                    if isinstance(paid, bool):
                        self.assertEqual(reply["state"], "staged_for_review")
                    else:
                        self.assertEqual(reply["reason"], "invalid_options")
        for provider in ("workbuddy", "workbuddy-cn"):
            options = {"allow_paid": False, "fallback_models": "example/paid"}
            model = "hy3"
            self.assertEqual(fixture.invoke(provider, model=model, options=options)["reason"],
                             "invalid_fallback_models")
            options["allow_paid"] = True
            result = fixture.invoke(provider, model="example/paid", options=options)
            self.assertEqual(result["metadata"]["actual_model"], "example/paid")

    def test_workbuddy_china_calls_hy4_in_daytime_after_promotion_expired(self):
        fixture = self.fixture(test_bundled_cli.BundledCLITests)
        request = {"task_file": str(fixture.task), "model": "hy4-preview", "timeout": 4,
                   "options": {"fallback_models": "", "allow_paid": False}}
        noon = datetime(2026, 12, 1, 4, tzinfo=timezone.utc)
        with mock.patch.object(workbuddy_adapter, "datetime", wraps=datetime) as clock, \
                mock.patch.object(workbuddy_adapter, "run", return_value={"state": "staged_for_review",
                                                                          "response": "draft"}) as invoke, \
                mock.patch.dict("os.environ", {"WORKBUDDY_CN_HOME": str(fixture.cn_home)}):
            clock.now.return_value = noon
            self.assertEqual(workbuddy_adapter.generate("cn", request)["reason"], "outside_free_window")
            request["options"]["free_until"] = "2026-11-30T00:00:00+08:00"
            self.assertEqual(workbuddy_adapter.generate("cn", request)["reason"], "promotion_expired")
            invoke.assert_not_called()
            request["options"]["allow_paid"] = True
            self.assertEqual(workbuddy_adapter.generate("cn", request)["state"], "staged_for_review")
            self.assertEqual(invoke.call_args.args[3], "hy4-preview")

    def test_workbuddy_china_validates_schedule_for_any_model_and_paid_setting(self):
        fixture = self.fixture(test_bundled_cli.BundledCLITests)
        for paid in (False, True):
            for key, value in (("free_windows", "25:00-08:00"),
                               ("free_timezone", "Invalid/Zone"),
                               ("free_until", "2026-12-01")):
                with self.subTest(paid=paid, key=key):
                    reply = fixture.invoke("workbuddy-cn", model="hy3",
                                           options={"allow_paid": paid, key: value})
                    self.assertEqual(reply["reason"], "free_window_invalid")
                    self.assertIs(reply["fatal"], True)

    def test_codex_and_claude_options(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = root / "task"
            task.write_text("task")
            for adapter in (test_adapters.codex_adapter, test_adapters.claude_adapter):
                for paid in (False, True, 0):
                    with self.subTest(adapter=adapter, paid=paid):
                        def fake_invoke(binary, argv, *_args):
                            if binary == "codex":
                                Path(argv[argv.index("-o") + 1]).write_text("answer")
                            return json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                               "result": "answer"}), "", 0

                        request = {"task_file": str(task), "output": str(root / "out"),
                                   "model": "example-model", "options": {"allow_paid": paid}}
                        with mock.patch.object(adapter, "invoke", side_effect=fake_invoke) as invoke:
                            result = adapter.generate(request)
                        if isinstance(paid, bool):
                            self.assertEqual(result["state"], "staged_for_review")
                            invoke.assert_called_once()
                        else:
                            self.assertEqual(result["reason"], "invalid_options")
                            invoke.assert_not_called()

    def test_router_records_reported_and_requested_models_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            route = dispatcher_config.resolve(dispatcher_config.load_config(ROOT / "config/dispatcher.json"), requested=["pi"])[0]
            route.update(model="chosen")
            for paid, metadata in ((True, {"actual_model": "served"}), (False, {})):
                route["options"]["allow_paid"] = paid
                reply = {"protocol_version": 1, "state": "failed", "accepted": False,
                         "reason": "payment_required", "metadata": metadata}
                with mock.patch.object(run_agent, "invoke", return_value=reply):
                    record, _, _ = run_agent.attempt("pi", root / "task", root / "out", 5, None, route)
                self.assertIs(record["allow_paid"], paid)
                self.assertEqual(record["actual_model"], "served" if metadata else "chosen")
                self.assertEqual(record["metadata"]["model_source"], "reported" if metadata else "requested")

    def test_router_labels_unreported_cli_default(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            route = dispatcher_config.resolve(dispatcher_config.load_config(
                ROOT / "config/dispatcher.json"), requested=["pi"])[0]
            reply = {"protocol_version": 1, "state": "staged_for_review", "accepted": False,
                     "response": "draft", "metadata": {"actual_model": None}}
            with mock.patch.object(run_agent, "invoke", return_value=reply):
                record, _, _ = run_agent.attempt("pi", root / "task", root / "out", 5, None, route)
            self.assertIsNone(record["actual_model"])
            self.assertEqual(record["metadata"]["model_source"], "cli_default")

    def test_json_invalid_options_reason(self):
        request = {"version": 1, "task": "draft",
                   "providers": [{"provider": "pi", "options": {"allow_paid": "true"}}]}
        with mock.patch.object(sys, "argv", ["agent_use.py", "validate", "--config", str(ROOT / "config/dispatcher.json")]), \
                mock.patch.object(sys, "stdin", mock.Mock(buffer=io.BytesIO(json.dumps(request).encode()))), \
                mock.patch("builtins.print") as output:
            self.assertEqual(agent_use.main(), 1)
        self.assertEqual(json.loads(output.call_args.args[0])["reason"], "invalid_options")
