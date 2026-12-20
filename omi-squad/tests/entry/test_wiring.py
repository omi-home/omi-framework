"""Wiring (entry/wiring): the bridges between the feature ports and the use cases they call."""
from unittest import mock

from fake_squad import PipelineBase


class WiringTests(PipelineBase):
    def test_agents_bridge_forwards_profile(self):
        # Catches: the wiring bridge dropping `profile` before agents' resume.
        from omi_squad.entry import wiring
        with mock.patch.object(wiring.agents_dispatch, "resume") as resume:
            wiring._Agents(self.sq, self.board).resume("OMI-2", "/runs/OMI-2/fix-1.md", "eng-b")
        self.assertEqual(resume.call_args.kwargs["profile"], "eng-b")
