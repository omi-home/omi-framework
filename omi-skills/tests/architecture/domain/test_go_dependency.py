"""go_dependency: the Go layer table, one allowed and one refused case per cell."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.go_dependency import go_fix, go_problem
from omi_skills.architecture.domain.go_layout import GoPlace

DOMAIN = GoPlace("feature", "orders", "domain")
USECASE = GoPlace("feature", "orders", "usecase")
HTTP = GoPlace("feature", "orders", "adapter", "httpapi")
PG = GoPlace("feature", "orders", "adapter", "postgres")
PG_SUB = GoPlace("feature", "orders", "adapter", "postgres")
O_DOMAIN = GoPlace("feature", "users", "domain")
O_USECASE = GoPlace("feature", "users", "usecase")
O_ADAPTER = GoPlace("feature", "users", "adapter", "postgres")
PLAT = GoPlace("platform", None, "adapter")
PLAT_DOMAIN = GoPlace("platform", None, "domain")
CMD = GoPlace("entry", None, None)

ALLOWED = [
    (DOMAIN, "x", O_DOMAIN), (DOMAIN, "x", PLAT_DOMAIN), (DOMAIN, "net/url", None), (DOMAIN, "fmt", None),
    (USECASE, "x", DOMAIN), (USECASE, "x", O_DOMAIN), (USECASE, "x", PLAT_DOMAIN), (USECASE, "x", USECASE),
    (USECASE, "github.com/google/uuid", None),
    (HTTP, "x", DOMAIN), (HTTP, "x", USECASE), (HTTP, "x", O_DOMAIN), (HTTP, "x", PLAT), (HTTP, "x", PLAT_DOMAIN),
    (HTTP, "net/http", None), (HTTP, "x", HTTP), (PG, "x", PG_SUB),
    (PLAT, "x", PLAT), (PLAT, "x", PLAT_DOMAIN), (PLAT, "database/sql", None),
    (PLAT_DOMAIN, "x", PLAT_DOMAIN),
    (CMD, "x", PG), (CMD, "x", PLAT),
]
REFUSED = [
    (DOMAIN, "x", USECASE), (DOMAIN, "x", PG), (DOMAIN, "x", PLAT), (DOMAIN, "x", CMD),
    (DOMAIN, "net/http", None), (DOMAIN, "os/exec", None), (DOMAIN, "github.com/jackc/pgx/v5", None),
    (USECASE, "x", HTTP), (USECASE, "x", PLAT), (USECASE, "x", O_USECASE), (USECASE, "database/sql", None),
    (PLAT_DOMAIN, "x", PLAT),
    (HTTP, "x", PG), (HTTP, "x", O_USECASE), (HTTP, "x", O_ADAPTER), (HTTP, "x", CMD),
    (PLAT, "x", DOMAIN), (PLAT, "x", USECASE), (PLAT, "x", HTTP), (PLAT, "x", CMD),
]


class GoProblemTest(unittest.TestCase):
    def test_allowed(self):
        for src, pkg, dst in ALLOWED:
            with self.subTest(src=src, pkg=pkg, dst=dst):
                self.assertIsNone(go_problem(src, pkg, dst))

    def test_refused(self):
        for src, pkg, dst in REFUSED:
            with self.subTest(src=src, pkg=pkg, dst=dst):
                self.assertTrue(go_problem(src, pkg, dst))
                self.assertTrue(go_fix(src, dst))


if __name__ == "__main__":
    unittest.main()
