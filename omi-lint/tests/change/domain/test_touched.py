"""Which lint commands a change calls for: the apps of the repo it touches."""
import unittest

import helpers  # noqa: F401

from omi_lint.change.domain.touched import touched_apps, touched_commands
from omi_lint.shared.domain.config import App, Command


def app(path, *commands):
    return App(path, "go", lint=list(commands))


def lint(run, *paths):
    return Command(run, paths)


def found(apps, changed, repo="work"):
    return [(a.path, command) for a, command in touched_commands(apps, repo, changed)]


class Touched(unittest.TestCase):
    def test_app_that_is_the_repo(self):
        apps = [app("work", lint("one"), lint("two"))]
        self.assertEqual(found(apps, ["a.go"]), [("work", "one"), ("work", "two")])
        self.assertEqual(found(apps, []), [])

    def test_app_inside_the_repo(self):
        apps = [app("work/api", lint("one"))]
        self.assertEqual(found(apps, ["api/a.go"]), [("work/api", "one")])
        self.assertEqual(found(apps, ["apix/a.go", "web/a.ts"]), [])

    def test_app_of_another_repo_is_left_alone(self):
        apps = [app("other", lint("one")), app("workshop/api", lint("two")), app(".", lint("three"))]
        self.assertEqual(found(apps, ["a.go", "api/a.go"]), [])

    def test_workspace_that_is_the_repo(self):
        apps = [app(".", lint("root")), app("api", lint("api"))]
        self.assertEqual(found(apps, ["api/a.go"], repo="."), [("api", "api")])
        self.assertEqual(found(apps, ["a.go"], repo="."), [(".", "root")])

    def test_a_path_belongs_to_the_deepest_app(self):
        apps = [app("work", lint("outer")), app("work/api", lint("inner"))]
        self.assertEqual(found(apps, ["api/a.go"]), [("work/api", "inner")])
        self.assertEqual(found(apps, ["a.go"]), [("work", "outer")])
        # A nested app without a command still keeps its paths from the outer one.
        self.assertEqual(found([app("work", lint("outer")), app("work/api")], ["api/a.go"]), [])

    def test_command_paths_hit_and_missed(self):
        apps = [app("work/api", lint("one", "./internal/"), lint("two", "cmd", "go.mod"), lint("all", "."))]
        self.assertEqual(found(apps, ["api/internal/a.go"]), [("work/api", "one"), ("work/api", "all")])
        self.assertEqual(found(apps, ["api/go.mod"]), [("work/api", "two"), ("work/api", "all")])
        self.assertEqual(found(apps, ["api/cmdx/a.go", "cmd/a.go"]), [("work/api", "all")])

class TouchedApps(unittest.TestCase):
    def paths(self, apps, changed, repo="work"):
        return [a.path for a in touched_apps(apps, repo, changed)]

    def test_a_nested_app_owns_its_paths(self):
        apps = [app("work"), app("work/api")]
        self.assertEqual(self.paths(apps, ["api/a.go"]), ["work/api"])
        self.assertEqual(self.paths(apps, ["a.go"]), ["work"])
        self.assertEqual(self.paths(apps, ["a.go", "api/a.go"]), ["work", "work/api"])
        self.assertEqual(self.paths(apps, []), [])

    def test_an_app_of_another_repo_is_left_alone(self):
        self.assertEqual(self.paths([app("other"), app("workshop/api")], ["a.go", "api/a.go"]), [])


if __name__ == "__main__":
    unittest.main()
