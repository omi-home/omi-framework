"""stack_detection: pure stack and database decisions over file names and texts."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.domain.stack_detection import _database, _stack_of  # noqa: E402


class StackDetection(unittest.TestCase):
    def test_stack_of_flags_a_backend_sharing_a_folder_with_web(self):
        # Catches: a react app silently dropped because a backend was found in the same folder.
        self.assertEqual(_stack_of({"go.mod", "package.json"}, {"dependencies": {"react": "19"}}, False),
                         ("go", "also a react app in the same folder; one stack per path, move it or add it by hand"))

    def test_database_rejects_two_drivers_but_accepts_one(self):
        # Catches: a guessed engine when both drivers are present; a missed engine when one is present.
        self.assertEqual(_database("psycopg pyodbc"),
                         (None, "drivers for both postgres and mssql; set 'database' by hand"))
        self.assertEqual(_database("require github.com/jackc/pgx/v5 v5"), ("postgres", ""))


if __name__ == "__main__":
    unittest.main()
