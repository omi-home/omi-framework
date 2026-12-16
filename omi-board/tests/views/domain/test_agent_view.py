"""omi_board.views.domain.agent_view: the last run matching a slot prefix, for the board's agent seats."""
import unittest

from omi_board.views.domain.agent_view import EVENT_LIMIT, agent


def run(slot, model="opus"):
    return {"slot": slot, "model": model, "effort": "high", "profile": "engineer", "harness": "claudecode",
            "account": "a", "outcome": "pass", "at": "2026-12-16T00:00:00.000Z", "extra": "ignored"}


class AgentView(unittest.TestCase):
    def test_agent_picks_the_last_run_with_the_prefix(self):
        # Catches: the board showing a stale first engineer, or copying fields the page does not read.
        runs = [run("eng-1"), run("rev-1"), run("eng-2", model="sonnet")]
        self.assertEqual(agent(runs, "eng")["slot"], "eng-2")
        self.assertEqual(agent(runs, "eng")["model"], "sonnet")
        self.assertEqual(set(agent(runs, "eng")),
                         {"slot", "model", "effort", "profile", "harness", "account", "outcome", "at"})
        self.assertEqual(agent(runs, "rev")["slot"], "rev-1")

    def test_agent_is_none_without_a_matching_run(self):
        self.assertIsNone(agent([], "eng"))
        self.assertIsNone(agent([run("other")], "eng"))
        self.assertIsNone(agent([run(None)], "eng"))

    def test_event_limit(self):
        self.assertEqual(EVENT_LIMIT, 30)


if __name__ == "__main__":
    unittest.main()
