"""The release-notes lines of what quality control did not really verify."""
import unittest

import helpers  # noqa: F401  (puts the plugin scripts on sys.path)
from omi_squad.quality.use_cases.accept import not_verified


def row(id_, result, evidence, accepted=None):
    return {"id": id_, "result": result, "evidence": evidence, "accepted": accepted, "text": f"text of {id_}"}


class NotVerified(unittest.TestCase):
    def test_accepted_and_stand_in_rows_are_listed(self):
        # Catches: a criterion checked only against a stand-in released as if it ran on real Docker.
        rows = [row("OMI-1.1", "PASS", "ran it"),
                row("OMI-1.2", "PASS", "not on real Docker: a fake client"),
                row("OMI-1.3", "CANNOT_CHECK", "accepted: by hand", accepted="by hand")]
        self.assertEqual(not_verified(rows), ["- OMI-1.2: text of OMI-1.2 (not on real Docker: a fake client)",
                                              "- OMI-1.3: text of OMI-1.3 (by hand)"])


if __name__ == "__main__":
    unittest.main()
