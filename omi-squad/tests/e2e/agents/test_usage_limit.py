"""The agent run, dispatch, resume and collect against the fake Docker: real git jobs, scripted agent, real board."""
import unittest
from unittest import mock

from fake_squad import add_account
from helpers import STREAM_LIMIT
from omi_squad.agents.use_cases.dispatch import dispatch, resume
from omi_squad.entry import wiring
from omi_squad.pipeline.use_cases import merge
from omi_squad.pipeline.use_cases.run import run
from omi_squad.shared.adapters.harness import claudecode
from omi_squad.shared.adapters.harness import registry as harness
from omi_squad.shared.adapters.run_state import RunState
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain.errors import SquadError

LIMITED = STREAM_LIMIT
EVENT = ('{"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": {"five_hour": '
         '{"utilization": %s, "resetsAt": 4102444800, "status": "%s"}}}}')
DOWN = ('{"type": "result", "subtype": "success", "is_error": true, "api_error_status": 503, "session_id": "s-9", '
        '"result": "API Error: 503 upstream says 503. This is a server-side issue, usually temporary"}')


from e2e.agents import test_runs


class UsageLimit(unittest.TestCase):
    """A usage limit on one subscription moves the step to the next one, without counting an attempt."""
    setUp, tearDown, add_account = test_runs.Runs.setUp, test_runs.Runs.tearDown, test_runs.Runs.add_account
    harness_env, dispatch = test_runs.Runs.harness_env, test_runs.Runs.dispatch

    def limited_on(self, *tokens, stdout=LIMITED, ok_event=EVENT % (0.3, "allowed")):
        """The harness hits the usage limit under these tokens; under any other it works, printing ok_event."""
        works = self.fake.agent

        def agent(slot, argv, cwd):
            if self.harness_env()["CLAUDE_CODE_OAUTH_TOKEN"] in tokens:
                return stdout
            return ok_event + "\n" + works(slot, argv, cwd)
        self.fake.agent = agent

    def spy(self):
        self.board.call = mock.Mock(wraps=self.board.call)
        return lambda *args: [c for c in self.board.call.call_args_list if c.args[:len(args)] == args]

    def usage(self, name):
        account = next(a for a in self.board.call("squad-config", "show")["accounts"] if a["name"] == name)
        return account["usage"]["five_hour"], account["resting_until"]

    def test_limit_text_fails_over_to_next_subscription(self):
        # Catches: a usage limit stopping the wave (or counting an attempt) while another subscription has quota.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        calls = self.spy()
        with mock.patch.object(claudecode, "RESUME_ACROSS_ACCOUNTS", False):   # the rerun path
            self.assertEqual(self.dispatch().kind, "ok")
        rests = calls("squad-config", "account", "rest")
        self.assertEqual([c.args[3] for c in rests], ["A"])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "ok")])
        self.assertEqual(rows[0]["slot"], rows[1]["slot"])
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)
        self.assertEqual(RunState(self.sq).load("OMI-2")["engineer_session"], "s-1")
        self.assertEqual(self.usage("A")[0]["utilization"], 0.99)   # A's event forwarded
        self.assertEqual(self.usage("B")[0]["utilization"], 0.3)    # B's event forwarded
        self.assertIsNotNone(self.usage("A")[1])
        self.assertEqual([p.name for p in self.fake.runs("OMI-2").glob("run-*.json")], ["run-1.json"])
        self.assertEqual(len(self.fake.harness_argvs()), 2)
        self.assertEqual(self.fake.harness_argvs()[0], self.fake.harness_argvs()[1])   # rerun, not resume (resume off)

    def test_limited_event_rests_until_its_reset(self):
        # Catches: a rejected rate_limit_event ignored because the result text did not match.
        self.add_account("B", "tok-B", "--kind", "subscription")
        event = EVENT % (1.0, "rejected")
        self.limited_on("tok-A", stdout=event + '\n{"type": "result", "is_error": true, "session_id": "s-9", '
                                              '"result": "limit"}')
        calls = self.spy()
        self.assertEqual(self.dispatch().kind, "ok")
        self.assertEqual(calls("squad-config", "account", "rest"), [])   # the board rested A from the event
        self.assertEqual(self.usage("A")[1], "2100-01-01T00:00:00.000Z")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "ok")])

    def test_finished_run_with_limited_event_is_kept(self):
        # Catches: a run that finished its work thrown away because its quota ran out at the end.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("none", ok_event=EVENT % (1.0, "rejected"))
        self.assertEqual(self.dispatch().kind, "ok")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "ok")])
        self.assertEqual(self.usage("A")[1], "2100-01-01T00:00:00.000Z")

    def test_finished_run_survives_a_failed_usage_forward(self):
        # Catches: a finished run losing its run file and its push because the board refused the event lines.
        self.limited_on("none")
        self.board.usage = mock.Mock(side_effect=SquadError("omi-board: usage refused"))
        with mock.patch("sys.stderr") as err:
            self.assertEqual(self.dispatch().kind, "ok")
        self.board.usage.assert_called_once()
        self.assertTrue((self.fake.runs("OMI-2") / "run-1.json").exists())
        self.assertTrue((self.fake.runs("OMI-2") / "finish.json").exists())
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "ok")])
        self.assertIn("usage refused", "".join(c.args[0] for c in err.write.call_args_list))

    def test_every_subscription_limited_is_quota(self):
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A", "tok-B")
        outcome = self.dispatch()
        self.assertEqual(outcome.kind, "quota")
        self.assertTrue(outcome.detail.startswith("every subscription resting until "), outcome.detail)
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["account"], r["outcome"]) for r in rows], [("A", "usage_limit"), ("B", "usage_limit")])
        self.assertEqual(list(self.fake.runs("OMI-2").glob("run-*.json")), [])
        self.assertFalse(list((self.sq.root / ".omi" / "squad" / "slots").glob("*.lock")))

    def test_pinned_account_limited_is_quota_naming_it(self):
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "add", "engineer-a", "--role", "engineer", "--model", "sonnet",
                        "--effort", "medium", "--account", "A")
        self.sq = settings_file.load(self.sq.root)
        self.limited_on("tok-A")
        outcome = dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer-a", None, None)
        self.assertEqual(outcome.kind, "quota")
        self.assertTrue(outcome.detail.startswith("A resting until "), outcome.detail)
        self.assertEqual([r["account"] for r in self.board.call("agent-run", "list", "OMI-2")["runs"]], ["A"])

    def test_resume_across_accounts(self):
        # With spike S2 confirmed, the next account resumes the limited session instead of starting over.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        self.assertEqual(self.dispatch().kind, "ok")
        first, argv = self.fake.harness_argvs()
        second = " ".join(argv)
        self.assertIn("--resume s-9", second)
        self.assertEqual(argv[argv.index("--model") + 1], first[first.index("--model") + 1])   # the profile's
        self.assertIn("/runs/OMI-2/usage-limit-1.md", second)

    def test_limit_moves_to_the_next_profile_of_the_level(self):
        # Catches: a limited pinned profile stopping quota while another profile of the level can run, or the
        # session resumed on a profile with another model (it must rerun from the pushed branch).
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        for name, model, account in (("low-b", "sonnet", "B"), ("low-a", "haiku", "A")):
            self.board.call("squad-config", "profile", "add", name, "--role", "engineer", "--model", model,
                            "--effort", "low", "--level", "low", "--account", account)
        self.board.call("edit", "OMI-2", "--level", "low")
        self.limited_on("tok-B")
        self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None).kind, "ok")
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        self.assertEqual([(r["profile"], r["account"], r["outcome"]) for r in rows],
                         [("low-b", "B", "usage_limit"), ("low-a", "A", "ok")])
        second = self.fake.harness_argvs()[1]
        self.assertNotIn("--resume", second)
        self.assertEqual(second[second.index("--model") + 1], "haiku")
        self.assertIn("/runs/OMI-2/task.md", " ".join(second))

    def harness_containers(self):
        return [slot for slot, argv in self.fake.calls if argv[0] == "claude"]

    def test_usage_limit_to_other_profile_gets_new_container(self):
        # Catches: another profile's run reusing the limited profile's container, losing the work volume, or a
        # container left running after the switch.
        self.add_account("B", "sk-b", "--kind", "api", "--protocol", "anthropic-messages",
                         "--base-url", "https://api.example.com/anthropic")
        self.board.call("squad-config", "account", "models", "B", "--add", "kimi-k2", "--fast", "kimi-k2")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        for name, model, account in (("engineer-a", "sonnet", "A"), ("engineer-alt", "kimi-k2", "B")):
            self.board.call("squad-config", "profile", "add", name, "--role", "engineer", "--model", model,
                            "--effort", "medium", "--level", "low", "--account", account)
        self.board.call("edit", "OMI-2", "--level", "low")
        self.limited_on("tok-A")
        self.assertEqual(dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", None, None, None).kind, "ok")
        first, second = (self.fake.cname("omi-2-ws-engineer-a-sonnet-medium"),
                         self.fake.cname("omi-2-ws-engineer-alt-kimi-k2-medium"))
        self.assertEqual(self.harness_containers(), [first, second])
        work = f"omi-{self.sq.label}-omi-2-work:/ws"
        self.assertEqual([c[c.index("--name") + 1] for c in self.fake.docker.named("run") if work in c],
                         [first, second])
        self.assertIn((second, ["git", "reset", "-q", "--hard"]), self.fake.calls)   # rerun in the new container
        self.assertEqual((self.fake.docker.running, self.fake.docker.stopped), (set(), {first, second}))
        self.assertEqual(RunState(self.sq).load("OMI-2")["attempts"], 0)

    def test_usage_limit_same_profile_other_account_same_container(self):
        # Catches: a new container (and a lost workspace) for the same profile on another account.
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.limited_on("tok-A")
        outcome = dispatch(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "engineer", "claude-sonnet-5-5", None)
        self.assertEqual(outcome.kind, "ok")
        name = self.fake.cname("omi-2-ws-engineer-sonnet-5-5-medium")
        self.assertEqual(self.harness_containers(), [name, name])
        self.assertEqual(len(self.fake.docker.named("run")), 1)
        self.assertEqual(self.fake.docker.running, set())

    def test_reviewer_switch_prepares_the_new_container_before_resuming(self):
        # Catches: a reviewer resuming its limited session in another profile's container with an empty /ws
        # (reviewer containers share no work volume).
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("edit", "OMI-2", "--level", "medium")
        self.dispatch()
        self.board.call("squad-config", "profile", "remove", "reviewer-medium")
        for name, account in (("reviewer-a", "A"), ("reviewer-b", "B")):
            self.board.call("squad-config", "profile", "add", name, "--role", "reviewer", "--model", "sonnet",
                            "--effort", "medium", "--level", "medium", "--account", account)
        reviews = self.fake.reviewer
        self.fake.reviewer = lambda slot, argv, cwd: (
            LIMITED if self.harness_env()["CLAUDE_CODE_OAUTH_TOKEN"] == "tok-A" else reviews(slot, argv, cwd))
        start = len(self.fake.calls)
        with mock.patch.object(claudecode, "RESUME_ACROSS_ACCOUNTS", True):
            outcome = resume(wiring.agents_ports(self.sq, self.board), self.sq, "OMI-2", "/runs/OMI-2/review-request.md", role="reviewer")
        self.assertEqual(outcome.kind, "ok", outcome.detail)
        second = self.fake.cname("omi-2-ws-reviewer-b-sonnet-medium")
        calls = [argv for slot, argv in self.fake.calls[start:] if slot == second]
        harness = [i for i, argv in enumerate(calls) if argv[0] == "claude"]
        prepare = [i for i, argv in enumerate(calls) if argv[1:3] == ["/opt/omi/jobs/slot_job.py", "prepare"]]
        self.assertEqual(len(harness), 1)
        self.assertIn("--resume", calls[harness[0]])   # the limited session goes on
        self.assertTrue(prepare and prepare[0] < harness[0], calls)


class ModelDown(unittest.TestCase):
    """A Claude Code engineer whose model answers 503 goes on with another profile of the level (OMI-633)."""
    setUp, tearDown, add_account = test_runs.Runs.setUp, test_runs.Runs.tearDown, test_runs.Runs.add_account
    harness_env, limited_on = test_runs.Runs.harness_env, UsageLimit.limited_on

    def run_task(self, *profiles):
        """`run OMI-2` with these (name, model, account) engineer profiles of its level; account A's model is down."""
        self.add_account("B", "tok-B", "--kind", "subscription")
        self.board.call("squad-config", "profile", "remove", "engineer-low")
        for name, model, account in profiles:
            self.board.call("squad-config", "profile", "add", name, "--role", "engineer", "--model", model,
                            "--effort", "low", "--level", "low", "--account", account)
        self.board.call("edit", "OMI-2", "--level", "low")
        self.limited_on("tok-A", stdout=DOWN)
        with mock.patch.object(merge, "POLL_SECONDS", 0.05):
            stops = run(wiring.pipeline_ports(self.sq, self.board), self.sq, ["OMI-2"])
        rows = self.board.call("agent-run", "list", "OMI-2")["runs"]
        return stops[0], [(r["profile"], r["account"], r["outcome"]) for r in rows]

    def test_model_down_goes_on_with_another_account_and_merges(self):
        # Catches: a Claude Code run stopping as infra while another account's profile can run.
        stop, rows = self.run_task(("low-a", "sonnet", "A"), ("low-b", "sonnet", "B"))
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual(rows, [("low-a", "A", "error"), ("low-b", "B", "ok")])
        self.assertIn("--resume s-9 --model sonnet", " ".join(self.fake.harness_argvs()[1]))

    def test_model_down_with_another_model_starts_a_new_session(self):
        # Catches: the session of a model that is down resumed, which keeps that model.
        stop, rows = self.run_task(("low-a", "sonnet", "A"), ("low-b", "haiku", "B"))
        self.assertEqual(stop.kind, "merged", stop.detail)
        self.assertEqual(rows, [("low-a", "A", "error"), ("low-b", "B", "ok")])
        second = self.fake.harness_argvs()[1]
        self.assertNotIn("--resume", second)
        self.assertEqual(second[second.index("--model") + 1], "haiku")

    def test_model_down_with_no_profile_left_is_infra_naming_the_model(self):
        stop, rows = self.run_task(("low-a", "sonnet", "A"))
        self.assertEqual(stop.kind, "infra", stop.detail)
        self.assertIn("HTTP 503 from sonnet", stop.detail)
        self.assertIn("no other engineer profile", stop.detail)
        self.assertEqual(rows, [("low-a", "A", "error")])


if __name__ == "__main__":
    unittest.main()
