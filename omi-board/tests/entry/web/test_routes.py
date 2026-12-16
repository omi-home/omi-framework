"""omi_board.entry.web.routes: the settings field checks and the route table, called directly."""
import unittest

from omi_board.entry.web import routes
from omi_board.shared.domain.errors import BoardError


class Routes(unittest.TestCase):
    def test_fields_accepts_the_allowed_keys(self):
        # Catches: a valid write body refused for a key outside the checker, or a mistyped value slipping in.
        body = routes._fields({"name": "sub", "kind": "subscription"}, {"kind"}, ("name",))
        self.assertEqual(body, {"name": "sub", "kind": "subscription"})
        with self.assertRaises(BoardError):
            routes._fields({"name": "sub"}, {"kind"}, ("name", "kind"))
        with self.assertRaises(BoardError):
            routes._fields({"name": "sub", "bogus": 1}, {"name"}, ("name",))
        with self.assertRaises(BoardError):
            routes._fields({"name": "a/b"}, set(), ("name",))

    def test_route_table_covers_every_settings_write(self):
        # Catches: a settings route missing or duplicated in _ROUTES.
        self.assertEqual(len(routes._ROUTES), len({(m, p) for m, p, _ in routes._ROUTES}))
        for method, pattern in (("PUT", r"/api/settings/setting/([^/]+)"),
                                ("POST", r"/api/settings/account"),
                                ("PUT", r"/api/settings/account/([^/]+)"),
                                ("DELETE", r"/api/settings/account/([^/]+)"),
                                ("PUT", r"/api/settings/account/([^/]+)/priority"),
                                ("PUT", r"/api/settings/account/([^/]+)/models"),
                                ("POST", r"/api/settings/profile"),
                                ("PUT", r"/api/settings/profile/([^/]+)"),
                                ("PUT", r"/api/settings/profile/([^/]+)/position"),
                                ("DELETE", r"/api/settings/profile/([^/]+)"),
                                ("POST", r"/api/settings/account/([^/]+)/probe"),
                                ("POST", r"/api/settings/account/([^/]+)/fetch-models")):
            self.assertIn((method, pattern), [(m, p) for m, p, _ in routes._ROUTES], (method, pattern))


if __name__ == "__main__":
    unittest.main()
