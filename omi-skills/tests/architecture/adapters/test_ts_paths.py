"""read_aliases: path aliases of a tsconfig.json text."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.adapters.ts_paths import read_aliases


class ReadAliases(unittest.TestCase):
    def test_comments_and_trailing_comma(self):
        text = '''{
  // a line comment with "quotes"
  "compilerOptions": {
    /* block */
    "url": "http://example.com",
    "paths": { "@/*": ["./src/*"], },
  },
}'''
        self.assertEqual(read_aliases(text, False), {"@/": "src/"})

    def test_base_url(self):
        text = '{"compilerOptions": {"baseUrl": "src", "paths": {"@/*": ["*"], "~/*": ["lib/*", "other/*"]}}}'
        self.assertEqual(read_aliases(text, False), {"@/": "src/", "~/": "src/lib/"})

    def test_root_alias(self):
        self.assertEqual(read_aliases('{"compilerOptions": {"paths": {"@/*": ["./*"]}}}', True), {"@/": ""})

    def test_catch_all_pattern_is_skipped(self):
        self.assertEqual(read_aliases('{"compilerOptions": {"paths": {"*": ["types/*"]}}}', True), {"@/": "src/"})

    def test_no_file_gives_the_default(self):
        self.assertEqual(read_aliases(None, True), {"@/": "src/"})
        self.assertEqual(read_aliases(None, False), {"@/": ""})

    def test_broken_text_gives_the_default(self):
        self.assertEqual(read_aliases("{ not json", True), {"@/": "src/"})
        self.assertEqual(read_aliases('{"compilerOptions": []}', False), {"@/": ""})

    def test_no_paths_gives_the_default(self):
        self.assertEqual(read_aliases('{"compilerOptions": {"strict": true}}', True), {"@/": "src/"})


if __name__ == "__main__":
    unittest.main()
