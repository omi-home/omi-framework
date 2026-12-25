"""In-memory EntryFile port for database use-case tests."""


class FakeEntryFile:
    def __init__(self, text):
        self.text = text
        self.writes = []

    def read(self, path):
        return self.text

    def write(self, path, text):
        self.writes.append((path, text))
