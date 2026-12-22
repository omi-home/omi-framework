import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.plan_paths import path_finding

NONE = lambda p: False  # noqa: E731


class PathFinding(unittest.TestCase):
    def test_go_flat_file_refused(self):
        problem, fix = path_finding("go", "internal/orders/service.go", NONE)
        self.assertTrue(problem.endswith(": flat"))
        self.assertIn("orders/", fix)

    def test_go_layered_source_accepted(self):
        self.assertIsNone(path_finding("go", "internal/orders/usecase/create_order.go", NONE))

    def test_go_test_needs_source(self):
        rel = "internal/orders/usecase/create_order_test.go"
        problem, _ = path_finding("go", rel, NONE)
        self.assertTrue(problem.endswith(": mirror"))
        self.assertIsNone(path_finding("go", rel, lambda p: p == "internal/orders/usecase/create_order.go"))

    def test_web_flat_refused_for_react_and_next(self):
        for stack in ("react", "nextjs"):
            problem, _ = path_finding(stack, "src/features/orders/OrderList.tsx", NONE)
            self.assertTrue(problem.endswith(": flat"))

    def test_web_test_needs_a_source(self):
        rel = "src/features/orders/components/OrderList.test.tsx"
        problem, _ = path_finding("react", rel, NONE)
        self.assertTrue(problem.endswith(": mirror"))
        self.assertIsNone(path_finding("react", rel, lambda p: p.endswith("OrderList.tsx")))

    def test_other_stack_ignored(self):
        self.assertIsNone(path_finding("python", "x.py", NONE))
