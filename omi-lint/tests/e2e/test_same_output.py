"""The moved omi-check gives byte-for-byte the output omi-check 0.18.1 gave on the same sample.

The sample holds a violation of every rule (layout, naming, layers, flat, mirror, sections,
ports, db-name, db-fk, db-table, db-docs, db-entry). The recorded 0.18.1 answer lives next to
this test in ../fixtures/omi-check-0.18.1.json with paths relative to the sample, so a rule
that moved must produce the same keys, messages and exit code; a baseline holding those keys
must leave nothing new.
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPT = PLUGIN / "scripts" / "omi-check.py"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "omi-check-0.18.1.json"
MOD = "example.com/shop"
DB = "database/shop_db/"
LAYERS = {"internal/domain": [], "internal/app": ["internal/domain"],
          "internal/store": ["internal/app", "internal/domain"],
          "internal/api": ["internal/app", "internal/domain"]}


def build_sample(root: Path) -> Path:
    def w(rel, text=""):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    # api: a Go feature app with Postgres migrations.
    w("api/go.mod", f"module {MOD}\n")
    w("api/cmd/api/main.go", f'package main\nimport "{MOD}/internal/orders/adapter/httpapi"\n')
    w("api/internal/orders/domain/order.go", 'package domain\nimport "net/http"\n// ------ part two\n')
    w("api/internal/orders/domain/orphan_test.go", "package domain\n")
    w("api/internal/orders/usecase/create_order.go",
      f'package usecase\nimport "{MOD}/internal/orders/adapter/postgres"\nimport "{MOD}/internal/orders/domain"\n')
    w("api/internal/orders/adapter/httpapi/handler.go", f'package httpapi\nimport "{MOD}/internal/orders/usecase"\n')
    w("api/internal/orders/adapter/postgres/repository.go", f'package postgres\nimport "{MOD}/internal/orders/usecase"\n')
    w("api/internal/orders/service.go", "package orders\n")
    w("api/handlers.go", "package main\n")
    w("api/BadName.go", "package main\n")
    w("api/migrations/0001_init.sql",
      "CREATE TABLE OrderItems (\n  Id serial,\n  ord_amt int,\n"
      "  customer_id bigint NOT NULL,\n  created_at timestamptz\n);\n")
    w("api/docs/database/orders.md", "# orders\n")
    # svc: a Go app with declared layers.
    w("svc/go.mod", "module example.com/svc\n")
    w("svc/cmd/api/main.go", 'package main\nimport "example.com/svc/internal/store"\n')
    w("svc/internal/domain/order.go", 'package domain\nimport (\n\t"net/mail"\n\t"time"\n)\n')
    w("svc/internal/app/create.go", 'package app\nimport "example.com/svc/internal/store"\n')
    w("svc/internal/store/repo.go", 'package store\nimport (\n\t"os"\n\t"example.com/svc/internal/domain"\n)\n')
    # web: a Next.js app.
    w("web/src/app/orders/page.tsx", 'import { get } from "@/features/orders/api/orders-api";\n')
    w("web/features/orders/model/order.ts", "export type Order = { id: string };\n")
    w("web/features/orders/api/orders-api.ts", "export const get = () => 1;\n")
    w("web/features/orders/usecase/list.ts", "export const x = 1;\n")
    w("web/features/orders/components/OrderList.tsx", 'import { get } from "@/features/orders/api/orders-api";\n')
    w("web/features/orders/model/ghost.test.ts", "export const t = 1;\n")
    w("web/features/orders/model/bad.ts", "// ------ divider\n")
    w("web/BadFile.ts", "export const x=1;\n")
    # pyapp: a Python app.
    w("pyapp/pyproject.toml", "[project]\nname='x'\n")
    w("pyapp/src/shop_api/__init__.py", "")
    w("pyapp/src/shop_api/features/__init__.py", "")
    w("pyapp/src/shop_api/features/orders/__init__.py", "")
    w("pyapp/src/shop_api/features/orders/domain/__init__.py", "")
    w("pyapp/src/shop_api/features/orders/domain/order.py", "import subprocess\n")
    w("pyapp/src/shop_api/features/orders/use_cases/__init__.py", "")
    w("pyapp/src/shop_api/features/orders/use_cases/place_order.py", "from ..adapters.repository import X\n")
    w("pyapp/src/shop_api/features/orders/adapters/__init__.py", "")
    w("pyapp/src/shop_api/features/orders/adapters/repository.py", "from ..ports import X\n")
    w("pyapp/src/shop_api/features/orders/ports.py",
      "from typing import Protocol\nclass Repo(Protocol):\n    def find(self): ...\n")
    w("pyapp/src/shop_api/features/orders/flatfile.py", "X=1\n")
    w("pyapp/src/shop_api/shared/__init__.py", "")
    w("pyapp/src/shop_api/entry/__init__.py", "")
    w("pyapp/src/shop_api/entry/main.py", "X=1\n")
    w("pyapp/badName.py", "X=1\n")
    w("pyapp/tests/test_misc.py", "")
    # plug: a plugin app (wrapper script, flat feature file, unused port, stray test).
    w("plug/scripts/tool.py", "import sys\n\n\ndef helper():\n    pass\n")
    w("plug/scripts/pkg/__init__.py", "")
    w("plug/scripts/pkg/pipeline.py", "")
    w("plug/scripts/pkg/pipeline/__init__.py", "")
    w("plug/scripts/pkg/pipeline/domain/__init__.py", "")
    w("plug/scripts/pkg/pipeline/domain/findings.py", "import subprocess\n")
    w("plug/scripts/pkg/pipeline/use_cases/__init__.py", "")
    w("plug/scripts/pkg/pipeline/use_cases/gate.py", "def run():\n    pass\n")
    w("plug/scripts/pkg/pipeline/ports.py", "from typing import Protocol\nclass Gate(Protocol):\n    def check(self): ...\n")
    w("plug/scripts/pkg/pipeline/adapters/__init__.py", "")
    w("plug/scripts/pkg/pipeline/adapters/git.py", "from ..ports import Gate\n")
    w("plug/scripts/webData.py", "")
    w("plug/tests/test_misc.py", "")
    # database/shop_db: a database project with no schema.sql (db-entry).
    w(DB + "public/tables/OrderItems.sql",
      "CREATE TABLE OrderItems (Id bigint, ord_amt int, customer_id bigint NOT NULL, "
      "created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);")
    w(DB + "public/tables/orders.sql",
      "CREATE TABLE orders (id bigint PRIMARY KEY, customer_id bigint NOT NULL, "
      "created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);")
    w(DB + "docs/shared.md", "x")
    cfg = {"apps": [
        {"path": "api", "stack": "go", "database": "postgres"},
        {"path": "svc", "stack": "go", "layers": LAYERS, "pure_layers": ["internal/domain"]},
        {"path": "web", "stack": "nextjs"},
        {"path": "pyapp", "stack": "python"},
        {"path": "plug", "stack": "plugin"},
        {"path": "database/shop_db", "stack": "database", "database": "postgres"},
    ], "architecture": True}
    w(".omi/omi-setting.json", json.dumps({"version": 1, "skills": cfg}))

    def h(rel):
        return hashlib.sha1((root / rel).read_bytes()).hexdigest()

    # Migrations as if changed since the docs state was taken: the docs rule fires (db-docs).
    state = {"apps": {
        "api": {"migrations": {"api/migrations/0001_init.sql": "0" * 40},
                "docs": {"api/docs/database/orders.md": h("api/docs/database/orders.md")}},
        "database/shop_db": {"migrations": {DB + "public/tables/orders.sql": "0" * 40,
                                            DB + "public/tables/OrderItems.sql": "0" * 40},
                             "docs": {DB + "docs/shared.md": h(DB + "docs/shared.md")}},
    }}
    w(".omi/state/state.json", json.dumps(state))
    return root


def key(v):
    return f"{v['rule']}|{v['path']}|{v['problem']}"


class SameOutput(unittest.TestCase):
    def run_check(self, root, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *extra],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_moved_check_matches_recorded_0_18_1(self):
        # Catches: a rule changing its key, message or exit code in the move.
        with tempfile.TemporaryDirectory() as tmp:
            root = build_sample(Path(tmp))
            p = self.run_check(root, "--json")
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(json.loads(p.stdout), json.loads(FIXTURE.read_text(encoding="utf-8")))

    def test_baseline_of_recorded_keys_leaves_nothing_new(self):
        # Catches: a 0.18.1 baseline no longer matching after the move.
        with tempfile.TemporaryDirectory() as tmp:
            root = build_sample(Path(tmp))
            recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
            self.assertTrue(recorded["new"])
            state = root / ".omi/state"
            state.mkdir(parents=True, exist_ok=True)
            (state / "baseline.json").write_text(
                json.dumps({"version": 1, "violations": sorted(key(v) for v in recorded["new"])}),
                encoding="utf-8")
            p = self.run_check(root, "--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout)
            self.assertEqual(out["new"], [])
            self.assertEqual(out["baselined"], len(recorded["new"]))


if __name__ == "__main__":
    unittest.main()
