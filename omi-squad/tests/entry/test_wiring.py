"""Wiring (entry/wiring): the bridges between the feature ports and the use cases they call."""
from unittest import mock

from fake_squad import PipelineBase
from omi_squad.shared.domain.errors import SquadError


class WiringTests(PipelineBase):
    def test_agents_bridge_forwards_profile(self):
        # Catches: the wiring bridge dropping `profile` before agents' resume.
        from omi_squad.entry import wiring
        with mock.patch.object(wiring.agents_dispatch, "resume") as resume:
            wiring._Agents(self.sq, self.board).resume("OMI-2", "/runs/OMI-2/fix-1.md", "eng-b")
        self.assertEqual(resume.call_args.kwargs["profile"], "eng-b")

    def test_agents_bridge_forwards_prefer(self):
        # Catches: the wiring bridge dropping `prefer` before agents' resume.
        from omi_squad.entry import wiring
        with mock.patch.object(wiring.agents_dispatch, "resume") as resume:
            wiring._Agents(self.sq, self.board).resume("OMI-2", "/runs/OMI-2/fix-1.md", prefer="eng-b")
        self.assertEqual(resume.call_args.kwargs["prefer"], "eng-b")

    def test_agents_bridge_forwards_finished(self):
        # Catches: the wiring bridge dropping `finished` before agents' collect.
        from omi_squad.entry import wiring
        with mock.patch.object(wiring.agents_collect, "collect") as collected:
            wiring._Agents(self.sq, self.board).collect("OMI-2", finished=True)
        self.assertEqual(collected.call_args.kwargs["finished"], True)

    def test_refresh_packet_writes_the_current_body(self):
        # Catches: a review or fix round reading a task.md older than the item's body on the board.
        from omi_squad.entry import wiring
        wiring._Agents(self.sq, self.board).refresh_packet("OMI-2")
        self.board.call("edit", "OMI-2", "--body", "A brand new body")
        wiring._Agents(self.sq, self.board).refresh_packet("OMI-2")
        text = (self.sq.root / ".omi" / "squad" / "runs" / "OMI-2" / "task.md").read_text(encoding="utf-8")
        self.assertIn("A brand new body", text)

    def test_check_design_reads_the_items_design_on_the_board(self):
        # Catches: a bridge that checks no item, so `split` lets a sub-task go on with a design nobody approved.
        from omi_squad.entry import wiring
        agents = wiring._Agents(self.sq, self.board)
        agents.check_design("OMI-2")
        self.board.call("link", "OMI-2", "design", "docs/design/users/list.html")
        with self.assertRaisesRegex(SquadError, "^OMI-2: design docs/design/users not found on the board"):
            agents.check_design("OMI-2")

    def test_pipeline_ports_get_stderr_warnings(self):
        # Catches: pipeline Ports without the StderrWarnings adapter the suite warning needs.
        from omi_squad.entry import wiring
        from omi_squad.shared.adapters.stderr_warnings import StderrWarnings
        self.assertIsInstance(wiring.pipeline_ports(self.sq, self.board).warnings, StderrWarnings)

    def test_pipeline_lock_and_agents_share_one_live_signs(self):
        # Catches: the pipeline's MergeLock and its agents signing through different LiveSigns, so a gate
        # wait is written by a thread that never started the key.
        from omi_squad.entry import wiring
        from omi_squad.pipeline.adapters.merge_lock import MergeLock as MergeLockAdapter
        from omi_squad.shared.adapters.live_signs import LiveSigns
        p = wiring.pipeline_ports(self.sq, self.board)
        self.assertIsInstance(p.merge_lock, MergeLockAdapter)
        signs = getattr(p.merge_lock, "signs", None)
        self.assertIsInstance(signs, LiveSigns)
        agents = p.agents
        self.assertIsInstance(agents, wiring._Agents)
        self.assertIs(getattr(agents, "signs", None), signs)
        self.assertIs(wiring.agents_ports(self.sq, self.board, signs=signs).signs, signs)
        # Quality shares the same way.
        q = wiring.quality_ports(self.sq, self.board)
        q_signs = getattr(q.locks, "signs", None)
        self.assertIsInstance(q_signs, LiveSigns)
        self.assertIs(q.signs, q_signs)
        self.assertIs(getattr(q.agents, "signs", None), q_signs)
        self.assertIsNot(q_signs, signs)   # one LiveSigns per command's ports
        # Workspace passes none: its lock never signs.
        w = wiring.workspace_ports(self.sq, self.board)
        self.assertIsNone(getattr(w.locks, "signs", None))
        self.assertIsNone(wiring.agents_ports(self.sq, self.board).signs)
