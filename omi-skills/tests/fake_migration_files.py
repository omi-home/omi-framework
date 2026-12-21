"""In-memory migration and state ports for database use-case tests."""


class FakeMigrationFiles:
    def __init__(self, migrations=None, texts=None, docs=None, hashes=None):
        self.migrations = list(migrations or [])
        self.texts = dict(texts or {})
        self.docs = list(docs or [])
        self._hashes = dict(hashes or {})

    def migration_files(self, root, app):
        return list(self.migrations)

    def read(self, root, rel):
        return self.texts[rel]

    def hashes(self, root, rels):
        return {rel: self._hashes.get(rel, rel) for rel in rels}

    def doc_files(self, root, app):
        return list(self.docs)


class FakeStateStore:
    def __init__(self, value=None):
        self.value = value or {}
        self.saved = []

    def load_state(self, root):
        return self.value

    def save_state(self, root, state):
        self.saved.append(state)
        self.value = state
