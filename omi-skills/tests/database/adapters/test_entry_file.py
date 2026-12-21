import helpers  # noqa: F401

from omi_skills.database.adapters.entry_file import EntryFile


def test_write_uses_lf_newlines(tmp_path):
    path = tmp_path / "schema.sql"
    EntryFile().write(path, "a\nb\n")
    assert path.read_bytes() == b"a\nb\n"
