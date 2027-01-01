"""Adding how to run now to a quota stop's detail (agents/domain/off_hours)."""
import helpers  # noqa: F401
import unittest

from omi_squad.agents.domain.off_hours import run_anyway


class RunAnyway(unittest.TestCase):
    def test_engineer_names_the_first_profile_in_its_off_hours(self):
        detail = "no engineer profile of level low can run; a: off hours until 11:00; b: resting until X"
        self.assertEqual(detail + run_anyway(detail, "engineer", "OMI-12"),
                         detail + "; run it now anyway: run OMI-12 --profile a")

    def test_engineer_names_the_profile_after_an_off_one(self):
        detail = "no engineer profile of level low can run; a: off; b: off hours until Tue 06:00"
        self.assertEqual(detail + run_anyway(detail, "engineer", "OMI-12"),
                         detail + "; run it now anyway: run OMI-12 --profile b")

    def test_another_role_says_how_to_clear_the_off_hours(self):
        detail = "no reviewer profile of level high can run; a: off; b: off hours until Tue 06:00"
        self.assertEqual(detail + run_anyway(detail, "reviewer", "OMI-12"),
                         detail + "; to use it now: squad-config profile edit b --off-hours none")

    def test_a_name_with_a_space_is_quoted(self):
        detail = "no engineer profile of level low can run; go low: off hours until 11:00"
        self.assertEqual(detail + run_anyway(detail, "engineer", "OMI-12"),
                         detail + '; run it now anyway: run OMI-12 --profile "go low"')
        reviewer = "no reviewer profile of level high can run; go low: off hours until Tue 06:00"
        self.assertEqual(reviewer + run_anyway(reviewer, "reviewer", "OMI-12"),
                         reviewer + '; to use it now: squad-config profile edit "go low" --off-hours none')

    def test_only_resting_or_off_profiles_adds_nothing(self):
        for detail in ("no engineer profile of level low can run; a: off; b: resting until X",
                       "no engineer profile of level low can run; a: off"):
            with self.subTest(detail):
                self.assertEqual(run_anyway(detail, "engineer", "OMI-12"), "")


if __name__ == "__main__":
    unittest.main()
