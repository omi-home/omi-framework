import helpers  # noqa: F401

from omi_skills.database.adapters.state_files import StateFiles


def test_load_state_of_a_fresh_project_is_empty(tmp_path):
    assert StateFiles().load_state(tmp_path).get("apps", {}) == {}


def test_saved_state_loads_back(tmp_path):
    files = StateFiles()
    files.save_state(tmp_path, {"apps": {"api": {"migrations": {"a.sql": "x"}, "docs": {}}}})
    assert files.load_state(tmp_path)["apps"]["api"]["migrations"] == {"a.sql": "x"}
