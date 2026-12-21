import unittest
from pathlib import Path

import helpers  # noqa: F401
from omi_skills.layout.use_cases.check_layout import check_layout
from omi_skills.shared.domain.config import App, Config


class FakeFileSource:
    def __init__(self, paths):
        self.paths = paths
        self.reads = []

    def files(self, cfg, app, exts):
        return self.paths

    def read(self, path):
        self.reads.append(Path(path))
        return ""

    def exists(self, path):
        return False


class CheckLayout(unittest.TestCase):
    def test_check_layout_reads_files_through_the_port(self):
        cfg = Config(root=Path("/workspace"), apps=[App(path="api", stack="go")])
        source = FakeFileSource(["internal/orders/Bad.go"])
        violations = check_layout(cfg, source)
        self.assertEqual([(v.rule, v.path) for v in violations], [("naming", "api/internal/orders/Bad.go")])
        self.assertEqual(source.reads, [])

    def test_database_project_app_is_skipped(self):
        cfg = Config(root=Path("/workspace"),
                     apps=[App(path="db", stack="database", database="postgres", migrations="*/tables")])
        source = FakeFileSource(["public/tables/Bad.sql"])
        self.assertEqual(check_layout(cfg, source), [])
        self.assertEqual(source.paths, ["public/tables/Bad.sql"])


if __name__ == "__main__":
    unittest.main()
