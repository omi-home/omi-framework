from pathlib import Path

import helpers  # noqa: F401

from omi_skills.database.adapters.migration_files import MigrationFiles
from omi_skills.shared.domain.config import App


def test_database_stack_matches_tables_folder_case_sensitively(tmp_path):
    app = App("database/shop", "database", "postgres", "*/tables")
    # Two schema folders: a file system that ignores case cannot hold Tables/ and tables/ side by side.
    for folder in ("database/shop/legacy/Tables", "database/shop/public/tables"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "x.sql").write_text("", encoding="utf-8")
    files = MigrationFiles()
    assert files.migration_files(tmp_path, app) == ["database/shop/public/tables/x.sql"]


def test_skips_designer_and_snapshot_files(tmp_path):
    app = App("api", "dotnet", "mssql", "src/*/Migrations")
    folder = tmp_path / "api/src/Shop/Migrations"
    folder.mkdir(parents=True)
    for name in ("A.cs", "A.Designer.cs", "ShopModelSnapshot.cs"):
        (folder / name).write_text("", encoding="utf-8")
    assert MigrationFiles().migration_files(tmp_path, app) == ["api/src/Shop/Migrations/A.cs"]
