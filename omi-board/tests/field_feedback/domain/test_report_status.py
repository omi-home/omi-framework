import pytest

from omi_board.field_feedback.domain.report_status import report_status


@pytest.mark.parametrize("stored", ["done", "dismissed"])
@pytest.mark.parametrize("fixes", [[], ["todo"], ["cancelled"], ["done", "todo"]])
def test_a_closed_report_keeps_its_stored_status(stored, fixes):
    assert report_status(stored, fixes) == stored


@pytest.mark.parametrize("fixes", [[], ["cancelled"], ["cancelled", "cancelled"]])
def test_no_live_fix_makes_it_new(fixes):
    assert report_status("open", fixes) == "new"


@pytest.mark.parametrize("fixes", [["done"], ["done", "cancelled"], ["cancelled", "done", "done"]])
def test_every_fix_done_makes_it_done(fixes):
    assert report_status("open", fixes) == "done"


@pytest.mark.parametrize("fixes", [["todo"], ["in_progress"], ["todo", "cancelled"],
                                   ["done", "todo"], ["done", "in_progress"]])
def test_a_live_unfinished_fix_keeps_it_planned(fixes):
    assert report_status("open", fixes) == "planned"
