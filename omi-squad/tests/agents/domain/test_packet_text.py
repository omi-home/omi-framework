"""Packet text rules (agents/domain/packet_text): plan sections, design features, finding lines."""
import sys
from pathlib import Path

if str(Path(__file__).resolve().parents[3] / "scripts") not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import unittest
from pathlib import Path, PurePosixPath

from omi_squad.agents.domain import packet_text
from omi_squad.shared.domain.errors import SquadError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


class PacketText(unittest.TestCase):
    def test_plan_sections(self):
        sections = packet_text.plan_sections((FIXTURES / "plan-design.md").read_text(encoding="utf-8"))
        self.assertEqual(sections["Global Constraints"], "- Go 1.25; no new dependency.\n- Copy is English.")
        self.assertEqual(sections["Review Focus"], "1. Empty list shows the empty state.")
        self.assertEqual(packet_text.plan_sections("# x\n")["Global Constraints"], "")

    def test_design_folder_and_screen_file_both_resolve(self):
        self.assertEqual(packet_text.design_feature("docs/design/orders"), PurePosixPath("docs/design/orders"))
        self.assertEqual(packet_text.design_feature("docs/design/orders/list.html"),
                         PurePosixPath("docs/design/orders"))
        self.assertEqual(packet_text._design_feature("docs/design/orders"), PurePosixPath("docs/design/orders"))
        with self.assertRaises(SquadError):
            packet_text.design_feature("docs/design")

    def test_finding_line(self):
        f = {"key": "F-1", "repo": "sandbox/api", "file": "a.go", "line_start": 3, "line_end": 5,
             "severity": "nit", "text": "tidy"}
        self.assertEqual(packet_text._finding_line(f), "- F-1 sandbox/api/a.go:L3-5 nit: tidy")
        f["line_end"] = None
        self.assertEqual(packet_text._finding_line(f), "- F-1 sandbox/api/a.go:L3 nit: tidy")


if __name__ == "__main__":
    unittest.main()
