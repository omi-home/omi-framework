"""skill_jobs: parse skill frontmatter and match the omi jobs a skill describes."""
import sys
import unittest
from pathlib import Path

from helpers import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from omi_skills.setup.domain.skill_jobs import JOB_PATTERNS, NOT_FOR, _frontmatter  # noqa: E402


class SkillJobs(unittest.TestCase):
    def test_frontmatter_joins_continuation_lines(self):
        # Catches: a folded description losing the words that identify a skill's job.
        meta = _frontmatter("---\nname: drive\ndescription: >\n  Click through pages.\n  Not for: planning.\n---\nbody\n")
        self.assertEqual(meta, {"name": "drive", "description": "Click through pages. Not for: planning."})

    def test_not_for_stops_job_matching(self):
        # Catches: a plugin skill still flagged as debug/execute when it says it is not for those jobs.
        text = "Red-green TDD. Not for: planning, debugging or UI design."
        matching = f"tdd2 {NOT_FOR.split(text)[0]}"
        self.assertEqual([j for j, p in JOB_PATTERNS.items() if p.search(matching)], ["execute"])
        self.assertNotIn("debug", [j for j, p in JOB_PATTERNS.items() if p.search(matching)])
        self.assertNotIn("ui-design", [j for j, p in JOB_PATTERNS.items() if p.search(matching)])


if __name__ == "__main__":
    unittest.main()
