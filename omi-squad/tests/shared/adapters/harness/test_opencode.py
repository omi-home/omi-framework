"""OpenCode adapter: argv it builds, its config files, and how it reads (or survives) the JSON event stream."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from omi_squad.shared.adapters.harness import opencode

GO = {"kind": "api", "protocol": "openai-chat", "base_url": "https://opencode.ai/inference/go/openai/v1"}
HUYIDE = {"kind": "api", "protocol": "openai-chat", "base_url": "https://api.huyide.example/v1"}
HUYIDE_CONFIG = """{
  "$schema": "https://opencode.ai/config.json",
  "autoupdate": false,
  "share": "disabled",
  "instructions": [
    "/opt/omi/opencode/engineer/opencode/core.md"
  ],
  "permission": {
    "edit": "allow",
    "bash": "allow",
    "external_directory": "allow",
    "webfetch": "deny"
  },
  "provider": {
    "omi": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "omi",
      "options": {
        "baseURL": "https://api.huyide.example/v1",
        "apiKey": "{env:OPENCODE_API_KEY}"
      },
      "models": {
        "muse/muse-ember-1.1": {
          "options": {
            "reasoningEffort": "high"
          }
        }
      }
    }
  },
  "model": "omi/muse/muse-ember-1.1"
}
"""
IMAGE_LAYER = """ARG OPENCODE_VERSION=1.19.6
RUN apt-get update && apt-get install -y --no-install-recommends ripgrep && rm -rf /var/lib/apt/lists/*
RUN npm install -g opencode-ai@${OPENCODE_VERSION}
RUN XDG_CACHE_HOME=/home/node/.cache opencode models --refresh > /dev/null || true; rm -rf /tmp/opencode
RUN mkdir -p /home/node/.local/share/opencode /opt/omi/opencode \\
    && chown -R node:node /home/node /opt/omi/opencode
"""
FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "opencode-ok.jsonl"


class OpenCode(unittest.TestCase):
    def test_parse_fixture(self):
        r = opencode.parse_result(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual((r["session_id"], r["ok"], r["input_tokens"], r["output_tokens"], r["cache_read_tokens"],
                          r["turns"]), ("ses_abc", True, 2700, 93, 1200, 2))
        self.assertIsNone(r["cost_usd"])
        self.assertEqual(r["skills"], {"lean": 1})

    def test_ok_fixture_counts_reasoning(self):
        # Catches: reasoning tokens dropped from output_tokens (73 output + 20 reasoning = 93); a zero
        # reported cost reported as unpriced instead of null cost with the tokens still counted.
        r = opencode.parse_result(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(r["output_tokens"], 93)
        self.assertIsNone(r["cost_usd"])

    def test_cost_summed_over_steps(self):
        # Catches: a run priced per step ($0.25 + $0.5) recording no cost or only the last step's.
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        priced = []
        costs = iter([0.25, 0.5])
        for line in lines:
            event = json.loads(line)
            if event.get("type") == "step_finish":
                event["part"]["cost"] = next(costs)
            priced.append(json.dumps(event))
        r = opencode.parse_result("\n".join(priced))
        self.assertEqual(r["cost_usd"], 0.75)

    def test_parse_no_json(self):
        r = opencode.parse_result("boom\n")
        self.assertFalse(r["ok"])
        self.assertIn("boom", r["error"])

    def test_parse_error_finish(self):
        r = opencode.parse_result('{"type": "step_finish", "sessionID": "s", "part": {"reason": "error"}}\n')
        self.assertFalse(r["ok"])

    def test_length_finish_names_the_output_limit(self):
        # Catches: a step cut off by the output limit reported only as an unhelpful did-not-finish with the
        # raw JSON tail, instead of naming the limit and the tokens spent in that one step (OMI-304).
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        last = json.loads(lines[-1])
        last["part"]["reason"] = "length"
        last["part"]["tokens"] = {"input": 1500, "output": 2, "reasoning": 32000,
                                  "cache": {"read": 900, "write": 0}}
        lines[-1] = json.dumps(last)
        r = opencode.parse_result("\n".join(lines))
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("cut_off"))
        self.assertEqual(r["error"],
                         "output limit: 32000 reasoning + 2 output tokens in one step")

    def test_parse_not_finished(self):
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        r = opencode.parse_result("\n".join(lines[:-1]).replace('"stop"', '"tool-calls"'))
        self.assertFalse(r["ok"])
        err = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {"name": "APIError",
                                                                         "data": {"message": "bad key"}}})
        r = opencode.parse_result("\n".join([*lines, err]))
        self.assertFalse(r["ok"])
        self.assertIn("bad key", r["error"])

    def test_error_detail_one_line(self):
        html = '{"type":"error","sessionID":"ses_abc","error":{"message":"<html>\\n<body>' + "x" * 500 + '</body>\\n</html>"}}'
        r = opencode.parse_result(html + "\n")
        detail = r["error"].removeprefix("opencode run did not finish: ")
        self.assertNotIn("\n", r["error"]); self.assertLessEqual(len(detail), 200)
    def test_stdout_tail_one_line(self):
        r = opencode.parse_result("line one\nline two\n")
        self.assertEqual(r["error"], "opencode run did not finish: line one line two")

    def test_session_id_skips_stray_line(self):
        r = opencode.parse_result('{"warn": 1}\n' + FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(r["session_id"], "ses_abc")

    def test_session_gone_needs_the_message(self):
        self.assertTrue(opencode.session_gone("", "Error: Session not found"))
        self.assertFalse(opencode.session_gone("", "Error: connect ECONNREFUSED 10.0.0.1:443"))

    def test_session_gone(self):
        self.assertTrue(opencode.session_gone("Error: session not found\n", ""))
        self.assertFalse(opencode.session_gone(FIXTURE.read_text(encoding="utf-8"), ""))

    def test_provider_unavailable_on_no_active_credentials(self):
        # Catches: a gateway with no credentials for the model's provider failing the run as infra instead of
        # moving it to the next profile of the level (OMI-425).
        stdout = json.dumps({"type": "error", "sessionID": "ses_1", "error": {
            "name": "APIError", "data": {"message": "No active credentials for provider: antigravity"}}}) + "\n"
        self.assertTrue(opencode.provider_unavailable(stdout, ""))

    def test_provider_unavailable_ignores_tool_output(self):
        # Catches: a tool's output that quotes the credential text moving a run that failed for another reason.
        stdout = "\n".join(json.dumps(e) for e in (
            {"type": "tool_use", "part": {"tool": "bash", "state": {
                "output": "No active credentials for provider: antigravity"}}},
            {"type": "error", "error": {"data": {"message": "connection reset"}}}))
        self.assertFalse(opencode.provider_unavailable(stdout + "\n", ""))

    def test_provider_unavailable_false_for_a_usage_limit(self):
        stdout = json.dumps({"type": "error", "error": {"data": {"message": "Rate limit exceeded: usage limit"}}})
        self.assertFalse(opencode.provider_unavailable(stdout + "\n", "429 Too Many Requests"))

    def test_provider_unavailable_false_for_a_normal_failure(self):
        self.assertFalse(opencode.provider_unavailable("", "Error: connect ECONNREFUSED 10.0.0.1:443"))
        self.assertFalse(opencode.provider_unavailable(FIXTURE.read_text(encoding="utf-8"), ""))

    @staticmethod
    def _http_error(code, message="upstream failed"):
        return json.dumps({"type": "error", "sessionID": "ses_1", "error": {
            "name": "APIError", "data": {"message": message, "statusCode": code}}}) + "\n"

    def test_provider_unavailable_on_status_502(self):
        # Catches: a bad gateway stopping the wave instead of moving the run on (OMI-601).
        self.assertTrue(opencode.provider_unavailable(self._http_error(502), ""))

    def test_provider_unavailable_on_status_503(self):
        self.assertTrue(opencode.provider_unavailable(self._http_error(503), ""))

    def test_provider_unavailable_on_status_504(self):
        self.assertTrue(opencode.provider_unavailable(self._http_error(504), ""))

    def test_provider_unavailable_on_status_529(self):
        self.assertTrue(opencode.provider_unavailable(self._http_error(529), ""))

    def test_status_429_is_not_provider_unavailable(self):
        # Catches: a usage limit taken for a model that is down; its error text stays as it was.
        self.assertFalse(opencode.provider_unavailable(self._http_error(429), ""))
        self.assertEqual(opencode.parse_result(self._http_error(429), "m1")["error"],
                         "opencode run did not finish: upstream failed")

    def test_status_code_in_tool_output_is_ignored(self):
        # Catches: a run moved because a tool printed, or an event that is no error carried, a 503.
        quoted = json.dumps({"type": "tool_use", "error": {"data": {"statusCode": 503}}, "part": {
            "tool": "bash", "state": {"output": self._http_error(503)}}}) + "\n"
        failed = json.dumps({"type": "error", "error": {"data": {"message": "connection reset"}}}) + "\n"
        self.assertFalse(opencode.provider_unavailable(quoted + failed, ""))
        self.assertEqual(opencode.parse_result(quoted + failed, "m1")["error"],
                         "opencode run did not finish: connection reset")

    def test_error_names_the_status_code_and_the_model(self):
        # Catches: a stop that does not say which model is down, or names an earlier error of the run instead.
        other = json.dumps({"type": "error", "error": {"data": {"message": "connection reset"}}}) + "\n"
        stdout = other + self._http_error(503)
        self.assertEqual(opencode.parse_result(stdout, "vendor/m1")["error"], "HTTP 503 from vendor/m1: upstream failed")
        self.assertEqual(opencode.parse_result(stdout)["error"], "HTTP 503: upstream failed")

    def test_credential_error_names_its_status_code(self):
        # Catches: the code dropped when the message, not the code, says that the provider is unavailable.
        stdout = self._http_error(401, "No active credentials for provider: x")
        self.assertEqual(opencode.parse_result(stdout, "m1")["error"],
                         "HTTP 401 from m1: No active credentials for provider: x")

    def test_error_recovered_before_stop_is_a_finished_run(self):
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        err = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "ContextOverflowError", "data": {"message": "context overflow"}}})
        stdout = "\n".join([lines[0], err, *lines[1:]]) + "\n"
        r = opencode.parse_result(stdout)
        self.assertTrue(r["ok"])
        self.assertIsNone(r["error"])
        self.assertFalse(opencode.provider_unavailable(stdout, ""))

    def test_error_after_stop_fails_the_run(self):
        err = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "APIError", "data": {"message": "bad key"}}})
        stdout = FIXTURE.read_text(encoding="utf-8") + err + "\n"
        r = opencode.parse_result(stdout)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "opencode run did not finish: bad key")
        self.assertFalse(opencode.provider_unavailable(stdout, ""))

    def test_http_error_recovered_before_stop_is_not_provider_unavailable(self):
        stdout = self._http_error(503) + FIXTURE.read_text(encoding="utf-8")
        r = opencode.parse_result(stdout, "m1")
        self.assertTrue(r["ok"])
        self.assertIsNone(r["error"])
        self.assertFalse(opencode.provider_unavailable(stdout, ""))

    def test_http_error_after_a_step_finish_is_provider_unavailable(self):
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        stdout = "\n".join(lines[:4]) + "\n" + self._http_error(503)
        r = opencode.parse_result(stdout, "m1")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "HTTP 503 from m1: upstream failed")
        self.assertTrue(opencode.provider_unavailable(stdout, ""))

    def test_error_without_a_step_finish_fails_the_run(self):
        stdout = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "APIError", "data": {"message": "connection reset"}}}) + "\n"
        r = opencode.parse_result(stdout)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "opencode run did not finish: connection reset")
        self.assertFalse(opencode.provider_unavailable(stdout, ""))

    def test_error_before_a_length_finish_reports_the_output_limit(self):
        lines = FIXTURE.read_text(encoding="utf-8").splitlines()
        last = json.loads(lines[-1])
        last["part"]["reason"] = "length"
        last["part"]["tokens"] = {"input": 1500, "output": 2, "reasoning": 32000,
                                   "cache": {"read": 900, "write": 0}}
        lines[-1] = json.dumps(last)
        err = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "APIError", "data": {"message": "connection reset"}}})
        stdout = "\n".join([lines[0], err, *lines[1:]]) + "\n"
        r = opencode.parse_result(stdout)
        self.assertFalse(r["ok"])
        self.assertTrue(r["cut_off"])
        self.assertEqual(r["error"], "output limit: 32000 reasoning + 2 output tokens in one step")
        self.assertFalse(opencode.provider_unavailable(stdout, ""))

    SILENT = "opencode run did not finish: the model's stream went silent in an unfinished step"

    @staticmethod
    def _step_start(**extra):
        return json.dumps({"type": "step_start", "sessionID": "ses_abc", "part": {"type": "step-start"}, **extra}) + "\n"

    def test_silent_stream_names_the_time_of_its_last_event(self):
        # Catches: a stream that hung in its first step reported as a raw JSON tail (OMI-740).
        last = json.dumps({"type": "text", "sessionID": "ses_abc", "timestamp": 1767225909500, "part": {}}) + "\n"
        r = opencode.parse_result(self._step_start(timestamp=1767225600000) + last)
        self.assertEqual((r["ok"], r["silent"], r["session_id"]), (False, True, "ses_abc"))
        self.assertEqual(r["error"], self.SILENT + ", last event at 00:05:09 UTC")

    def test_silent_stream_without_a_timestamp(self):
        r = opencode.parse_result(self._step_start())
        self.assertEqual((r["ok"], r["silent"], r["error"]), (False, True, self.SILENT))

    def test_silent_in_a_step_after_a_finished_one(self):
        # Catches: only a hang in the first step seen; one after a finished step is the usual case.
        for reason in ("tool-calls", "length", "stop"):
            with self.subTest(reason=reason):
                finish = json.dumps({"type": "step_finish", "sessionID": "ses_abc", "part": {"reason": reason}}) + "\n"
                r = opencode.parse_result(self._step_start() + finish + self._step_start())
                self.assertEqual((r["ok"], r["silent"], r["cut_off"], r["error"]), (False, True, False, self.SILENT))

    def test_live_error_in_an_unfinished_step_is_not_silent(self):
        # Catches: a run that named its error resumed as if its stream had only gone quiet.
        r = opencode.parse_result(self._step_start() + self._http_error(503), "m1")
        self.assertEqual((r["ok"], r["silent"], r["error"]), (False, False, "HTTP 503 from m1: upstream failed"))

    def test_finished_or_empty_run_is_not_silent(self):
        for stdout in (FIXTURE.read_text(encoding="utf-8"), "", "boom\n"):
            with self.subTest(stdout=stdout[:10]):
                self.assertIs(opencode.parse_result(stdout)["silent"], False)

    @staticmethod
    def _tool_use(**extra):
        return json.dumps({"type": "tool_use", "sessionID": "ses_abc", "part": {"tool": "bash"}, **extra}) + "\n"

    @staticmethod
    def _step_finish(reason="tool-calls", **extra):
        return json.dumps({"type": "step_finish", "sessionID": "ses_abc", "part": {"reason": reason}, **extra}) + "\n"

    @staticmethod
    def _timeout_error(**extra):
        return json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "APIError", "data": {"message": "SSE read timed out", "isRetryable": True,
                                         "metadata": {"code": "ProviderResponseStreamError"}}}, **extra}) + "\n"

    def test_silent_step_start_without_a_live_error(self):
        stdout = (self._step_start(timestamp=1767225600000) + self._tool_use() +
                  self._step_finish(timestamp=1767225601000) + self._step_start(timestamp=1767225900000))
        r = opencode.parse_result(stdout)
        self.assertEqual((r["ok"], r["silent"], r["error"]),
                         (False, True, self.SILENT + ", last event at 00:05:00 UTC"))

    def test_six_stream_timeouts_in_an_unfinished_step_are_silent(self):
        # Catches: OpenCode's retry loop ending in an SSE read timeout failing the run (OMI-783).
        starts = [self._step_start(timestamp=1767225900000 + i * 300000) for i in range(6)]
        stdout = (self._step_start(timestamp=1767225600000) + self._tool_use() +
                  self._step_finish(timestamp=1767225601000) + "".join(starts) +
                  self._timeout_error(timestamp=1767227401000))
        r = opencode.parse_result(stdout)
        self.assertEqual((r["ok"], r["silent"], r["session_id"]), (False, True, "ses_abc"))
        self.assertEqual(r["error"], self.SILENT + ", last event at 00:30:00 UTC")

    def test_step_start_after_a_stream_timeout_uses_its_time(self):
        stdout = (self._step_finish() + self._step_start(timestamp=1767225600000) +
                  self._timeout_error(timestamp=1767225700000) + self._step_start(timestamp=1767225909500))
        r = opencode.parse_result(stdout)
        self.assertEqual((r["ok"], r["silent"], r["error"]),
                         (False, True, self.SILENT + ", last event at 00:05:09 UTC"))

    def test_stream_timeout_then_503_is_not_silent(self):
        stdout = self._step_finish() + self._step_start() + self._timeout_error() + self._http_error(503)
        r = opencode.parse_result(stdout, "m1")
        self.assertEqual((r["ok"], r["silent"], r["error"]), (False, False, "HTTP 503 from m1: upstream failed"))
        self.assertTrue(opencode.provider_unavailable(stdout, ""))

    def test_stream_timeout_then_another_error_is_not_silent(self):
        other = json.dumps({"type": "error", "sessionID": "ses_abc", "error": {
            "name": "APIError", "data": {"message": "bad key"}}}) + "\n"
        r = opencode.parse_result(self._step_finish() + self._step_start() + self._timeout_error() + other)
        self.assertEqual((r["ok"], r["silent"], r["error"]),
                         (False, False, "opencode run did not finish: SSE read timed out"))

    def test_stream_timeout_without_a_step_start_is_not_silent(self):
        r = opencode.parse_result(self._timeout_error())
        self.assertEqual((r["ok"], r["silent"], r["error"]),
                         (False, False, "opencode run did not finish: SSE read timed out"))

    def test_stream_timeout_recovered_before_a_stop_is_finished(self):
        stdout = self._timeout_error() + self._step_start() + self._step_finish("stop")
        r = opencode.parse_result(stdout)
        self.assertEqual((r["ok"], r["silent"], r["error"]), (True, False, None))

    def test_start_locked_on_a_database_lock_at_startup(self):
        # Catches: opencode engineers sharing the home volume failing on the SQLite lock at startup
        # instead of the start being retried (OMI-531).
        self.assertTrue(opencode.start_locked("", "Error: Unexpected error database is locked"))
        self.assertTrue(opencode.start_locked("Database Is Locked\n", ""))   # any case, either stream

    def test_start_locked_needs_no_event(self):
        # Catches: a run that already produced events being retried -- including a tool's output
        # quoting the lock text -- so the agent would run twice.
        stdout = json.dumps({"type": "tool_use", "part": {"tool": "bash", "state": {
            "output": "database is locked"}}}) + "\n"
        self.assertFalse(opencode.start_locked(stdout, ""))
        self.assertFalse(opencode.start_locked(FIXTURE.read_text(encoding="utf-8"),
                                                "Error: Unexpected error database is locked"))

    def test_start_locked_false_for_another_error(self):
        self.assertFalse(opencode.start_locked("", "Error: connect ECONNREFUSED 10.0.0.1:443"))
        self.assertFalse(opencode.start_locked("", ""))

    def test_start_locked_on_a_failed_query_at_startup(self):
        # Catches: two engineers starting together on a new shared volume both creating the schema, the
        # loser failing on `Failed query:` (no `database is locked`) and the run ending as infra instead
        # of retried (OMI-557).
        stderr = ('\x1b[31mError: Unexpected error\x1b[39m\n'
                  '\x1b[31mFailed query:\x1b[39m\n'
                  'CREATE TABLE IF NOT EXISTS session (\n'
                  '  id TEXT PRIMARY KEY,\n'
                  '  version INTEGER NOT NULL\n'
                  ');\n'
                  '\x1b[2mparams:\x1b[22m []\n')
        self.assertTrue(opencode.start_locked("", stderr))

    def test_start_locked_failed_query_needs_no_event(self):
        # Catches: a run that already produced events being retried when its tool output quotes
        # `Failed query:` -- the agent would run twice.
        stdout = json.dumps({"type": "tool_use", "part": {"tool": "bash", "state": {
            "output": "Failed query: CREATE TABLE session"}}}) + "\n"
        self.assertFalse(opencode.start_locked(stdout, ""))
        self.assertFalse(opencode.start_locked(FIXTURE.read_text(encoding="utf-8"),
                                                "Error: Unexpected error\nFailed query: CREATE TABLE session\n"))

    def test_cmds(self):
        self.assertEqual(opencode.build_cmd("/runs/K/task.md", "engineer", "vendor/m1", "high")[:4],
                         ["opencode", "run", "--format", "json"])
        # `effort` is accepted; the argv has none (the config `files_for` writes carries it).
        self.assertEqual(opencode.resume_cmd("ses_abc", "/runs/K/fix-1.md", "engineer", "m-one", "xhigh"),
                         ["opencode", "run", "--format", "json", "--session", "ses_abc", "-m", "omi/m-one",
                          "Read /runs/K/fix-1.md and act on it. "
                          "Read the task packet again first: it may have changed. "
                          "Update the report file named in the task packet before you finish."])

    def test_resume_prompt_names_the_report_by_role(self):
        # Catches: a reviewer told to update a report "named in the task packet" (its message file is the review request).
        engineer = opencode.resume_cmd("ses_abc", "/runs/K/fix-1.md", "engineer", "m-one", "high")[-1]
        self.assertIn("named in the task packet", engineer)
        for role in ("reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                prompt = opencode.resume_cmd("ses_abc", "/runs/K/fix-1.md", role, "m-one", "high")[-1]
                self.assertIn("Update the report file it names", prompt)
                self.assertNotIn("named in the task packet", prompt)
                self.assertEqual("Read the task packet again first" in prompt, role == "reviewer")

    def test_env_and_files(self):
        # Catches: the effort reaching OpenCode only via `--variant` (which sends nothing) instead of the
        # model entry's `options.reasoningEffort`.
        acc = {"kind": "api", "protocol": "openai-chat", "base_url": "https://gw.example/v1"}
        env = opencode.env_for(acc, "sk-1", "reviewer")
        self.assertEqual(env["OPENCODE_API_KEY"], "sk-1")
        self.assertEqual(env["XDG_CONFIG_HOME"], "/opt/omi/opencode/reviewer")
        files = opencode.files_for("engineer", acc, "rules", "m1", "xhigh")
        cfg = json.loads(files["/opt/omi/opencode/engineer/opencode/opencode.json"])
        self.assertEqual(cfg["provider"]["omi"]["options"],
                         {"baseURL": "https://gw.example/v1", "apiKey": "{env:OPENCODE_API_KEY}"})
        self.assertEqual(cfg["provider"]["omi"]["models"], {"m1": {"options": {"reasoningEffort": "xhigh"}}})
        self.assertEqual(cfg["model"], "omi/m1")
        self.assertEqual(files["/opt/omi/opencode/engineer/opencode/AGENTS.md"], "rules")
        self.assertNotIn("sk-1", json.dumps(files))
        self.assertEqual(cfg["permission"], {"edit": "allow", "bash": "allow", "external_directory": "allow",
                                             "webfetch": "deny"})
        with self.assertRaisesRegex(ValueError, "opencode cannot use protocol"):
            opencode.env_for({**acc, "protocol": "anthropic-messages"}, "k", "engineer")

    def _config(self, account, model="muse/muse-ember-1.1"):
        files = opencode.files_for("engineer", account, "rules", model, "high")
        return json.loads(files["/opt/omi/opencode/engineer/opencode/opencode.json"])

    def test_go_account_runs_under_opencode_go(self):
        # Catches: a Go run under our own id, which OpenCode sends without the session header Go asks for.
        self.assertEqual(opencode.provider_id(GO), "opencode-go")
        cfg = self._config(GO)
        self.assertEqual(cfg["model"], "opencode-go/muse/muse-ember-1.1")
        self.assertEqual(list(cfg["provider"]), ["opencode-go"])
        provider = cfg["provider"]["opencode-go"]
        self.assertEqual(provider["npm"], "@ai-sdk/openai-compatible")
        self.assertEqual(provider["options"], {"baseURL": GO["base_url"], "apiKey": "{env:OPENCODE_API_KEY}"})
        self.assertEqual(provider["models"], {"muse/muse-ember-1.1": {"options": {"reasoningEffort": "high"}}})

    def test_other_hosts_keep_omi(self):
        # Catches: an API-key account taken for a Go plan by a loose match of its base URL.
        for url in (HUYIDE["base_url"], "https://opencode.ai.example.com/inference/go/openai/v1",
                    "https://opencode.ai/inference/openai/v1", "https://opencode.ai/inference/gopher/v1",
                    "https://opencode.ai@gw.example/inference/go/openai/v1"):
            with self.subTest(url=url):
                account = {**GO, "base_url": url}
                self.assertEqual(opencode.provider_id(account), "omi")
                self.assertEqual(self._config(account)["model"], "omi/muse/muse-ember-1.1")
                self.assertEqual(len(opencode.files_for("engineer", account, "rules", "m1", "high")), 2)

    def test_go_files_skip_the_install(self):
        # Catches: a Go run that waits over 40 s for OpenCode's background install, or a version bump of the image
        # that leaves the old one here.
        base = "/opt/omi/opencode/reviewer/opencode"
        files = opencode.files_for("reviewer", GO, "rules", "m1", "high")
        self.assertEqual(set(files), {f"{base}/{name}" for name in (
            "AGENTS.md", "opencode.json", "plugin/go-limit.js", "node_modules/.keep", "package.json",
            "package-lock.json")})
        version = opencode.IMAGE_LAYER.splitlines()[0].removeprefix("ARG OPENCODE_VERSION=")
        named = {"@opencode-ai/plugin": version}
        self.assertEqual(json.loads(files[f"{base}/package.json"])["dependencies"], named)
        packages = json.loads(files[f"{base}/package-lock.json"])["packages"]
        self.assertEqual(packages[""]["dependencies"], named)
        self.assertEqual(packages["node_modules/@opencode-ai/plugin"]["version"], version)

    def test_api_key_account_files_are_unchanged(self):
        # Catches: an API-key account (HuyIDE, revid) getting the Go plugin or another config.
        base = "/opt/omi/opencode/engineer/opencode"
        self.assertEqual(opencode.files_for("engineer", HUYIDE, "rules", "muse/muse-ember-1.1", "high"),
                         {f"{base}/AGENTS.md": "rules", f"{base}/opencode.json": HUYIDE_CONFIG})

    def test_image_layer_text_is_unchanged(self):
        # Catches: an edit of the layer's text that rebuilds every image.
        self.assertEqual(opencode.IMAGE_LAYER, IMAGE_LAYER)

    def test_the_price_list_is_loaded_before_the_home_changes_owner(self):
        # Catches: the price list written as root and then hidden by the chown, or fetched after install.
        layer = opencode.IMAGE_LAYER
        self.assertLess(layer.index("npm install"), layer.index("opencode models --refresh"))
        self.assertLess(layer.index("opencode models --refresh"), layer.index("chown"))

    def test_the_layer_leaves_no_temp_folder_of_root(self):
        # Catches: OpenCode's root-owned /tmp/opencode staying in the image, so the agent (node) cannot write to it.
        layer = opencode.IMAGE_LAYER
        self.assertLess(layer.rindex("opencode models"), layer.index("rm -rf /tmp/opencode"))

    def test_build_cmd_leaves_the_model_to_the_config(self):
        # Catches: a fresh run naming a provider that the config of a Go account does not have.
        argv = opencode.build_cmd("/runs/K/task.md", "engineer", "m1", "high")
        self.assertNotIn("-m", argv)
        self.assertEqual(len(argv), 5)
        self.assertIn("/runs/K/task.md", argv[-1])

    def test_resume_names_provider_and_model(self):
        # Catches: a session made on an API key resumed on Go under the provider it remembers, which Go's config lacks.
        argv = opencode.resume_cmd("ses_1", "/runs/K/fix-1.md", "engineer", "m1", "high", GO)
        self.assertEqual(argv[4:8], ["--session", "ses_1", "-m", "opencode-go/m1"])

    def test_api_key_resume_uses_omi(self):
        argv = opencode.resume_cmd("ses_1", "/runs/K/fix-1.md", "engineer", "muse/muse-ember-1.1", "high", HUYIDE)
        self.assertEqual(argv[4:8], ["--session", "ses_1", "-m", "omi/muse/muse-ember-1.1"])

    GO_LIMIT = json.dumps({"type": "error", "timestamp": 1, "sessionID": "ses_1", "error": {
        "name": "GoUsageLimit", "data": {"message": "Weekly usage limit reached", "statusCode": 429,
                                         "resetsAt": "2027-01-02T00:00:00.000Z"}}})

    def test_go_limit_event_is_a_usage_limit(self):
        # Catches: a Go limit read as a plain failure, which stops the task instead of moving it on.
        r = opencode.parse_result(self.GO_LIMIT + "\n")
        self.assertEqual(r["usage_limit_text"], {"resets": "2027-01-02T00:00:00.000Z"})
        self.assertEqual((r["ok"], r["session_id"]), (False, "ses_1"))
        self.assertIn("Weekly usage limit reached", r["error"])
        self.assertFalse(opencode.provider_unavailable(self.GO_LIMIT, ""))

    def test_go_limit_without_a_reset_time(self):
        for data in ({}, None, {"resetsAt": 5}):
            with self.subTest(data=data):
                event = json.dumps({"type": "error", "error": {"name": "GoUsageLimit", "data": data}})
                self.assertEqual(opencode.parse_result(event)["usage_limit_text"], {"resets": None})

    def test_quoted_limit_in_tool_output_is_not(self):
        # Catches: an agent that reads this very code or a log of a limited run resting its account.
        quoted = json.dumps({"type": "tool_use", "error": json.loads(self.GO_LIMIT)["error"], "part": {
            "tool": "bash", "state": {"output": self.GO_LIMIT}}})
        in_part = json.dumps({"type": "error", "part": json.loads(self.GO_LIMIT)["error"]})
        failed = json.dumps({"type": "error", "error": {"name": "APIError", "data": {"message": self.GO_LIMIT}}})
        text = json.dumps({"type": "error", "error": "GoUsageLimit"})
        for line in (quoted, in_part, failed, text):
            with self.subTest(line=line):
                self.assertIsNone(opencode.parse_result(line + "\n")["usage_limit_text"])

    def test_only_a_go_account_turns_the_plugin_on(self):
        # Catches: the plugin a Go account left in the container running for an API-key account, or never for Go.
        env = {"OPENCODE_API_KEY": "sk-1", "XDG_CONFIG_HOME": "/opt/omi/opencode/engineer",
               "XDG_DATA_HOME": "/home/node/.local/share", "XDG_CACHE_HOME": "/home/node/.cache"}
        self.assertEqual(opencode.env_for(HUYIDE, "sk-1", "engineer"), env)
        self.assertEqual(opencode.env_for(GO, "sk-1", "engineer"), {**env, "OMI_GO_LIMIT": "1"})

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_go_limit_plugin_ends_the_run(self):
        # Catches: a plugin that ends a run on another retry, on another event or for an API-key account, or prints an
        # event `parse_result` does not read.
        files = opencode.files_for("engineer", GO, "rules", "m1", "high")
        script = ("const [url, type, status] = process.argv.slice(-3); const { GoLimit } = await import(url);"
                  "const hooks = await GoLimit(); await hooks.event({ event: { type,"
                  "properties: { sessionID: 'ses_1', status: JSON.parse(status) } } }); console.log('went on')")
        resets = "2027-01-02T00:00:00.000Z"
        status = {"type": "retry", "message": "limit", "action": {"reason": "account_rate_limit"},
                  "next": datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp() * 1000}
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "go-limit.mjs"
            plugin.write_text(files["/opt/omi/opencode/engineer/opencode/plugin/go-limit.js"], encoding="utf-8")

            def run(value, event_type="session.status", account=GO):
                env = {k: v for k, v in os.environ.items() if k != "OMI_GO_LIMIT"}
                return subprocess.run(["node", "--input-type=module", "-e", script, plugin.as_uri(), event_type,
                                       json.dumps(value)], env={**env, **opencode.env_for(account, "k", "engineer")},
                                      capture_output=True, text=True, encoding="utf-8", timeout=30)
            limited = run(status)
            self.assertEqual(limited.returncode, 1, limited.stderr)
            r = opencode.parse_result(limited.stdout)
            self.assertEqual((r["session_id"], r["usage_limit_text"]), ("ses_1", {"resets": resets}))
            self.assertNotIn("went on", limited.stdout)
            for other in ({**status, "action": {"reason": "overloaded"}}, {"type": "retry"}, {**status, "type": "busy"}):
                with self.subTest(other=other):
                    self.assertEqual(run(other).stdout, "went on\n")
            self.assertEqual(run(status, event_type="session.updated").stdout, "went on\n")
            self.assertEqual(run(status, account=HUYIDE).stdout, "went on\n")

    def test_duration_from_event_timestamps(self):
        # Catches: an OpenCode run recorded with duration_ms null although its events carry timestamps (F-59).
        lines = [dict(e) for e in (json.loads(x) for x in FIXTURE.read_text(encoding="utf-8").splitlines())]
        for e in lines:
            e["timestamp"] = 1_700_000_000_000
        lines[-1]["timestamp"] = 1_700_000_003_500
        r = opencode.parse_result("\n".join(json.dumps(e) for e in lines))
        self.assertEqual(r["duration_ms"], 3500)

    def test_duration_none_without_timestamps(self):
        r = opencode.parse_result(FIXTURE.read_text(encoding="utf-8"))
        self.assertIsNone(r["duration_ms"])

    def test_pack_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            role_dir, dest = Path(tmp) / "role", Path(tmp) / "dest"
            (role_dir / "skills" / "lean").mkdir(parents=True)
            (role_dir / "skills" / "lean" / "SKILL.md").write_text("x", encoding="utf-8")
            (role_dir / "core").mkdir(parents=True)
            (role_dir / "core" / "core.md").write_text("# conventions\n", encoding="utf-8")
            opencode.pack_skills(role_dir, "engineer", dest)
            self.assertEqual((dest / "omi/opencode/engineer/opencode/skills/lean/SKILL.md").read_text(), "x")

    def _packed_core(self, role, core):
        with tempfile.TemporaryDirectory() as tmp:
            role_dir, dest = Path(tmp) / "role", Path(tmp) / "dest"
            (role_dir / "skills" / "lean").mkdir(parents=True)
            (role_dir / "skills" / "lean" / "SKILL.md").write_text("x", encoding="utf-8")
            (role_dir / "core").mkdir(parents=True)
            (role_dir / "core" / "core.md").write_text(core, encoding="utf-8")
            opencode.pack_skills(role_dir, role, dest)
            return (dest / "omi" / "opencode" / role / "opencode" / "core.md").read_text(encoding="utf-8")

    def test_pack_skills_writes_core_without_the_project_line(self):
        # Catches: an OpenCode agent reading the literal `Project: {stack}` placeholder (nothing
        # renders it there), or the `{verify}` / `{check}` placeholders the squad's core copy filled.
        core = ("# omi-skills: project conventions (always on)\n\nProject: {stack}\n\n"
                "- **Lean code.** The `lean` skill has the details.\n"
                "- **Verify before claiming done.** Run the test files of your own task and the omi-lint "
                "command at the end of your task packet's `## Files` section, read the output, and only "
                "then say done, fixed or passing. The squad's gate runs the full suites: do not run them.\n"
                "- **Reply in the user's language.**\n")
        packed = self._packed_core("engineer", core)
        self.assertNotIn("{", packed)
        self.assertEqual(packed,
                         "# omi-skills: project conventions (always on)\n\n"
                         "- **Lean code.** The `lean` skill has the details.\n"
                         "- **Verify before claiming done.** Run the test files of your own task and the omi-lint "
                         "command at the end of your task packet's `## Files` section, read the output, and only "
                         "then say done, fixed or passing. The squad's gate runs the full suites: do not run them.\n"
                         "- **Reply in the user's language.**\n")

    def test_pack_skills_reviewer_core_has_no_placeholder(self):
        # Catches: the reviewer's packed core carrying a `{` placeholder (or the Project line)
        # into a container where nothing renders it.
        core = ("# omi-skills: project conventions (always on)\n\nProject: {stack}\n\n"
                "- **Reply in the user's language.**\n")
        packed = self._packed_core("reviewer", core)
        self.assertNotIn("{", packed)
        self.assertEqual(packed,
                         "# omi-skills: project conventions (always on)\n\n"
                         "- **Reply in the user's language.**\n")

    def test_pack_skills_keeps_the_line_after_an_unblanked_project_line(self):
        # Catches: pack_skills eating the first conventions line when a core.md has no blank line
        # after `Project: {stack}` (it must delete that next line only when it is empty).
        core = ("# omi-skills: project conventions (always on)\n\nProject: {stack}\n"
                "- **Lean code.** The `lean` skill has the details.\n"
                "- **Reply in the user's language.**\n")
        packed = self._packed_core("engineer", core)
        self.assertEqual(packed,
                         "# omi-skills: project conventions (always on)\n\n"
                         "- **Lean code.** The `lean` skill has the details.\n"
                         "- **Reply in the user's language.**\n")

    def test_instructions_point_at_the_roles_packed_core(self):
        # Catches: `files_for` still naming the shared /opt/omi/skills/core/core.md, so OpenCode
        # reads the unrendered text with literal placeholders instead of the role's packed copy.
        acc = {"kind": "api", "protocol": "openai-chat", "base_url": "https://gw.example/v1"}
        for role in ("engineer", "reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                files = opencode.files_for(role, acc, "rules", "m1", "high")
                cfg = json.loads(files[f"/opt/omi/opencode/{role}/opencode/opencode.json"])
                self.assertEqual(cfg["instructions"],
                                 [f"/opt/omi/opencode/{role}/opencode/core.md"])


if __name__ == "__main__":
    unittest.main()
