"""Task packet building (agents/use_cases/build_packet): sections in order, context copies, design gate, findings."""
import json
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path, PurePosixPath

from helpers import PLUGIN, make_root
from fake_ports import FakeBoard, FakeFiles, FakeTemplates, fake_ports
from omi_squad.agents.use_cases import build_packet
from omi_squad.agents.use_cases.build_packet import _copy_context
from omi_squad.shared.domain.squad import Squad
from omi_squad.entry import wiring
from omi_squad.shared.adapters.board_client import BoardClient
from omi_squad.shared.adapters import settings_file
from omi_squad.shared.domain.errors import SquadError

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
SCRIPT = PLUGIN.parent / "omi-board" / "scripts" / "omi_board.py"
HEADINGS = ["# OMI-2: Orders list", "## Task", "## Global Constraints", "## Also fix", "## Context", "## Report"]


class Packet(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_root(Path(self._tmp.name) / "ws")
        (self.root / "docs" / "plans").mkdir(parents=True)
        (self.root / "docs" / "specs").mkdir(parents=True)
        shutil.copy(FIXTURES / "plan-design.md", self.root / "docs" / "plans" / "shop.md")
        (self.root / "docs" / "specs" / "shop.md").write_text("# Shop spec\n", encoding="utf-8")
        shutil.copytree(FIXTURES / "design", self.root / "docs" / "design")
        self.board = BoardClient(self.root, SCRIPT)
        self.board.call("import-plan", "docs/plans/shop.md", "--repo", "sandbox/api")   # OMI-1 feature, OMI-2, OMI-3

    def tearDown(self):
        self._tmp.cleanup()

    def runs(self, key):
        return self.root / ".omi" / "squad" / "runs" / key

    def add_finding(self, file, severity="nit", text="tidy"):
        return self.board.finding("add", "--repo", "sandbox/api", "--file", file, "--line", "3",
                                  "--severity", severity, "--text", text)["keys"][0]

    def test_packet_sections_in_order(self):
        # Catches: the engineer missing the constraints, the branch, or where to write the report.
        self.add_finding("web/orders.go")
        path = build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2")
        self.assertEqual(path, self.runs("OMI-2") / "task.md")
        text = path.read_text(encoding="utf-8")
        positions = [text.index(h + "\n") for h in HEADINGS]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Branch: task/OMI-2 (already checked out in /ws/sandbox/api)", text)
        self.assertIn(self.board.show("OMI-2")["body"], text)
        self.assertIn("- Go 1.25; no new dependency.", text)
        self.assertIn("/runs/OMI-2/report.md", text)
        self.assertIn("Status: DONE | BLOCKED | NEEDS_DECISION", text)
        self.assertIn("/runs/OMI-2/context/spec/shop.md", text)
        self.assertTrue((self.runs("OMI-2") / "context" / "plan" / "shop.md").exists())
        self.assertTrue((self.runs("OMI-2") / "context" / "spec" / "shop.md").exists())

    def _packet(self, key="OMI-2"):
        sq = settings_file.load(self.root)
        return build_packet.build(wiring.agents_ports(sq, self.board), sq, key, f"task/{key}").read_text(encoding="utf-8")

    def test_files_section_lists_the_board_files(self):
        # Catches: the packet showing only the Files block of the item's text, not the board's list.
        self.board.call("edit", "OMI-2", "--file", "create:web/a.go", "--file", "test:web/a_test.go")
        text = self._packet()
        self.assertLess(text.index("## Task\n"), text.index("## Files\n"))
        self.assertLess(text.index("## Files\n"), text.index("## Global Constraints\n"))
        self.assertIn("The gate checks this list; it wins over a Files block in the task text above.\n\n"
                      "- create: web/a.go\n- test: web/a_test.go\n\n"
                      "Commit, then run this. One kind of line may stay: an uncollected-test line, which only main "
                      "can fix. A file outside Files is excused by \"Ruling: <path> <reason>\" in the report, a "
                      "comment the change made wrong by \"Ruling: comment <path> <reason>\": write the report "
                      "first, then run this until it exits 0. Never edit .omi/omi-setting.json or an unrelated "
                      "file to clear a line:\n"
                      "python3 /opt/omi/omi-lint/scripts/omi-lint.py check --root /ws --task /runs/OMI-2/lint.json\n\n"
                      "## ", text)

    def test_files_section_follows_a_change_on_the_board(self):
        self.board.call("edit", "OMI-2", "--file", "create:web/a.go")
        self._packet()
        self.board.call("edit", "OMI-2", "--file", "modify:web/b.go")
        text = self._packet()
        self.assertIn("- modify: web/b.go", text)
        self.assertNotIn("web/a.go", text)

    def test_no_files_no_files_section(self):
        self.board.call("edit", "OMI-2", "--file", "none")
        self.assertNotIn("## Files", self._packet())

    def test_no_findings_no_also_fix(self):
        text = build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2").read_text(encoding="utf-8")
        self.assertNotIn("## Also fix", text)

    def test_design_not_approved_refused(self):
        item = self.board.show("OMI-3")
        with self.assertRaises(SquadError) as ctx:
            build_packet.check_design(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), item)
        self.assertEqual(str(ctx.exception),
                         "OMI-3: design not approved: omi_board.py doc approve docs/design/users")

    def test_build_does_not_repeat_the_design_check(self):
        # Catches: doc sync + doc show run twice per dispatch (dispatch already checks).
        with mock.patch.object(build_packet, "check_design") as check:
            build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-3", "task/OMI-3")
        check.assert_not_called()

    def test_design_approved_on_the_board(self):
        self.board.call("doc", "approve", "docs/design/users")
        build_packet.check_design(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), self.board.show("OMI-3"))
        build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-3", "task/OMI-3")
        self.assertTrue((self.runs("OMI-3") / "context" / "design" / "users" / "list.html").exists())

    def test_design_changed_since_approval_refused(self):
        self.board.call("doc", "approve", "docs/design/users")
        (self.root / "docs" / "design" / "users" / "list.html").write_text("<p>new</p>\n", encoding="utf-8")
        with self.assertRaises(SquadError) as ctx:
            build_packet.check_design(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), self.board.show("OMI-3"))
        self.assertEqual(str(ctx.exception), "OMI-3: design changed since approval: omi_board.py doc diff "
                                             "docs/design/users, then doc approve docs/design/users")

    def test_design_copied_when_approved(self):
        # orders holds a legacy 'approved' file: the board's first sync takes it as approved.
        build_packet.check_design(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), self.board.show("OMI-2"))
        build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2")
        design = self.runs("OMI-2") / "context" / "design"
        self.assertTrue((design / "design-system.md").exists())
        self.assertTrue((design / "orders" / "list.html").exists())
        self.assertTrue((design / "orders" / "notes.md").exists())
        self.assertFalse((design / "orders" / "approved").exists())
        self.assertEqual(self.board.doc("docs/design/orders")["approved_by"], "legacy")
        self.assertFalse((design / "users").exists())

    def test_also_fix_and_planned(self):
        # Catches: findings on other files pulled in (scope creep), a risk riding along, or not marked planned.
        f1 = self.add_finding("web/orders.go")
        risk = self.add_finding("web/routes.go", "risk", "unchecked error")
        other = self.add_finding("web/users.go")
        text = build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2").read_text(encoding="utf-8")
        self.assertIn(f"{f1} sandbox/api/web/orders.go:L3 nit: tidy", text)
        self.assertNotIn(risk, text)
        self.assertNotIn(other, text)
        self.assertIn('\nFix each in its own commit with "(F-n)" in the subject. The type fits the change: "fix:" only '
                      'when behaviour changes, else "refactor:", "test:" or "docs:". Or write "Ruling: skip F-n <reason>" '
                      'in the report.\n', text)
        self.assertIn('If a fix needs a file outside this task\'s Files, do not touch that file: '
                      'write "Ruling: skip F-n outside Files: <path>" instead.', text)
        self.assertEqual(self.board.finding("show", f1)["status"], "planned")
        self.assertEqual(self.board.finding("show", risk)["status"], "open")
        self.assertEqual(self.board.finding("show", other)["status"], "open")

    def test_rebuild_keeps_findings(self):
        f1 = self.add_finding("web/orders.go")
        build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2")
        text = build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2").read_text(encoding="utf-8")
        self.assertIn(f"{f1} sandbox/api/web/orders.go:L3 nit: tidy", text)
        self.assertEqual(self.board.finding("show", f1)["fixed_by"], "OMI-2")

    def _pc_board(self):
        return FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "body": "build it",
                               "parent": None, "effective_level": "medium", "files": [], "links": []})

    def _pc_sq(self):
        return Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                     gate_slots=1, profiles={}, apps=[], label="x", constraints="docs/constraints.md")

    def test_project_constraints_section_before_global(self):
        # Catches: the rules living only in the plan (copied by hand, forgotten), or after Global Constraints.
        fake_board = self._pc_board()
        fake_files = FakeFiles(workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n",
                                          "docs/constraints.md": "- Every test names the bug it catches.\n"})
        fake_board.item["links"] = [{"kind": "plan", "target": "docs/plans/shop.md"}]
        build_packet.build(fake_ports(board=fake_board, files=fake_files), self._pc_sq(), "OMI-2", "task/OMI-2")
        text = fake_files.read("OMI-2", "task.md")
        self.assertLess(text.index("## Project Constraints\n"), text.index("## Global Constraints\n"))
        self.assertIn("These hold for every task. When one contradicts the task or the Global Constraints, "
                      "do not choose: finish with `Status: NEEDS_DECISION` and quote both lines, "
                      "with your recommended answer.\n\n- Every test names the bug it catches.\n\n"
                      "## Global Constraints", text)

    def test_project_constraints_rebuilt_from_changed_file(self):
        # Catches: the packet cached at dispatch (stale rules after the file is edited mid-run).
        fake_files = FakeFiles(workspace={"docs/constraints.md": "- Old rule.\n"})
        ports = fake_ports(board=self._pc_board(), files=fake_files)
        build_packet.build(ports, self._pc_sq(), "OMI-2", "task/OMI-2")
        self.assertIn("- Old rule.", fake_files.read("OMI-2", "task.md"))
        fake_files.workspace["docs/constraints.md"] = "- New rule.\n"
        build_packet.build(ports, self._pc_sq(), "OMI-2", "task/OMI-2")
        text = fake_files.read("OMI-2", "task.md")
        self.assertIn("- New rule.", text)
        self.assertNotIn("- Old rule.", text)

    def test_no_constraints_key_no_project_section(self):
        # Catches: an empty `## Project Constraints` section in every packet without the key.
        self.assertNotIn("## Project Constraints", self._packet())

    def test_constraints_file_gone_at_build_raises(self):
        # Catches: a packet built silently without the rules after the file disappeared or became BOM-only.
        for content in (None, " \n", "﻿\n\n"):
            with self.subTest(content=content):
                workspace = {} if content is None else {"docs/constraints.md": content}
                ports = fake_ports(board=self._pc_board(), files=FakeFiles(workspace=workspace))
                with self.assertRaises(SquadError) as ctx:
                    build_packet.build(ports, self._pc_sq(), "OMI-2", "task/OMI-2")
                self.assertIn("docs/constraints.md", str(ctx.exception))

    def test_constraints_file_not_utf8_at_build_raises(self):
        # Catches: a packet built silently without the rules after the file became undecodable.
        class UndecodableFiles(FakeFiles):
            def read_workspace(self, rel):
                raise UnicodeDecodeError("utf-8", b"\xff\xfe", 0, 1, "invalid start byte")

        ports = fake_ports(board=self._pc_board(), files=UndecodableFiles())
        with self.assertRaises(SquadError) as ctx:
            build_packet.build(ports, self._pc_sq(), "OMI-2", "task/OMI-2")
        self.assertIn("docs/constraints.md", str(ctx.exception))

    _LAYOUT_APP = {"path": "sandbox/api/services/identity", "stack": "go",
                   "layers": {"internal/domain": [], "internal/app": ["internal/domain"]},
                   "pure_layers": ["internal/domain"]}

    def _layout_sq(self, apps, constraints=None):
        return Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                     gate_slots=1, profiles={}, apps=apps, label="x", constraints=constraints)

    def test_layout_section_before_global_constraints(self):
        # Catches: the engineer's declared layout missing from the packet, or after the constraints.
        files = FakeFiles(workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n"})
        ports = fake_ports(board=self._pc_board(), files=files)
        build_packet.build(ports, self._layout_sq([self._LAYOUT_APP]), "OMI-2", "task/OMI-2")
        text = files.read("OMI-2", "task.md")
        self.assertLess(text.index("## Layout\n"), text.index("## Global Constraints\n"))
        self.assertIn("## Layout\n\n"
                      "- `sandbox/api/services/identity`: laid out by layer; this replaces the feature layout "
                      "there. `cmd/` may import every layer.\n"
                      "  - `internal/domain`: imports no other layer; no I/O packages\n"
                      "  - `internal/app`: may import `internal/domain`\n\n"
                      "## Global Constraints", text)

    def test_layout_section_before_project_constraints(self):
        # Catches: Layout after Project Constraints, where the packet reads Global before Layout.
        files = FakeFiles(workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n",
                                     "docs/constraints.md": "- Every test names the bug it catches.\n"})
        ports = fake_ports(board=self._pc_board(), files=files)
        build_packet.build(ports, self._layout_sq([self._LAYOUT_APP], constraints="docs/constraints.md"),
                           "OMI-2", "task/OMI-2")
        text = files.read("OMI-2", "task.md")
        self.assertLess(text.index("## Layout\n"), text.index("## Project Constraints\n"))
        self.assertLess(text.index("## Project Constraints\n"), text.index("## Global Constraints\n"))

    def test_no_table_no_layout_section(self):
        # Catches: an empty `## Layout` section in every packet without a declared table.
        files = FakeFiles(workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n"})
        ports = fake_ports(board=self._pc_board(), files=files)
        plain = {"path": "sandbox/api/services/identity", "stack": "go"}
        other = {**self._LAYOUT_APP, "path": "sandbox/other"}
        for apps in ([], [plain], [other]):
            with self.subTest(apps=apps):
                build_packet.build(ports, self._layout_sq(apps), "OMI-2", "task/OMI-2")
                self.assertNotIn("## Layout", files.read("OMI-2", "task.md"))

    def test_broken_layers_at_build_raises(self):
        # Catches: a packet built silently without the layout after its table became unusable.
        files = FakeFiles(workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n"})
        ports = fake_ports(board=self._pc_board(), files=files)
        broken = {**self._LAYOUT_APP, "layers": {}}
        with self.assertRaises(SquadError) as ctx:
            build_packet.build(ports, self._layout_sq([broken]), "OMI-2", "task/OMI-2")
        self.assertIn("sandbox/api/services/identity", str(ctx.exception))

    def _fake_findings_packet(self, title, body, keys=("F-1", "F-2")):
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "title": title, "body": body,
                                "parent": None, "effective_level": "medium", "files": [], "links": []},
                          findings=[{"key": k, "status": "planned", "fixed_by": "OMI-2", "file": f"{k.lower()}.go",
                                     "line_start": 3, "line_end": None, "severity": "nit", "text": f"tidy {k}",
                                     "repo": "sandbox/api"} for k in keys])
        files = FakeFiles()
        build_packet.build(fake_ports(board=board, files=files), self._layout_sq([]), "OMI-2", "task/OMI-2")
        return files.read("OMI-2", "task.md")

    def test_finding_named_in_the_body_is_not_listed_again(self):
        # Catches: an engineer asked to fix a finding the task body already names, paid for twice.
        section = self._fake_findings_packet("Orders list", "Tidy F-2 as part of this task.").partition(
            "## Also fix\n")[2].partition("\n## ")[0]
        self.assertIn("F-1 sandbox/api/f-1.go:L3 nit: tidy F-1", section)
        self.assertNotIn("F-2", section)

    def test_finding_named_in_the_title_is_not_listed_again(self):
        # Catches: a finding named in the title still appearing under Also fix.
        section = self._fake_findings_packet("Orders list (F-2)", "build it").partition(
            "## Also fix\n")[2].partition("\n## ")[0]
        self.assertIn("F-1 sandbox/api/f-1.go:L3 nit: tidy F-1", section)
        self.assertNotIn("F-2", section)

    def test_f12_in_the_body_does_not_hide_f1(self):
        # Catches: a finding key matched as a prefix of a longer finding key.
        section = self._fake_findings_packet("Orders list", "Fix F-12.", keys=("F-1", "F-12")).partition(
            "## Also fix\n")[2].partition("\n## ")[0]
        self.assertIn("F-1 sandbox/api/f-1.go:L3 nit: tidy F-1", section)
        self.assertNotIn("F-12 sandbox/api/f-12.go:L3 nit: tidy F-12", section)

    def test_finding_key_must_be_a_whole_word(self):
        # Catches: a key matched inside a longer word in the task's body.
        section = self._fake_findings_packet("Orders list", "Fix AF-1 and F-1x.", keys=("F-1", "F-12")).partition(
            "## Also fix\n")[2].partition("\n## ")[0]
        self.assertIn("F-1 sandbox/api/f-1.go:L3 nit: tidy F-1", section)
        self.assertIn("F-12 sandbox/api/f-12.go:L3 nit: tidy F-12", section)

    def test_no_also_fix_when_every_finding_is_named(self):
        # Catches: an empty Also fix section left once every planned finding is named in the task.
        text = self._fake_findings_packet("Orders list", "Fix F-1 and F-2.")
        self.assertNotIn("## Also fix", text)

    def test_rebuild_never_matches_new_findings(self):
        # Catches: a rebuild (task.md exists) planning an open finding that matches the item's files.
        build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2")
        f1 = self.add_finding("web/orders.go")
        text = build_packet.build(wiring.agents_ports(settings_file.load(self.root), self.board), settings_file.load(self.root), "OMI-2", "task/OMI-2").read_text(encoding="utf-8")
        self.assertNotIn(f1, text)
        self.assertNotIn("## Also fix", text)
        self.assertEqual(self.board.finding("show", f1)["status"], "open")

    def test_a_sub_task_gets_the_text_of_its_group(self):
        # Catches: a sub-task packet missing the group's introduction, or the spec linked only on the feature.
        body = "## What\n\nSplit introduction.\n\n## Done when\n\nAll parts done.\n"
        group = self.board.call("add", "task", "Split group", "--body", body, "--parent", "OMI-1",
                                "--repo", "sandbox/api")["key"]
        sub = self.board.call("add", "task", "First part",
                              "--body", "## What\n\nPart one body.\n\n## Done when\n\nPart one done.\n",
                              "--parent", group, "--repo", "sandbox/api", "--file", "modify:web/a.go")["key"]
        text = self._packet(sub)
        part = (f"## Part of {group}: Split group\n\n{body.strip()}\n\n"
                f"The text above introduces all parts of {group}. Your task is only the part below.")
        self.assertIn(part, text)
        self.assertLess(text.index("Branch:"), text.index(part))
        self.assertLess(text.index(part) + len(part), text.index("## Task\n"))
        self.assertIn(f"/runs/{sub}/context/spec/shop.md", text)
        self.assertTrue((self.runs(sub) / "context" / "spec" / "shop.md").exists())
        self.assertIn("Part one body.", text)

    def test_a_sub_task_of_a_bug_without_a_feature(self):
        # Catches: a sub-task under a feature-less bug failing to build a packet, or copying a missing feature.
        body = ("## Observed\n\nBroken.\n\n## Expected\n\nWhole.\n\n## Repro\n\n1. Run.\n\n"
                "## Where\n\nsandbox/api\n")
        bug = self.board.call("add", "bug", "Broken bug", "--body", body, "--repo", "sandbox/api")["key"]
        sub = self.board.call("add", "task", "Fix part",
                              "--body", "## What\n\nFix one.\n\n## Done when\n\nFixed.\n",
                              "--parent", bug, "--repo", "sandbox/api", "--file", "modify:web/a.go")["key"]
        text = self._packet(sub)
        self.assertIn(f"## Part of {bug}: Broken bug\n\n{body.strip()}\n\n"
                      f"The text above introduces all parts of {bug}. Your task is only the part below.", text)
        self.assertIn("## Context\n\n(none)\n", text)

    def test_a_task_has_no_part_of_section(self):
        # Catches: an ordinary task's packet prefixed with the group's introduction.
        self.assertNotIn("## Part of ", self._packet())


class CopyContextSelection(unittest.TestCase):
    """Packet selection with in-memory files: spec/plan links, design folders, design-system file."""

    def setUp(self):
        self.sq = Squad(root=PurePosixPath("ws"), base_branch="develop", max_parallel=1, max_attempts=3,
                        gate_slots=1, profiles={}, apps=[], label="x")

    def test_copy_context_selects_linked_files_and_design(self):

        files = FakeFiles({
            "ws/docs/specs/shop.md",
            "ws/docs/plans/shop.md",
            "ws/docs/design/orders/list.html",
            "ws/docs/design/orders/approved",
            "ws/docs/design/design-system.md",
        })
        ports = fake_ports(files=files)
        item = {"key": "OMI-2", "links": [
            {"kind": "spec", "target": "docs/specs/shop.md"},
            {"kind": "plan", "target": "docs/plans/shop.md"},
            {"kind": "design", "target": "docs/design/orders/list.html"},
        ]}
        copied = _copy_context(ports, self.sq, [item], "OMI-2")
        dests = [str(p) for p in copied]
        self.assertIn("ws/.omi/squad/runs/OMI-2/context/spec/shop.md", dests)
        self.assertIn("ws/.omi/squad/runs/OMI-2/context/plan/shop.md", dests)
        self.assertIn("ws/.omi/squad/runs/OMI-2/context/design/orders/list.html", dests)
        self.assertNotIn("ws/.omi/squad/runs/OMI-2/context/design/orders/approved", dests)
        self.assertIn("ws/.omi/squad/runs/OMI-2/context/design/design-system.md", dests)
        self.assertEqual(files.trees, [("ws/docs/design/orders", "ws/.omi/squad/runs/OMI-2/context/design/orders")])
        self.assertEqual(files.removed, [])

    def test_copy_context_clears_an_earlier_context(self):
        # Catches: a rebuilt packet keeping files of a link the item no longer has.
        files = FakeFiles({"ws/.omi/squad/runs/OMI-2/context/spec/old.md"})
        _copy_context(fake_ports(files=files), self.sq, [{"key": "OMI-2", "links": []}], "OMI-2")
        self.assertEqual(files.removed, ["ws/.omi/squad/runs/OMI-2/context"])

    def test_build_writes_the_packet_through_the_ports(self):
        # Catches: the plan's constraints or the report template read past the ports, or task.md not written.
        board = FakeBoard(item={"key": "OMI-2", "repo": "sandbox/api", "title": "Orders list", "body": "build it",
                                "parent": None, "effective_level": "medium", "files": [],
                                "links": [{"kind": "plan", "target": "docs/plans/shop.md"}]})
        files = FakeFiles({"ws/docs/plans/shop.md"},
                          workspace={"docs/plans/shop.md": "# Shop\n\n## Global Constraints\n\n- Go 1.25\n"})
        ports = fake_ports(board=board, files=files, templates=FakeTemplates({("", "report.md"): "Write `{report}`."}))
        path = build_packet.build(ports, self.sq, "OMI-2", "task/OMI-2")
        self.assertEqual(path, PurePosixPath("ws/.omi/squad/runs/OMI-2/task.md"))
        self.assertEqual(files.read("OMI-2", "task.md"), "\n".join([
            "# OMI-2: Orders list", "", "Branch: task/OMI-2 (already checked out in /ws/sandbox/api)", "",
            "## Task", "", "build it", "", "## Global Constraints", "", "- Go 1.25", "",
            "## Context", "", "- /runs/OMI-2/context/plan/shop.md", "",
            "## Report", "", "Write `/runs/OMI-2/report.md`.", ""]))

    def test_build_writes_the_lint_task_with_the_findings_it_planned(self):
        # Catches: lint.json missing from the packet, or written before the findings are planned.
        class Board(FakeBoard):
            def finding(self, action, *args):
                if action == "plan":
                    self.findings = [{**f, "status": "planned", "fixed_by": "OMI-2"} for f in self.findings]
                if action == "list":
                    return [f for f in self.findings if f["status"] == "planned"]
                return super().finding(action, *args)

        files = FakeFiles()
        board = Board(findings=[{"key": "F-1", "status": "open", "file": "a.go", "line_start": 3, "line_end": None, "severity": "nit",
                                 "text": "tidy", "repo": "sandbox/api"}])
        build_packet.build(fake_ports(board=board, files=files), self.sq, "OMI-2", "task/OMI-2")
        self.assertEqual(json.loads(files.read("OMI-2", "lint.json"))["excused"], ["a.go"])


if __name__ == "__main__":
    unittest.main()
