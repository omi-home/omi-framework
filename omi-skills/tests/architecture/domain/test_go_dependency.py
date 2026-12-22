"""go_dependency: the Go layer table, one allowed and one refused case per cell."""
import unittest

import helpers  # noqa: F401

from omi_skills.architecture.domain.go_dependency import go_fix, go_problem
from omi_skills.architecture.domain.go_layout import GoPlace, go_place

DOMAIN = GoPlace("feature", "orders", "domain")
USECASE = GoPlace("feature", "orders", "usecase")
HTTP = GoPlace("feature", "orders", "adapter", "httpapi")
PG = GoPlace("feature", "orders", "adapter", "postgres")
PG_SUB = go_place("internal/orders/adapter/postgres/db/x.go")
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
IO = "move the I/O into an adapter/<technology>/ folder behind a port in usecase/ports.go"
PLAT_CMD_FIX = "move the shared code out of cmd/ into platform/, cmd only wires"
CMD_FIX = "move the shared code out of cmd/ into the feature, cmd only wires"
PLAT_FIX = "pass the value in through a port, or move the pure rule into platform/domain/"
PLAT_FREE = "keep platform free of features: pass the value in from cmd/ or define it in platform"
PLAT_DOM_FIX = "move it into platform/domain/, or keep the feature's type out of platform"
LAYER_FIX = "move the code that needs it into usecase/, or pass it in through a port"
PORT_FIX = "define an interface in usecase/ports.go and implement it in adapter/<technology>/"
ADAPTER_FIX = "share through a port in usecase/ports.go, or wire both adapters in cmd/"
FEATURE_FIX = "go through a port in usecase/ports.go and wire the other feature in cmd/, or share a domain type"

# (src, package, dst, expected fix)
REFUSED = [
    (DOMAIN, "x", USECASE, LAYER_FIX), (DOMAIN, "x", PG, LAYER_FIX), (DOMAIN, "x", PLAT, PLAT_FIX),
    (DOMAIN, "x", CMD, CMD_FIX),
    (DOMAIN, "net/http", None, IO), (DOMAIN, "os/exec", None, IO),
    (DOMAIN, "github.com/jackc/pgx/v5", None, IO),
    (USECASE, "x", HTTP, PORT_FIX), (USECASE, "x", PLAT, PLAT_FIX), (USECASE, "x", O_USECASE, FEATURE_FIX),
    (USECASE, "database/sql", None, IO),
    (PLAT_DOMAIN, "x", PLAT, PLAT_DOM_FIX), (PLAT_DOMAIN, "x", DOMAIN, PLAT_DOM_FIX),
    (HTTP, "x", PG, ADAPTER_FIX), (HTTP, "x", O_USECASE, FEATURE_FIX), (HTTP, "x", O_ADAPTER, FEATURE_FIX),
    (HTTP, "x", CMD, CMD_FIX),
    (PLAT, "x", DOMAIN, PLAT_FREE), (PLAT, "x", USECASE, PLAT_FREE), (PLAT, "x", HTTP, PLAT_FREE),
    (PLAT, "x", CMD, PLAT_CMD_FIX),
]


class GoProblemTest(unittest.TestCase):
    def test_allowed(self):
        for src, pkg, dst in ALLOWED:
            with self.subTest(src=src, pkg=pkg, dst=dst):
                self.assertIsNone(go_problem(src, pkg, dst))

    def test_refused(self):
        for src, pkg, dst, fix in REFUSED:
            with self.subTest(src=src, pkg=pkg, dst=dst):
                self.assertTrue(go_problem(src, pkg, dst))
                self.assertEqual(go_fix(src, dst), fix)


if __name__ == "__main__":
    unittest.main()
