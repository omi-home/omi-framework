from omi_board.items.adapters.template_files import TemplateFiles


def test_read_epic_returns_the_epic_template():
    text = TemplateFiles().read("epic")
    assert "- <A feature, NFR or CR this epic groups; link them with `--parent`.>" in text.splitlines()
    assert text.startswith("## Goal")


def test_read_bug_reads_the_package_file():
    text = TemplateFiles().read("bug")
    for section in ("## Observed", "## Expected", "## Repro", "## Where"):
        assert section in text


def test_template_files_has_no_root():
    assert not hasattr(TemplateFiles(), "root")
