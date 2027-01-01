"""plans.domain.registrars: source files that register the commands of a module."""
import unittest

from omi_board.plans.domain.registrars import registrars


class Registrars(unittest.TestCase):
    def test_finds_a_register_call(self):
        sources = {
            "pkg/item_commands.py": "",
            "pkg/main.py": "from pkg import item_commands\nitem_commands.register(sub)\n",
            "pkg/other.py": "from pkg import item_commands\nitem_commands.other(sub)\n",
        }
        self.assertEqual(registrars("pkg/item_commands.py", sources), ["pkg/main.py"])

    def test_finds_a_register_call_with_a_word_suffix(self):
        sources = {
            "pkg/item_commands.py": "",
            "pkg/main.py": "from pkg import item_commands\nitem_commands.register_milestone(sub)\n",
        }
        self.assertEqual(registrars("pkg/item_commands.py", sources), ["pkg/main.py"])

    def test_importer_without_a_register_call_is_not_a_registrar(self):
        sources = {
            "pkg/item_commands.py": "",
            "pkg/main.py": "from pkg import item_commands\n",
        }
        self.assertEqual(registrars("pkg/item_commands.py", sources), [])

    def test_non_python_module_gives_nothing(self):
        sources = {"pkg/main.py": "item_commands.register(sub)\n"}
        self.assertEqual(registrars("pkg/item_commands.js", sources), [])


if __name__ == "__main__":
    unittest.main()
