"""In-memory ChangeSource fake for the check_change use-case tests."""


class FakeChangeSource:
    """A canned change: changed and added paths, diff text, base/head texts, uncommitted count."""

    def __init__(self, changed=(), added=(), diff="", base_texts=None, head_texts=None, uncommitted=0,
                 tests=()):
        self._changed = list(changed)
        self._added = list(added)
        self._diff = diff
        self._base = dict(base_texts or {})
        self._head = dict(head_texts or {})
        self._uncommitted = uncommitted
        self._tests = frozenset(tests)

    def changed(self):
        return list(self._changed)

    def added(self):
        return list(self._added)

    def diff(self):
        return self._diff

    def base_text(self, path):
        return self._base.get(path, "")

    def head_text(self, path):
        return self._head.get(path, "")

    def uncommitted(self):
        return self._uncommitted

    def has_test(self, name):
        return name in self._tests
