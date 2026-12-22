"""plans.domain.file_notes: delete/move intent read from a task's Modify notes."""
import unittest

from omi_board.plans.domain.file_notes import deleted_modules, moved_names


def _task(note, path="a/foo.py"):
    body = f"- Modify: `{path}` ({note})\n"
    return {"files": [("modify", path)], "body": body}


class FileNotes(unittest.TestCase):
    def test_deleted_only_when_the_word_aims_at_the_file(self):
        for note in ("delete it", "deleted", "delete the file", "task deletes it"):
            self.assertEqual(deleted_modules(_task(note)), ["a/foo.py"], note)
        for note in ("remove the unused `bar` option", "remove the X helper",
                     "removes the old cache", "not deleted yet, still used",
                     "skip deleted rows in `list`", "`old`: remove it from `__all__`"):
            self.assertEqual(deleted_modules(_task(note)), [], note)

    def test_deleted_requires_the_path_in_files(self):
        task = {"files": [("modify", "a/other.py")], "body": "- Modify: `a/foo.py` (delete it)\n"}
        self.assertEqual(deleted_modules(task), [])

    def test_moved_takes_only_names_right_after_the_move_word(self):
        task = _task("move `thing` to `c.py`; `helper` stays")
        self.assertEqual(moved_names(task, "a/foo.py"), ["thing"])
        task = _task("move `thing` out of it")
        self.assertEqual(moved_names(task, "a/foo.py"), ["thing"])
        task = _task("moves `x` and `y` into `c.py`")
        self.assertEqual(moved_names(task, "a/foo.py"), ["x", "y"])
        task = _task("renamed, not moved: `thing`")
        self.assertEqual(moved_names(task, "a/foo.py"), [])


class DeleteItFrom(unittest.TestCase):
    def test_delete_it_from_something_is_not_a_file_delete(self):
        # Catches: "`old`: delete it from `__all__`" marking the whole file as deleted.
        self.assertEqual(deleted_modules(_task("`old`: delete it from `__all__`")), [])
        self.assertEqual(deleted_modules(_task("`old`: deletes it from `__all__`")), [])
        self.assertEqual(deleted_modules(_task("delete it")), ["a/foo.py"])
        self.assertEqual(deleted_modules(_task("delete it; callers use x")), ["a/foo.py"])

    def test_delete_it_from_without_a_backticked_name_still_deletes(self):
        for note in ("delete it from the repo", "delete it from disk"):
            self.assertEqual(deleted_modules(_task(note)), ["a/foo.py"], note)
        self.assertEqual(deleted_modules(_task("delete items from the list")), [])


if __name__ == "__main__":
    unittest.main()
