"""The status text (workspace/domain/status_text): unpriced runs marked after the cost."""
import unittest

import helpers  # noqa: F401  puts scripts/ on sys.path

from omi_squad.workspace.domain.status_text import status_text


def _data(item_unpriced, total_unpriced):
    row = dict(status="open", assignee="eng-1", attempts=1, input_tokens=1, output_tokens=1,
               cost_usd=0.5, skills={}, unpriced=item_unpriced)
    return {"items": [dict(row, key="OMI-2", stage="running", last_stop=None)],
            "totals": dict(runs=2, input_tokens=1, output_tokens=1, cache_read_tokens=0, cost_usd=0.5,
                           unpriced=total_unpriced),
            "docker": None, "kept": [], "orphaned": []}


class StatusText(unittest.TestCase):
    def test_unpriced_runs_shown(self):
        # Catches: a run with no price (null cost) shown as $0 with no mark, so missing cost data
        # looks like a free run; the item and total lines name the unpriced count after the cost.
        lines = status_text(_data(1, 1)).splitlines()
        item = next(x for x in lines if x.startswith("OMI-2"))
        total = next(x for x in lines if x.startswith("total:"))
        self.assertTrue(item.endswith("(+1 unpriced)"), item)
        self.assertTrue(total.endswith("(+1 unpriced)"), total)

    def test_orphan_line(self):
        data = dict(_data(0, 0), orphaned=[{"key": "OMI-2", "stage": "gate", "resume": "omi_squad.py gate OMI-2"}])
        self.assertIn("orphaned OMI-2: stage gate, no live squad command; resume: omi_squad.py gate OMI-2",
                      status_text(data).splitlines())

    def test_priced_runs_not_marked(self):
        lines = status_text(_data(0, 0)).splitlines()
        item = next(x for x in lines if x.startswith("OMI-2"))
        total = next(x for x in lines if x.startswith("total:"))
        self.assertNotIn("unpriced", item)
        self.assertNotIn("unpriced", total)


if __name__ == "__main__":
    unittest.main()
