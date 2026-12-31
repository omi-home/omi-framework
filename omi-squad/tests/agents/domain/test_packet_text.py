"""Packet text rules (agents/domain/packet_text): plan sections, design features, finding lines."""
import helpers  # noqa: F401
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
        with self.assertRaises(SquadError):
            packet_text.design_feature("docs/design")

    def test_project_constraints_headings_go_below_level_2(self):
        # Catches: a `#`/`##` heading in the file ending the packet's `## Project Constraints` section.
        self.assertEqual(packet_text.project_constraints("# A\n\n## B\n"), "### A\n\n#### B\n")
        self.assertEqual(packet_text.project_constraints("### A\n"), "### A\n")
        self.assertEqual(packet_text.project_constraints("# A\n###### B\n"), "### A\n###### B\n")
        self.assertEqual(packet_text.project_constraints("- no headings\n"), "- no headings\n")

    def test_project_constraints_fenced_lines_unchanged(self):
        # Catches: a `# comment` in a code block rewritten as a heading, or a fence-like line closing early.
        text = "# A\n\n```md\n```bash\n## B\n```\n\n~~~\n## y\n~~~\n\n## C\n"
        self.assertEqual(packet_text.project_constraints(text), "### A\n\n```md\n```bash\n## B\n```\n\n~~~\n## y\n~~~\n\n#### C\n")

    def test_project_constraints_inline_backticks_do_not_open_fence(self):
        # Catches: inline backticks swallowing a following heading as fenced content.
        text = "# A\n```x``` is inline\n## B\n"
        self.assertEqual(packet_text.project_constraints(text), "### A\n```x``` is inline\n#### B\n")

    def test_project_constraints_bom_and_crlf_gone(self):
        # Catches: a BOM or CRLF from a Windows editor reaching the packet.
        self.assertEqual(packet_text.project_constraints("﻿# A\r\n\r\ntext\r\n"), "### A\n\ntext\n")

    def test_project_constraints_underlined_headings_are_shifted(self):
        # Catches: a setext heading in the file staying at level 1 or 2 and ending the packet's section.
        self.assertEqual(packet_text.project_constraints("Rules\n=====\n\nPart\n---\n"),
                         "### Rules\n\n#### Part\n")

    def test_project_constraints_thematic_breaks_stay(self):
        # Catches: a `---` after a blank line or a list item read as an underlined heading and eaten.
        self.assertEqual(packet_text.project_constraints("Intro\n\n---\n"), "Intro\n\n---\n")
        self.assertEqual(packet_text.project_constraints("- an item\n---\n"), "- an item\n---\n")

    def test_project_constraints_underlined_heading_in_fence_stays(self):
        # Catches: a setext heading inside a code block rewritten.
        text = "```\nRules\n=====\n```\n"
        self.assertEqual(packet_text.project_constraints(text), text)

    def test_project_constraints_quote_and_table_row_are_not_headings(self):
        # Catches: a `---` after a quote or table row eating that line as a heading.
        self.assertEqual(packet_text.project_constraints("> quoted\n---\n"), "> quoted\n---\n")
        self.assertEqual(packet_text.project_constraints("| a | b |\n---\n"), "| a | b |\n---\n")

    def test_project_constraints_heading_line_is_not_a_setext_heading(self):
        # Catches: an ATX heading or an underline line eaten as the text of a following underline.
        self.assertEqual(packet_text.project_constraints("# H\n===\n"), "### H\n===\n")
        # The consumed underline line still in the output must not be re-read as a heading by the next line.
        self.assertEqual(packet_text.project_constraints("Rules\n=====\n---\n"), "### Rules\n---\n")

    def test_project_constraints_indented_line_is_not_a_setext_heading(self):
        # Catches: an indented code line rewritten as a heading, losing its indent.
        self.assertEqual(packet_text.project_constraints("    code\n---\n"), "    code\n---\n")
        self.assertEqual(packet_text.project_constraints("text\n\t---\n"), "text\n\t---\n")

    def test_project_constraints_wrapped_list_or_quote_underline_stays(self):
        # Catches: a wrapped list item or quote paragraph read as heading text from its last line.
        self.assertEqual(packet_text.project_constraints("- a long rule that\n  wraps here\n---\n"),
                         "- a long rule that\n  wraps here\n---\n")
        self.assertEqual(packet_text.project_constraints("1. rule\n   wraps\n---\n"), "1. rule\n   wraps\n---\n")
        self.assertEqual(packet_text.project_constraints("> q\nlazy\n---\n"), "> q\nlazy\n---\n")
        self.assertEqual(packet_text.project_constraints("Part\n---\n"), "### Part\n")

    def test_project_constraints_list_after_plain_lines_underline_stays(self):
        # Catches: a list item after plain paragraph lines stopping the check at the paragraph start.
        text = "Rules:\n- a long rule that\n  wraps here\n---\n"
        self.assertEqual(packet_text.project_constraints(text), text)

    def test_project_constraints_nested_or_deep_list_underline_stays(self):
        # Catches: the walk-back stopping at an indented or table line before reaching the list item.
        for text in ("- a rule\n    - nested\n  goes on\n---\n",
                     "- a rule\n    wraps deep\n  wraps here\n---\n",
                     "- a rule\n  | x\n  goes on\n---\n"):
            with self.subTest(text=text):
                self.assertEqual(packet_text.project_constraints(text), text)

    def test_project_constraints_spaced_break_is_not_a_list_item(self):
        # Catches (F-236): `* * *`/`- - -` read as a list item, so `Part` stays an underlined heading.
        self.assertEqual(packet_text.project_constraints("* * *\nPart\n---\n"), "* * *\n### Part\n")
        self.assertEqual(packet_text.project_constraints("- - -\nPart\n---\n"), "- - -\n### Part\n")
        self.assertEqual(packet_text.project_constraints("_ _ _\nPart\n---\n"), "_ _ _\n### Part\n")

    def test_project_constraints_heading_after_list_break_stays_heading(self):
        # Catches: the walk-back carrying a list item past the `---` that follows it into the next paragraph.
        self.assertEqual(packet_text.project_constraints("- a\n---\nPart\n---\n"), "- a\n---\n### Part\n")
        self.assertEqual(packet_text.project_constraints("- a\n***\nPart\n---\n"), "- a\n***\n### Part\n")
        self.assertEqual(packet_text.project_constraints("- a\n\nPart\n---\n"), "- a\n\n### Part\n")

    def test_project_constraints_underline_after_fence_close_stays(self):
        # Catches: a `---` after a fence close eating the fence's closing line as heading text.
        text = "```\ncode\n```\n---\n"
        self.assertEqual(packet_text.project_constraints(text), text)

    def test_project_constraints_spaced_underscore_break_is_not_setext_text(self):
        # Catches: `_ _ _` read as paragraph text, so the `---` after it eats it as a heading.
        self.assertEqual(packet_text.project_constraints("_ _ _\n---\n"), "_ _ _\n---\n")

    def test_project_constraints_dash_text_is_a_setext_heading(self):
        # Catches: a paragraph starting with dashes read as an underline-only line blocking the heading.
        self.assertEqual(packet_text.project_constraints("--flag rules\n===\n"), "### --flag rules\n")

    def test_finding_line(self):
        f = {"key": "F-1", "repo": "sandbox/api", "file": "a.go", "line_start": 3, "line_end": 5,
             "severity": "nit", "text": "tidy"}
        self.assertEqual(packet_text._finding_line(f), "- F-1 sandbox/api/a.go:L3-5 nit: tidy")
        f["line_end"] = None
        self.assertEqual(packet_text._finding_line(f), "- F-1 sandbox/api/a.go:L3 nit: tidy")

    SPEC_APP = {
        "path": "minibox/src/backend/services/identity",
        "stack": "go",
        "layers": {
            "internal/domain": [],
            "internal/app": ["internal/domain"],
            "internal/store": ["internal/app", "internal/domain"],
            "internal/api": ["internal/app", "internal/domain"],
        },
        "pure_layers": ["internal/domain", "internal/app"],
    }
    SPEC_TEXT = (
        "- `minibox/src/backend/services/identity`: laid out by layer; this replaces the feature layout "
        "there. `cmd/` may import every layer.\n"
        "  - `internal/domain`: imports no other layer; no I/O packages\n"
        "  - `internal/app`: may import `internal/domain`; no I/O packages\n"
        "  - `internal/store`: may import `internal/app`, `internal/domain`\n"
        "  - `internal/api`: may import `internal/app`, `internal/domain`"
    )

    def test_layout_exact_text_for_the_spec_example(self):
        # Catches: the packet's Layout naming the app's layers differently from the session start text.
        self.assertEqual(packet_text.layout([self.SPEC_APP], "minibox"), self.SPEC_TEXT)
        self.assertEqual(packet_text.layout([self.SPEC_APP], None), self.SPEC_TEXT)
        self.assertEqual(packet_text.layout([self.SPEC_APP], ""), self.SPEC_TEXT)

    def test_layout_leaves_out_another_repos_app(self):
        # Catches: `minibox` matching `minibox-web` by string prefix, or a repo-root app left out.
        other = {**self.SPEC_APP, "path": "minibox-web/src/api"}
        root = {**self.SPEC_APP, "path": "minibox"}
        inside = {**self.SPEC_APP, "path": "minibox/src/backend/services/bff/admin"}
        text = packet_text.layout([other, root, inside], "minibox")
        self.assertNotIn("minibox-web", text)
        self.assertIn("`minibox`: laid out by layer", text)
        self.assertIn("`minibox/src/backend/services/bff/admin`: laid out by layer", text)
        self.assertEqual(packet_text.layout([other, root, inside], "minibox-web").count("laid out by layer"), 1)

    def test_layout_no_table_gives_empty_text(self):
        # Catches: an empty `## Layout` section, or a table-less app named as laid out by layer.
        self.assertEqual(packet_text.layout([], "minibox"), "")
        self.assertEqual(packet_text.layout([{"path": "minibox/api", "stack": "go"}], "minibox"), "")
        self.assertEqual(packet_text.layout([self.SPEC_APP], "elsewhere"), "")

    def test_layout_normalises_folders_and_drops_self_imports(self):
        # Catches: `./internal/domain/` printed as its own folder, or a layer described as importing itself.
        app = {"path": "api", "stack": "go",
               "layers": {"./internal/domain/": ["internal/domain"], "internal/store": []}}
        self.assertEqual(packet_text.layout([app], None),
                         "- `api`: laid out by layer; this replaces the feature layout there. "
                         "`cmd/` may import every layer.\n"
                         "  - `internal/domain`: imports no other layer\n"
                         "  - `internal/store`: imports no other layer")

    def test_layout_app_path_is_normalised_before_matching_and_printing(self):
        # Catches: `./minibox/a`, `minibox\a` or `minibox/a/` failing the repo match or printed unnormalised,
        # and a root app (`.`) printed as an empty back-quoted name.
        table = {"internal/domain": [], "internal/app": ["internal/domain"]}
        tail = ("  - `internal/domain`: imports no other layer\n"
                "  - `internal/app`: may import `internal/domain`")
        for raw in ("./minibox/a", "minibox\\a", "minibox/a/"):
            with self.subTest(raw=raw):
                app = {"path": raw, "stack": "go", "layers": table}
                self.assertEqual(packet_text.layout([app], "minibox"),
                                 "- `minibox/a`: laid out by layer; this replaces the feature layout there. "
                                 "`cmd/` may import every layer.\n" + tail)
        root = {"path": ".", "stack": "go", "layers": table}
        self.assertEqual(packet_text.layout([root], None),
                         "- `.`: laid out by layer; this replaces the feature layout there. "
                         "`cmd/` may import every layer.\n" + tail)
        self.assertEqual(packet_text.layout([root], ""), packet_text.layout([root], None))

    def test_layout_duplicate_layer_folder_raises_naming_the_app(self):
        # Catches: `./internal/domain` and `internal/domain` collapsing into one printed layer.
        app = {"path": "minibox/api", "stack": "go",
               "layers": {"./internal/domain": [], "internal/domain": ["internal/domain"]}}
        with self.assertRaises(SquadError) as ctx:
            packet_text.layout([app], "minibox")
        self.assertIn("minibox/api", str(ctx.exception))

    def test_layout_unknown_import_raises_naming_the_app(self):
        # Catches: a layer described as importing a folder that is no key of the table (order must not matter).
        for layers in ({"internal/domain": [], "internal/app": ["internal/store"]},
                       {"internal/app": ["internal/store"], "internal/domain": []}):
            with self.subTest(layers=layers):
                app = {"path": "minibox/api", "stack": "go", "layers": layers}
                with self.assertRaises(SquadError) as ctx:
                    packet_text.layout([app], "minibox")
                self.assertIn("minibox/api", str(ctx.exception))
                self.assertIn("internal/store", str(ctx.exception))

    def test_layout_unknown_pure_layer_raises_naming_the_app(self):
        # Catches: a pure layer named outside the table silently ignored in the printed text.
        app = {"path": "minibox/api", "stack": "go", "layers": {"internal/domain": []},
               "pure_layers": ["internal/store"]}
        with self.assertRaises(SquadError) as ctx:
            packet_text.layout([app], "minibox")
        self.assertIn("minibox/api", str(ctx.exception))
        self.assertIn("internal/store", str(ctx.exception))

    def test_layout_non_go_stack_with_layers_raises_naming_the_app(self):
        # Catches: a react app's "layers" printed as a declared table instead of refused like parse refuses it.
        app = {"path": "minibox/api", "stack": "react", "layers": {"internal/domain": []}}
        with self.assertRaises(SquadError) as ctx:
            packet_text.layout([app], "minibox")
        self.assertIn("minibox/api", str(ctx.exception))
        self.assertIn("'layers' needs stack 'go'", str(ctx.exception))

    def test_layout_accepts_folders_below_the_app_but_cmd(self):
        # Catches: a layer beside internal/ (contracts/, domain/) refused like cmd/.
        for key in ("contracts", "database", "internal/domain", "domain"):
            with self.subTest(key=key):
                app = {"path": "minibox/api", "stack": "go", "layers": {key: []}}
                self.assertEqual(packet_text.layout([app], "minibox"),
                                 "- `minibox/api`: laid out by layer; this replaces the feature layout there. "
                                 f"`cmd/` may import every layer.\n  - `{key}`: imports no other layer")

    def test_layout_refuses_cmd_layers(self):
        # Catches: cmd/ described as a layer instead of refused.
        for key in ("cmd", "cmd/api"):
            with self.subTest(key=key):
                app = {"path": "minibox/api", "stack": "go", "layers": {key: []}}
                with self.assertRaises(SquadError) as ctx:
                    packet_text.layout([app], "minibox")
                self.assertEqual(str(ctx.exception),
                                 f"minibox/api: layer '{key}' is the entry, not a layer")

    def test_layout_refuses_folders_not_below_the_app_and_dotdot(self):
        # Catches: an absolute key, '.' or '' or a '..' part accepted as a layer.
        samples = {
            "/internal/domain": "minibox/api: layer '/internal/domain' must be a folder below the app",
            ".": "minibox/api: layer '.' must be a folder below the app",
            "": "minibox/api: layer '' must be a folder below the app",
            "internal/../domain": "minibox/api: layer 'internal/../domain' must not contain '..'",
            "contracts/../x": "minibox/api: layer 'contracts/../x' must not contain '..'",
        }
        for key, expected in samples.items():
            with self.subTest(key=key):
                app = {"path": "minibox/api", "stack": "go", "layers": {key: []}}
                with self.assertRaises(SquadError) as ctx:
                    packet_text.layout([app], "minibox")
                self.assertEqual(str(ctx.exception), expected)

    def test_layout_pure_layers_without_layers_raises_naming_the_app(self):
        # Catches: pure_layers alone silently dropped, leaving the packet without the layout it was promised.
        app = {"path": "minibox/api", "stack": "go", "pure_layers": ["internal/domain"]}
        with self.assertRaises(SquadError) as ctx:
            packet_text.layout([app], "minibox")
        self.assertIn("minibox/api", str(ctx.exception))
        # Matches parse: pure_layers without layers is refused here but not in another repo.
        elsewhere = {"path": "elsewhere/api", "stack": "go", "pure_layers": ["internal/domain"]}
        self.assertEqual(packet_text.layout([elsewhere], "minibox"), "")

    def test_layout_broken_layers_raises_naming_the_app(self):
        # Catches: a table that cannot be used silently skipped, leaving the packet without the layout.
        for layers in (None, {}, [], "internal/domain", {"internal/domain": "internal/app"},
                       {"internal/domain": [1]}):
            with self.subTest(layers=layers):
                app = {"path": "minibox/api", "stack": "go", "layers": layers}
                with self.assertRaises(SquadError) as ctx:
                    packet_text.layout([app], "minibox")
                self.assertIn("minibox/api", str(ctx.exception))
        # `pure_layers` must be a list of strings; a string or a non-string entry is a broken table, not a set
        # of one-letter pure layers (the unknown-pure-layer check must not mask this one's refusal).
        for pure in ("internal/domain", [1], None):
            with self.subTest(pure_layers=pure):
                app = {"path": "minibox/api", "stack": "go",
                       "layers": {"internal/domain": []}, "pure_layers": pure}
                with self.assertRaises(SquadError) as ctx:
                    packet_text.layout([app], "minibox")
                self.assertIn("minibox/api", str(ctx.exception))
                self.assertIn("'pure_layers' must be a list of strings", str(ctx.exception))
        # A broken table outside this repo is not this packet's business.
        app = {"path": "elsewhere/api", "stack": "go", "layers": {}}
        self.assertEqual(packet_text.layout([app], "minibox"), "")


if __name__ == "__main__":
    unittest.main()
