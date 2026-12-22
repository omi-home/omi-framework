"""web_dependency: the React and Next.js layer table, an allowed and a refused case per row."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.web_dependency import fetch_problem, web_fix, web_problem
from omi_skills.architecture.domain.web_layout import WebPlace


def f(layer, feature="orders"):
    return WebPlace("feature", feature, layer)


MODEL, UC, API, COMP = f("model"), f("use-cases"), f("api"), f("components")
ENTRY = WebPlace("entry", None, None)
SHARED = WebPlace("shared", None, "model")
UI = WebPlace("ui", None, None)

ALLOWED = [
    (MODEL, "zod", None), (MODEL, "x", f("model")), (MODEL, "x", f("model", "users")), (MODEL, "x", SHARED),
    (UC, "react", None), (UC, "x", API), (UC, "x", MODEL), (UC, "x", f("model", "users")),
    (API, "x", MODEL), (API, "node:fs", None), (API, "axios", None), (API, "x", f("api")),
    (COMP, "react", None), (COMP, "x", UC), (COMP, "x", f("components", "users")), (COMP, "x", UI), (COMP, "x", MODEL),
    (ENTRY, "x", UC), (ENTRY, "x", COMP), (ENTRY, "next/link", None),
    (SHARED, "x", WebPlace("shared", None, "model")),
]
REFUSED = [
    (MODEL, "x", UC), (MODEL, "x", API), (MODEL, "x", COMP), (MODEL, "react", None), (MODEL, "react-dom/client", None),
    (MODEL, "next/link", None), (MODEL, "node:fs/promises", None), (MODEL, "axios", None),
    (UC, "x", COMP), (UC, "fs", None), (UC, "ky", None),
    (API, "x", COMP),
    (COMP, "x", API), (COMP, "fs", None), (COMP, "got", None),
    (ENTRY, "x", API),
    (SHARED, "x", MODEL), (SHARED, "x", f("components")),
    (COMP, "x", f("use-cases", "users")), (COMP, "x", f("api", "users")),
    (MODEL, "x", f("api", "users")),
]


class WebProblemTest(unittest.TestCase):
    def test_allowed(self):
        for src, spec, dst in ALLOWED:
            with self.subTest(src=src, spec=spec, dst=dst):
                self.assertIsNone(web_problem(src, spec, dst))

    def test_refused(self):
        for src, spec, dst in REFUSED:
            if src is SHARED and dst is MODEL:
                continue
            with self.subTest(src=src, spec=spec, dst=dst):
                self.assertTrue(web_problem(src, spec, dst))
                self.assertTrue(web_fix(src, dst))

    def test_shared_imports_feature(self):
        shared = WebPlace("shared", None, "components")
        self.assertIn("a feature", web_problem(shared, "x", f("model")))

    def test_another_feature(self):
        self.assertIn("another feature", web_problem(UC, "x", f("use-cases", "users")))
        self.assertIsNone(web_problem(UC, "x", f("model", "users")))
        self.assertIsNone(web_problem(COMP, "x", f("components", "users")))

    def test_ui_is_free(self):
        self.assertIsNone(web_problem(UI, "react", None))

    def test_entry_other_layers(self):
        self.assertIsNone(web_problem(ENTRY, "x", f("model")))
        self.assertIn("api", web_problem(ENTRY, "x", WebPlace("shared", None, "api")))


class FetchTest(unittest.TestCase):
    def test_fetch(self):
        self.assertIsNone(fetch_problem(API))
        self.assertIsNone(fetch_problem(WebPlace("shared", None, "api")))
        for p in (MODEL, UC, COMP, ENTRY, SHARED):
            with self.subTest(p=p):
                self.assertTrue(fetch_problem(p))


if __name__ == "__main__":
    unittest.main()
