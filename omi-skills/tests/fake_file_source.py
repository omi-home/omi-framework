"""In-memory FileSource + ImportReader fakes for the architecture use-case tests."""
from pathlib import Path


class FakeFileSource:
    """FileSource over a {project-relative path: text} dict, returning app-relative files."""

    def __init__(self, texts, root=None):
        self._texts = dict(texts)
        self._root = Path(root) if root else Path("/fixture")
        self.reads = []
        self.file_calls = 0

    def files(self, cfg, app, exts):
        self.file_calls += 1
        """App-relative paths under the app with matching extensions; cfg.ignore is not applied."""
        prefix = "" if app.path == "." else app.path + "/"
        out = []
        for rel in sorted(self._texts):
            if prefix and not rel.startswith(prefix):
                continue
            app_rel = rel[len(prefix):] if prefix else rel
            if app_rel.endswith(tuple(exts)):
                out.append(app_rel)
        return out

    def read(self, path):
        self.reads.append(Path(path))
        key = self._key(path)
        if key not in self._texts:
            raise FileNotFoundError(key)
        return self._texts[key]

    def exists(self, path):
        return self._key(path) in self._texts

    def _key(self, path):
        p = Path(path)
        try:
            return p.relative_to(self._root).as_posix()
        except ValueError:
            return p.as_posix()


class FakeImportReader:
    """ImportReader returning canned imports by module name (default: none)."""

    def __init__(self, by_module=None):
        self._by_module = dict(by_module or {})
        self.calls = []

    def imports(self, text, module):
        self.calls.append((text, module))
        return list(self._by_module.get(module, []))

    def io_calls(self, text):
        return []

    def definitions(self, text):
        return []


def fake_readers(py=None, js=None):
    return FakeImportReader(py), FakeImportReader(js)
