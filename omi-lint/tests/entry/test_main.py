"""omi-lint.py: each subcommand behind the old scripts returns the same exit code and output."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from helpers import make_project, run_main as _old_check_run
from omi_lint.entry import main as lint_main
from omi_lint.entry.db_docs_cli import main as db_docs_main
from omi_lint.entry.db_entry_cli import main as db_entry_main
from omi_lint.entry.db_plan_check_cli import main as db_plan_check_main


def old_check_main(argv):
    """helpers.run_main returns (code, out) and captures itself; adapt to a plain main."""
    code, out = _old_check_run(argv)
    print(out, end="")
    return code


def call(fn, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = fn(argv)
    return code, out.getvalue() + err.getvalue()


CFG = {"apps": [{"path": "api", "stack": "go"}]}
PG_CFG = {"apps": [{"path": "database/shop_db", "stack": "database", "database": "postgres"}]}
PG_CUSTOMERS = "CREATE TABLE customers (id bigserial PRIMARY KEY, full_name varchar(200) NOT NULL);"
PG_ORDERS = ("CREATE TABLE orders (id bigserial PRIMARY KEY,\n"
             "  customer_id bigint NOT NULL REFERENCES customers(id), total numeric(12,2));")


class Main(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_check_matches_old_check(self):
        # Catches: `omi-lint.py check` drifting from omi-check.py's output and exit code.
        # With the architecture group on the outputs are identical; with it off the only
        # difference is the off line (text/summary) or the "off" key (JSON) — the old
        # script prints neither, so its output stays as it was.
        on_root = make_project(self.tmp, {"apps": CFG["apps"], "architecture": True},
                               {"api/a.go": "", "api/b.go": ""})
        for extra in ([], ["--json"], ["--summary"]):
            code, out = call(lint_main.main, ["check", "--root", str(on_root)] + extra)
            old_code, old_out = call(old_check_main, ["--root", str(on_root)] + extra)
            self.assertEqual((code, out), (old_code, old_out), extra)
        root = make_project(Path(self.tmp) / "off", {"apps": CFG["apps"], "architecture": False},
                            {"api/a.go": "", "api/b.go": ""})
        code, out = call(lint_main.main, ["check", "--root", str(root)])
        old_code, old_out = call(old_check_main, ["--root", str(root)])
        self.assertEqual(code, old_code)
        self.assertEqual(out, old_out + "architecture: off (skills.architecture)\n")
        code, out = call(lint_main.main, ["check", "--root", str(root), "--json"])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--json"])
        self.assertEqual(code, old_code)
        new_payload, old_payload = json.loads(out), json.loads(old_out)
        self.assertEqual(new_payload["off"], ["architecture"])
        del new_payload["off"]
        self.assertEqual(new_payload, old_payload)
        code, out = call(lint_main.main, ["check", "--root", str(root), "--summary"])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--summary"])
        self.assertEqual(code, old_code)
        self.assertEqual(out, old_out + "architecture: off (skills.architecture)\n")

    def test_check_declared_layers_still_matches_old(self):
        # Catches: the declared-layer check being dropped or widened from the old behaviour.
        apps = [
            {"path": "declared", "stack": "go",
             "layers": {"internal/domain": [], "internal/store": ["internal/domain"]},
             "pure_layers": ["internal/domain"]},
            {"path": "plain", "stack": "go"},
            {"path": "web", "stack": "react"},
        ]
        root = make_project(self.tmp, {"apps": apps, "architecture": False}, {
            "declared/go.mod": "module example.com/shop\n",
            "declared/internal/store/repo.go": 'package store\nimport "example.com/shop/internal/domain"\n',
            "declared/internal/domain/order.go": 'package domain\nimport "net/http"\n',
            "plain/go.mod": "module example.com/shop\n",
            "plain/internal/orders/domain/order.go": 'package domain\nimport "net/http"\n',
            "web/src/features/orders/OrderList.tsx": "export const x = 1\n",
        })
        code, out = call(lint_main.main, ["check", "--root", str(root)])
        old_code, old_out = call(old_check_main, ["--root", str(root)])
        self.assertEqual(code, old_code)
        # The architecture group is off (the declared app alone is checked); the only
        # addition over the old script is the off line.
        self.assertEqual(out, old_out + "architecture: off (skills.architecture)\n")

    def test_check_warn_and_summary(self):
        # Catches: --warn being ignored (a warning run returning 1) or --summary garbled.
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": ""})
        code, out = call(lint_main.main, ["check", "--root", str(root), "--warn"])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--warn"])
        self.assertEqual(code, 0)
        self.assertEqual(code, old_code)
        self.assertEqual(out, old_out + "architecture: off (skills.architecture)\n")
        code, out = call(lint_main.main, ["check", "--root", str(root), "--summary", "--warn"])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--summary", "--warn"])
        self.assertEqual(code, old_code)
        self.assertEqual(out, old_out + "architecture: off (skills.architecture)\n")

    def test_baseline_matches_old_write_baseline(self):
        # Catches: `baseline` not writing the same keys as --write-baseline.
        root = make_project(self.tmp, CFG, {"api/a.go": "", "api/b.go": ""})
        code, out = call(lint_main.main, ["baseline", "--root", str(root)])
        keys = json.loads((root / ".omi/state/baseline.json").read_text(encoding="utf-8"))["violations"]
        self.assertEqual(code, 0)
        self.assertIn("baseline written (2)", out)
        self.assertEqual(len(keys), 2)
        other = make_project(Path(self.tmp) / "other", CFG, {"api/a.go": "", "api/b.go": ""})
        code2, out2 = call(old_check_main, ["--root", str(other), "--write-baseline"])
        keys2 = json.loads((other / ".omi/state/baseline.json").read_text(encoding="utf-8"))["violations"]
        self.assertEqual((code, out), (code2, out2))
        self.assertEqual(keys, keys2)

    def test_plan_matches_old_plan(self):
        # Catches: `plan PATH` skipping a finding or a file the old --plan caught.
        root = make_project(self.tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": True},
                            {"api/go.mod": "module example.com/shop\n",
                             "api/internal/orders/domain/order.go": "package domain\n"})
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                             "- Create: `api/internal/helpers/x.go`\n"
                             "- Create: `api/internal/orders/service.go`\n"
                             "- Create: `api/a.go`\n", encoding="utf-8")
        code, out = call(lint_main.main, ["plan", str(plan_file), "--root", str(root)])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--plan", str(plan_file)])
        self.assertEqual(code, 1)
        self.assertEqual((code, out), (old_code, old_out))

    def test_plan_tasks_and_repo_match_old(self):
        # Catches: --tasks or --repo being dropped when the plan moves to a subcommand.
        root = make_project(self.tmp, {"apps": [{"path": "app", "stack": "go"}], "architecture": True},
                            {"app/go.mod": "module example.com/shop\n",
                             "app/internal/orders/domain/order.go": "package domain\n"})
        plan_file = Path(self.tmp) / "plan.md"
        plan_file.write_text("# Plan\n\n### Task 1: Alpha\n\n**Files:**\n"
                             "- Create: `app/internal/helpers/x.go`\n\n"
                             "### Task 2: Beta\n\n**Files:**\n"
                             "- Create: `app/internal/other/y.go`\n", encoding="utf-8")
        code, out = call(lint_main.main, ["plan", str(plan_file), "--root", str(root), "--tasks", "1"])
        old_code, old_out = call(old_check_main, ["--root", str(root), "--plan", str(plan_file), "--tasks", "1"])
        self.assertEqual((code, out), (old_code, old_out))
        self.assertIn("Task 1:", out)
        self.assertNotIn("Task 2:", out)
        code2, out2 = call(lint_main.main, ["plan", str(plan_file), "--root", str(root),
                                            "--repo", "app", "--tasks", "2"])
        old_code2, old_out2 = call(old_check_main, ["--root", str(root), "--plan", str(plan_file),
                                                   "--repo", "app", "--tasks", "2"])
        self.assertEqual((code2, out2), (old_code2, old_out2))

    def test_bare_command_prints_help_and_returns_2(self):
        # Catches: a bare `omi-lint.py` (or a lost subcommand) reading as a clean check,
        # or printing only argparse's one-line usage instead of the full help.
        code, out = call(lint_main.main, [])
        self.assertEqual(code, 2)
        self.assertIn("accept all current violations", out)
        code, out = call(lint_main.main, ["db"])
        self.assertEqual(code, 2)
        self.assertIn("print the erDiagram", out)

    def test_build_parser_uses_no_private_argparse_fields(self):
        # Catches: build_parser/main reading parser._subparsers._group_actions, which a
        # Python release may rename; the bare help then breaks instead of printing.
        text = Path(lint_main.__file__).read_text(encoding="utf-8")
        self.assertNotIn("._subparsers", text)
        self.assertNotIn("._group_actions", text)
        self.assertNotIn(".choices[", text)

    def test_unknown_command_returns_2(self):
        # Catches: an unknown command being ignored or treated as a clean result.
        code, out = call(lint_main.main, ["nonsense"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", out)

    def test_bad_arguments_return_2(self):
        # Catches: bad arguments being ignored, or a rule verdict replacing the usage error.
        root = make_project(self.tmp, CFG, {"api/a.go": ""})
        code, out = call(lint_main.main, ["check", "--root", str(root), "--bogus"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", out)
        code, out = call(lint_main.main, ["baseline", "--root", str(root), "--bogus"])
        self.assertEqual(code, 2)
        self.assertIn("usage:", out)

    def test_valid_commands_do_their_job(self):
        # Catches: a valid command printing the help instead of doing its job.
        root = make_project(self.tmp, CFG, {"api/a.go": ""})
        pg_root = make_project(Path(self.tmp) / "pg", PG_CFG, {
            "database/shop_db/public/tables/customers.sql": PG_CUSTOMERS,
            "database/shop_db/public/tables/orders.sql": PG_ORDERS,
            "database/shop_db/docs/shared.md": "x"})
        cases = (
            ["check", "--root", str(root)],
            ["baseline", "--root", str(root)],
            ["db", "docs", "--root", str(pg_root), "--list"],
        )
        for argv in cases:
            with self.subTest(argv=argv[0]):
                code, out = call(lint_main.main, argv)
                self.assertNotEqual(code, 2, out)
                self.assertNotIn("usage:", out)

    def test_db_docs_matches_old(self):
        # Catches: `db docs` drifting from omi_db_docs.py's diagram or exit code.
        root = make_project(self.tmp, PG_CFG, {
            "database/shop_db/public/tables/customers.sql": PG_CUSTOMERS,
            "database/shop_db/public/tables/orders.sql": PG_ORDERS})
        for extra in ([], ["--list"], ["--tables", "orders"]):
            argv = ["--root", str(root)] + extra
            code, out = call(lint_main.main, ["db", "docs"] + argv)
            old_code, old_out = call(db_docs_main, argv)
            self.assertEqual((code, out), (old_code, old_out), argv)

    def test_db_entry_matches_old(self):
        # Catches: `db entry` writing a different schema.sql or exiting differently.
        # Each side gets its own copy: the write changes the file it then reports.
        files = {
            "database/shop_db/public/tables/customers.sql": PG_CUSTOMERS,
            "database/shop_db/public/tables/orders.sql": PG_ORDERS,
            "database/shop_db/docs/shared.md": "x"}
        root = make_project(self.tmp, PG_CFG, files)
        other = make_project(Path(self.tmp) / "other", PG_CFG, files)
        code, out = call(lint_main.main, ["db", "entry", "--root", str(root)])
        old_code, old_out = call(db_entry_main, ["--root", str(other)])
        self.assertEqual(code, 0)
        self.assertEqual((code, out), (old_code, old_out))
        self.assertEqual((root / "database/shop_db/schema.sql").read_text(encoding="utf-8"),
                         (other / "database/shop_db/schema.sql").read_text(encoding="utf-8"))
        third = make_project(Path(self.tmp) / "third", PG_CFG, files)
        fourth = make_project(Path(self.tmp) / "fourth", PG_CFG, files)
        code, out = call(lint_main.main, ["db", "entry", "--root", str(third), "--check"])
        old_code, old_out = call(db_entry_main, ["--root", str(fourth), "--check"])
        self.assertEqual((code, out), (old_code, old_out))
        self.assertEqual(code, 1)

    def test_db_plan_check_matches_old(self):
        # Catches: `db plan-check` missing a risky statement or exiting differently.
        plan = Path(self.tmp) / "plan.sql"
        plan.write_text("ALTER TABLE orders ADD COLUMN note text;\n", encoding="utf-8")
        code, out = call(lint_main.main, ["db", "plan-check", str(plan)])
        old_code, old_out = call(db_plan_check_main, [str(plan)])
        self.assertEqual((code, out), (old_code, old_out))
        self.assertEqual(code, 0)
        plan.write_text("ALTER TABLE orders DROP COLUMN note;\n", encoding="utf-8")
        code, out = call(lint_main.main, ["db", "plan-check", str(plan)])
        old_code, old_out = call(db_plan_check_main, [str(plan)])
        self.assertEqual((code, out), (old_code, old_out))
        self.assertEqual(code, 1)

    def test_help_is_not_a_failure(self):
        # Catches: `--help` being treated as a failure, or `check --help` losing its options
        # (the forwarded argv must reach the old script's own parser).
        code, out = call(lint_main.main, ["--help"])
        self.assertEqual(code, 0)
        self.assertIn("usage:", out)
        code, out = call(lint_main.main, ["check", "--help"])
        self.assertEqual(code, 0)
        self.assertIn("--summary", out)

    def test_untested_is_a_listed_command(self):
        # Catches: `untested` missing from the help, or its arguments not reaching its own parser.
        code, out = call(lint_main.main, ["--help"])
        self.assertIn("added lines no test runs", out)
        code, out = call(lint_main.main, ["untested", "--help"])
        self.assertEqual(code, 0)
        self.assertIn("--coverage", out)
        code, out = call(lint_main.main, ["untested"])
        self.assertEqual(code, 2)
        self.assertIn("required: --task, --app, --coverage", out)


if __name__ == "__main__":
    unittest.main()
