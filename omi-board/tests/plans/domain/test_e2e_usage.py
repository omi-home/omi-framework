"""plans.domain.e2e_usage: statically map e2e CLI commands to reachable modules."""
import unittest

from omi_board.plans.domain.e2e_usage import commands, prepare, reach


class Commands(unittest.TestCase):
    def test_collects_literal_cli_words_in_file_order(self):
        text = '''
run_cli_json(self.root, "squad-config", "account", "add", "x", "--kind", "subscription")

def helper(name):
    return run_cli(self.root, "squad-config", "pick", name)
'''
        self.assertEqual(commands(text), [("squad-config", "account", "add", "x"),
                                          ("squad-config", "pick")])


class Reach(unittest.TestCase):
    def test_reaches_handler_wiring_use_cases_imports_and_ports_adapters(self):
        pkg = "pkg"
        sources = {
            "pkg/entry/cli/main.py": (
                "from . import profile_commands\n"
                "def build_parser():\n"
                "    parser = _Parser()\n"
                "    sub = parser.add_subparsers()\n"
                "    squad = sub.add_parser('squad-config')\n"
                "    ssub = squad.add_subparsers()\n"
                "    profile_commands.register(ssub)\n"
            ),
            "pkg/entry/cli/profile_commands.py": (
                "from .. import wiring\n"
                "def _cmd_pick(args):\n"
                "    return wiring.pick()\n"
                "def register(ssub):\n"
                "    p = ssub.add_parser('pick')\n"
                "    p.set_defaults(run=_cmd_pick)\n"
            ),
            "pkg/entry/wiring.py": (
                "from ..profiles.use_cases.pick import pick as pick_case\n"
                "from ..quota.use_cases.low_accounts import low_accounts\n"
                "def pick():\n"
                "    pick_case()\n"
                "    low_accounts()\n"
            ),
            "pkg/profiles/use_cases/pick.py": "from ..ports import Ports\n",
            "pkg/quota/use_cases/low_accounts.py": "from ..ports import Ports\n",
            "pkg/quota/ports.py": "from .adapters.sqlite_quota import SqliteQuota\n",
            "pkg/quota/adapters/sqlite_quota.py": "class SqliteQuota: pass\n",
            "pkg/items/use_cases/add_item.py": "class AddItem: pass\n",
        }
        found = reach(("squad-config", "pick"), sources, pkg)
        self.assertIn("pkg/entry/cli/profile_commands.py", found)
        self.assertIn("pkg/entry/wiring.py", found)
        self.assertIn("pkg/profiles/use_cases/pick.py", found)
        self.assertIn("pkg/quota/use_cases/low_accounts.py", found)
        self.assertIn("pkg/quota/adapters/sqlite_quota.py", found)
        self.assertNotIn("pkg/items/use_cases/add_item.py", found)
    def test_resolves_nested_command_helper_closure(self):
        sources = {
            "pkg/entry/cli/main.py": (
                "def _command(sub, common, name, run, help_text):\n"
                "    p = sub.add_parser(name, parents=[common])\n"
                "    p.set_defaults(run=run)\n"
                "    return p\n"
                "def build_parser():\n"
                "    parser = _Parser()\n"
                "    sub = parser.add_subparsers()\n"
                "    common = _Parser()\n"
                "    def command(name, run, help_text):\n"
                "        return _command(sub, common, name, run, help_text)\n"
                "    command('pick', _cmd_pick, 'pick')\n"
                "    command('other', _cmd_other, 'other')\n"
                "def _cmd_pick(args):\n"
                "    pass\n"
                "def _cmd_other(args):\n"
                "    pass\n"
            )
        }
        found = reach(("pick",), sources, "pkg")
        self.assertIn("pkg/entry/cli/main.py", found)
        self.assertIn("pkg/entry/cli/main.py", reach(("other",), sources, "pkg"))

    def test_prepared_usage_reaches_commands_without_global_cache(self):
        sources = {
            "pkg/entry/cli/main.py": (
                "def build_parser():\n"
                "    parser = _Parser()\n"
                "    sub = parser.add_subparsers()\n"
                "    p = sub.add_parser('pick')\n"
                "    p.set_defaults(run=_cmd_pick)\n"
                "def _cmd_pick(args):\n"
                "    pass\n"
            ),
            "pkg/entry/cli/other.py": "pass\n",
        }
        usage = prepare(sources, "pkg")
        self.assertIn("pkg/entry/cli/main.py", usage.reach(("pick",)))
        self.assertIsInstance(usage.reach(("missing",)), set)

    def test_resolves_command_chain_and_generic_register_function(self):
        sources = {
            "pkg/entry/cli/main.py": (
                "from . import board_commands\n"
                "def _command(sub, common, name, run, help_text):\n"
                "    p = sub.add_parser(name, parents=[common])\n"
                "    p.set_defaults(run=run)\n"
                "    return p\n"
                "def build_parser():\n"
                "    parser = _Parser()\n"
                "    sub = parser.add_subparsers()\n"
                "    common = _Parser()\n"
                "    def command(name, run, help_text):\n"
                "        return _command(sub, common, name, run, help_text)\n"
                "    board_commands.register_special(sub, common, command)\n"
            ),
            "pkg/entry/cli/board_commands.py": (
                "def register_special(sub, common, command):\n"
                "    command('special', _cmd_special, 'special').add_argument('key')\n"
                "def _cmd_special(args):\n"
                "    pass\n"
            ),
        }
        found = reach(("special", "key"), sources, "pkg")
        self.assertIn("pkg/entry/cli/board_commands.py", found)


if __name__ == "__main__":
    unittest.main()
