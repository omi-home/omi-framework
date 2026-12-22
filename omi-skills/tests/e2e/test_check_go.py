"""omi-check on Go projects, end to end."""
import tempfile
import unittest

from helpers import make_project, run_main

MOD = "example.com/shop"
FILES = {
    "api/go.mod": f"module {MOD}\n",
    "api/cmd/api/main.go": f'package main\nimport "{MOD}/internal/orders/adapter/httpapi"\n',
    "api/internal/orders/domain/order.go": "package domain\n",
    "api/internal/orders/usecase/create_order.go": f'package usecase\nimport "{MOD}/internal/orders/domain"\n',
    "api/internal/orders/adapter/httpapi/handler.go": f'package httpapi\nimport "{MOD}/internal/orders/usecase"\n',
}


class CheckGoE2E(unittest.TestCase):
    def project(self, files, architecture=True):
        tmp = tempfile.mkdtemp()
        return make_project(tmp, {"apps": [{"path": "api", "stack": "go"}], "architecture": architecture}, files)

    def test_clean_project_is_ok(self):
        root = self.project(FILES)
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0, out)
        self.assertIn("omi-check: OK", out)

    def test_flawed_project_exits_1(self):
        root = self.project({**FILES, "api/internal/orders/domain/order.go": 'package domain\nimport "net/http"\n'})
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 1)
        self.assertIn("api/internal/orders/domain/order.go:2: [layers]", out)

    def test_architecture_off_prints_ok(self):
        root = self.project({**FILES, "api/internal/orders/domain/order.go": 'package domain\nimport "net/http"\n'},
                            architecture=False)
        code, out = run_main(["--root", str(root)])
        self.assertEqual(code, 0)
        self.assertIn("omi-check: OK", out)


if __name__ == "__main__":
    unittest.main()
