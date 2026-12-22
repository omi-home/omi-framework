import unittest
from pathlib import Path

import helpers  # noqa: F401
from fake_file_source import FakeFileSource
from omi_skills.layout.use_cases.check_layout import check_layout
from omi_skills.shared.domain.config import App, Config


class CheckLayout(unittest.TestCase):
    def test_check_layout_reads_files_through_the_port(self):
        cfg = Config(root=Path("/workspace"), apps=[App(path="api", stack="go")])
        source = FakeFileSource({"api/internal/orders/Bad.go": ""})
        violations = check_layout(cfg, source)
        self.assertEqual([(v.rule, v.path) for v in violations], [("naming", "api/internal/orders/Bad.go")])
        self.assertEqual(source.reads, [])

    def test_database_project_app_is_skipped(self):
        cfg = Config(root=Path("/workspace"),
                     apps=[App(path="db", stack="database", database="postgres", migrations="*/tables")])
        source = FakeFileSource({"db/public/tables/Bad.sql": ""})
        self.assertEqual(check_layout(cfg, source), [])
        self.assertEqual(source.file_calls, 0)


if __name__ == "__main__":
    unittest.main()
