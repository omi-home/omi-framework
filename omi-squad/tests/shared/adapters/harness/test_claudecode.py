"""Claude Code adapter: argv it builds, and how it reads (or survives) the harness's JSON output."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts scripts/ on sys.path)
from helpers import PLUGIN, STREAM_LIMIT
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.domain.errors import ConfigError

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
# stream-json captures (shape observed 2026-12-07): init, rate_limit_event, ..., result.
STREAM_OK = """\
{"type": "system", "subtype": "init", "session_id": "s-1", "model": "claude-sonnet-5-5"}
{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 4102444800, "rateLimitType": "five_hour", "unifiedWindows": {"five_hour": {"utilization": 0.2, "resetsAt": 4102444800, "status": "allowed"}, "seven_day": {"utilization": 0.7, "resetsAt": 4102444800, "status": "allowed"}}}, "session_id": "s-1"}
{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Done."}]}, "session_id": "s-1"}
{"type": "result", "subtype": "success", "is_error": false, "duration_ms": 10000, "duration_api_ms": 9000, "num_turns": 5, "result": "Done. Report written.", "session_id": "s-1", "total_cost_usd": 0.055, "usage": {"input_tokens": 12, "cache_creation_input_tokens": 10400, "cache_read_input_tokens": 77000, "output_tokens": 559}, "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 12, "outputTokens": 559}}}
"""


class ClaudeCode(unittest.TestCase):
    def test_parse_ok(self):
        result = claudecode.parse_result((FIXTURES / "claude-ok.json").read_text(encoding="utf-8"))
        self.assertEqual(result, {"session_id": "s-1", "ok": True, "input_tokens": 12, "output_tokens": 559,
                                  "cache_read_tokens": 77000, "cache_creation_tokens": 10400, "cost_usd": 0.055,
                                  "duration_ms": 10000, "turns": 5, "model": "claude-sonnet-5-5",
                                  "error": None, "rate_limit_events": [], "usage_limit_text": None, "skills": {}})

    def test_parse_stream_json(self):
        # Catches: stream-json's event and message lines mistaken for the result, or the event line dropped.
        lines = STREAM_OK.splitlines()
        result = claudecode.parse_result("\n".join(lines))
        old = claudecode.parse_result((FIXTURES / "claude-ok.json").read_text(encoding="utf-8"))
        self.assertEqual({k: v for k, v in result.items() if k != "rate_limit_events"},
                         {k: v for k, v in old.items() if k != "rate_limit_events"})
        self.assertEqual(result["rate_limit_events"], [lines[1]])
        self.assertIsNone(result["usage_limit_text"])

    def test_parse_usage_limit_text(self):
        # Catches: a usage limit without a rate_limit_event (or with only an allowed one) not seen as a limit.
        result = claudecode.parse_result(STREAM_LIMIT)
        self.assertFalse(result["ok"])
        self.assertEqual(result["usage_limit_text"], {"resets": "3:45pm"})
        self.assertEqual(len(result["rate_limit_events"]), 1)
        for text, resets in (("You've hit your weekly limit \u00b7 resets Dec 9, 3pm (Europe/Berlin)",
                              "Dec 9, 3pm (Europe/Berlin)"),
                             ("You\u2019ve hit your Opus limit", None), ("You've hit your limit \u00b7 resets 5am", "5am")):
            with self.subTest(text=text):
                line = json.dumps({"type": "result", "is_error": True, "session_id": "s", "result": text})
                self.assertEqual(claudecode.parse_result(line)["usage_limit_text"], {"resets": resets})
        ok = json.dumps({"type": "result", "is_error": False, "session_id": "s", "result": "nothing hit"})
        self.assertIsNone(claudecode.parse_result(ok)["usage_limit_text"])

    def test_parse_model_is_the_costliest(self):
        # Catches: a cheap helper model (haiku) recorded as the run's model.
        data = {"type": "result", "session_id": "s", "modelUsage": {"claude-haiku-5-5": {"costUSD": 0.01},
                                                  "claude-opus-5-5": {"costUSD": 0.5}}}
        self.assertEqual(claudecode.parse_result(json.dumps(data))["model"], "claude-opus-5-5")
        self.assertIsNone(claudecode.parse_result('{"type": "result", "session_id": "s"}')["model"])

    def test_parse_skills_used(self):
        # Catches: the skills a run used lost, or a non-Skill tool_use (Read) counted as one.
        skill = ('{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t%d", '
                 '"name": "%s", "input": %s}]}, "session_id": "s-1"}')
        lines = STREAM_OK.splitlines()
        stream = "\n".join([lines[0], skill % (1, "Skill", '{"skill": "omi-skills:execute"}'),
                            skill % (2, "Read", '{"file_path": "/runs/OMI-1/task.md"}'),
                            skill % (3, "Skill", '{"skill": "omi-skills:debug", "args": "x"}'), *lines[1:]])
        self.assertEqual(claudecode.parse_result(stream)["skills"], {"omi-skills:execute": 1, "omi-skills:debug": 1})
        self.assertEqual(claudecode.parse_result(STREAM_OK)["skills"], {})
        self.assertEqual(claudecode.parse_result("Killed")["skills"], {})

    def test_parse_error_result(self):
        # Catches: a run that hit max turns counted as success.
        result = claudecode.parse_result((FIXTURES / "claude-error.json").read_text(encoding="utf-8"))
        self.assertFalse(result["ok"])
        self.assertIn("error_max_turns", result["error"])
        self.assertEqual(result["session_id"], "s-2")   # kept: the session can still be resumed
        self.assertEqual(result["cost_usd"], 0.9)

    def test_parse_garbage(self):
        # Catches: a killed container (no JSON) crashing the pipeline instead of becoming a clear stop.
        for text in ("Killed", "", "[1, 2]", '{"session_id": "x"} trailing'):
            with self.subTest(text=text):
                result = claudecode.parse_result(text)
                self.assertFalse(result["ok"])
                self.assertTrue(result["error"])
                self.assertIsNone(result["cost_usd"])

    def test_parse_last_json_line(self):
        # Hooks or warnings may print before the final JSON object.
        text = "warning: something\n" + (FIXTURES / "claude-ok.json").read_text(encoding="utf-8")
        self.assertTrue(claudecode.parse_result(text)["ok"])

    def test_build_cmd(self):
        argv = claudecode.build_cmd("/runs/OMI-1/task.md", "engineer", "sonnet", "medium")
        self.assertEqual(argv[:2], ["claude", "-p"])
        self.assertIn("/runs/OMI-1/task.md", argv[2])
        self.assertEqual(argv[3:], ["--output-format", "stream-json", "--verbose", "--model", "sonnet", "--effort", "medium",
                                    "--dangerously-skip-permissions", "--plugin-dir", "/opt/omi/engineer"])
        self.assertNotIn(claudecode.TOKEN_ENV, " ".join(argv))

    def test_resume_cmd(self):
        # Catches: a resume dropping the profile's effort to Claude Code's default (medium), or its model to the
        # CLI's default (a session whose first request failed names none).
        argv = claudecode.resume_cmd("s-1", "/runs/OMI-1/fix-1.md", "reviewer", "m-one", "high")
        self.assertEqual(claudecode.resume_cmd("s-1", "/runs/OMI-1/fix-1.md", "reviewer", "m-one", "high",
                                               {"kind": "subscription"}), argv)   # the account changes nothing
        self.assertIn("/runs/OMI-1/fix-1.md", argv[2])
        joined = " ".join(argv)
        self.assertIn("--resume s-1 --model m-one", joined)
        self.assertIn("--effort high", joined)
        self.assertIn("--plugin-dir /opt/omi/reviewer", joined)
        self.assertIn("--output-format stream-json --verbose", joined)
        self.assertNotIn("--bare", joined)

    def test_resume_prompt_names_the_report_by_role(self):
        # Catches: a reviewer told to update a report "named in the task packet" (its message file is the review request).
        engineer = claudecode.resume_cmd("s-1", "/runs/K/fix-1.md", "engineer", "m-one", "high")[2]
        self.assertIn("named in the task packet", engineer)
        self.assertIn("Read the task packet again first: it may have changed.", engineer)
        for role in ("reviewer", "quality-control-engineer"):
            with self.subTest(role=role):
                prompt = claudecode.resume_cmd("s-1", "/runs/K/fix-1.md", role, "m-one", "high")[2]
                self.assertIn("Update the report file it names", prompt)
                self.assertNotIn("named in the task packet", prompt)
                self.assertEqual("Read the task packet again first" in prompt, role == "reviewer")

    def test_env_for_subscription(self):
        self.assertEqual(claudecode.env_for({"kind": "subscription", "protocol": None}, "tok", "engineer"),
                         {"CLAUDE_CODE_OAUTH_TOKEN": "tok"})

    def test_env_for_api_bearer_with_fast_model(self):
        account = {"kind": "api", "protocol": "anthropic-messages", "auth_header": "bearer",
                   "base_url": "https://api.deepseek.com/anthropic", "fast_model": "deepseek-chat"}
        self.assertEqual(claudecode.env_for(account, "sk-1", "engineer"),
                         {"ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic", "ANTHROPIC_AUTH_TOKEN": "sk-1",
                          "CLAUDE_CODE_OAUTH_TOKEN": "", "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-chat"})

    def test_env_for_api_key_without_base_url(self):
        # Catches: an empty ANTHROPIC_BASE_URL sent (claude would call "" instead of the default endpoint).
        account = {"kind": "api", "protocol": "anthropic-messages", "auth_header": "x-api-key",
                   "base_url": None, "fast_model": None}
        self.assertEqual(claudecode.env_for(account, "sk-2", "engineer"),
                         {"ANTHROPIC_API_KEY": "sk-2", "CLAUDE_CODE_OAUTH_TOKEN": ""})

    def test_env_for_other_protocol(self):
        with self.assertRaises(ValueError):
            claudecode.env_for({"kind": "api", "protocol": "openai-chat", "base_url": "https://x"}, "sk", "engineer")

    def test_resume_across_accounts_is_on(self):
        # Catches: the next account rerunning a limited step from scratch although spike S2 showed resume works.
        self.assertIs(claudecode.RESUME_ACROSS_ACCOUNTS, True)

    def test_transcript_glob(self):
        self.assertEqual(claudecode.transcript_glob("s-1"), "/home/node/.claude/projects/*/s-1.jsonl")

    def failed(self, text, **extra):
        return json.dumps({"type": "result", "subtype": "success", "is_error": True, "session_id": "s",
                           "result": text, **extra})

    def test_provider_unavailable_false_for_other_errors(self):
        # Catches: a run moved to another profile on an error that is not the model being down.
        quoted = "API Error: 503 upstream says 503."
        tool = json.dumps({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": quoted}]}})
        text = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": quoted}]}})
        for stdout, stderr in (("", "No active credentials for provider: x"),
                               (self.failed("API Error: 429 slow down", api_error_status=429), ""),
                               (self.failed(quoted, api_error_status=500), ""),
                               (self.failed("API Error: 500 boom"), ""),
                               (self.failed(f"the test printed {quoted}"), ""),
                               (json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                            "session_id": "s", "result": quoted}), ""),
                               (f"{tool}\n{text}\n" + self.failed("boom", api_error_status=None), ""),
                               (f"{tool}\n{text}", quoted)):
            with self.subTest(stdout=stdout, stderr=stderr):
                self.assertFalse(claudecode.provider_unavailable(stdout, stderr))

    def test_provider_unavailable_on_each_model_down_status(self):
        # Catches: a Claude Code run stopping as infra while another profile's model is up.
        for code in (502, 503, 504, 529):
            for line in (self.failed("upstream is down", api_error_status=code),
                         self.failed(f"API Error: {code} upstream says {code}."),
                         self.failed(f"API Error: {code} upstream says {code}.", api_error_status=None)):
                with self.subTest(line=line):
                    self.assertTrue(claudecode.provider_unavailable(line, ""))

    def test_model_down_error_names_code_and_model(self):
        # Catches: a stop that does not say which model was down, or a changed text for any other error.
        text = "API Error: 503 upstream says 503. " + "x" * 300
        line = self.failed(text, api_error_status=503)
        self.assertEqual(claudecode.parse_result(line, "sonnet")["error"], f"HTTP 503 from sonnet: {text[:200]}")
        self.assertEqual(claudecode.parse_result(line)["error"], f"HTTP 503: {text[:200]}")
        other = self.failed("API Error: 500 boom", api_error_status=500)
        self.assertEqual(claudecode.parse_result(other, "sonnet")["error"], "success: API Error: 500 boom")

    def test_start_locked_is_false(self):
        # Catches: a Claude Code run retried on the opencode-only locked-database message.
        self.assertFalse(claudecode.start_locked("", "Error: Unexpected error database is locked"))
        self.assertFalse(claudecode.start_locked("database is locked", ""))

    def test_pack_skills_prefixes_session_start(self):
        # Catches: in a container Claude Code gives the hook CLAUDE_PROJECT_DIR=/ws/<repo> but the settings
        # are in /ws, so the packed SessionStart must force CLAUDE_PROJECT_DIR=/ws; the source file and
        # everything else (Stop, matcher) stay equal.
        skills = PLUGIN.parent / "omi-skills"
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            role_dir = tmp / "role"
            shutil.copytree(skills, role_dir, ignore=shutil.ignore_patterns("__pycache__", "tests", ".git", "*.pyc"))
            source_path = role_dir / "hooks" / "hooks.json"
            source_before = source_path.read_bytes()
            dest = tmp / "dest"
            claudecode.pack_skills(role_dir, "engineer", dest)
            packed_path = dest / "omi" / "engineer" / "hooks" / "hooks.json"
            packed = json.loads(packed_path.read_text(encoding="utf-8"))
            source = json.loads(source_before.decode("utf-8"))
            self.assertEqual(source_path.read_bytes(), source_before)
            for group in source["hooks"]["SessionStart"]:
                for hook in group["hooks"]:
                    hook["command"] = "CLAUDE_PROJECT_DIR=/ws " + hook["command"]
            self.assertEqual(packed, source)

    def test_pack_skills_without_session_start_fails(self):
        # Catches: a hooks.json that loses its SessionStart silently shipping an image whose Claude Code
        # agents read no conventions.
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            role_dir = tmp / "role"
            (role_dir / "hooks").mkdir(parents=True)
            (role_dir / "hooks" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": []}}),
                                                             encoding="utf-8")
            with self.assertRaises(ConfigError) as ctx:
                claudecode.pack_skills(role_dir, "engineer", tmp / "dest")
            self.assertIn("hooks/hooks.json", str(ctx.exception))

    def test_claudecode_interface(self):
        self.assertEqual(claudecode.files_for("engineer", {"kind": "subscription"}, "rules", "sonnet", "high"),
                         {"/ws/.claude/AGENTS.md": "rules"})
        self.assertTrue(claudecode.can_resume({"kind": "subscription"}))
        self.assertTrue(claudecode.can_resume({"kind": "api", "protocol": "anthropic-messages"}))
        self.assertFalse(claudecode.can_resume({"kind": "api", "protocol": "openai-chat"}))
        self.assertTrue(claudecode.session_gone("", "No conversation found with session ID x"))
        self.assertFalse(claudecode.session_gone("", "Error: boom"))
        self.assertEqual((claudecode.NAME, claudecode.HOME, claudecode.IMAGE_LAYER),
                         ("claudecode", "/home/node/.claude", ""))


if __name__ == "__main__":
    unittest.main()
