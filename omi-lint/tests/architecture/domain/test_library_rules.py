"""library_rules: I/O packages and library names."""
import unittest

import helpers  # noqa: F401

from omi_lint.architecture.domain import dependency, library_rules as lr


class GoIoTest(unittest.TestCase):
    def test_io(self):
        for p in ("net", "net/http", "net/smtp", "os", "os/exec", "io/ioutil", "database/sql", "syscall",
                  "github.com/jackc/pgx/v5", "github.com/jackc/pgx/v5/pgxpool", "github.com/lib/pq",
                  "github.com/jmoiron/sqlx", "gorm.io/gorm", "github.com/redis/go-redis/v9"):
            with self.subTest(p):
                self.assertTrue(lr.is_go_io(p))

    def test_not_io(self):
        for p in ("net/url", "net/netip", "net/mail", "net/mail/sub", "fmt", "errors",
                  "io", "osx", "github.com/google/uuid", "time"):
            with self.subTest(p):
                self.assertFalse(lr.is_go_io(p))


class LibraryOfTest(unittest.TestCase):
    def test_names(self):
        for spec, want in (("next/link", "next"), ("node:fs/promises", "fs"), ("@scope/x/y", "@scope/x"),
                           ("react", "react"), ("@scope/x", "@scope/x")):
            with self.subTest(spec):
                self.assertEqual(lr.library_of(spec), want)

    def test_constants(self):
        self.assertEqual(set(lr.NODE_IO_MODULES), set(dependency.JS_IO_MODULES))
        self.assertEqual(lr.WEB_HTTP_CLIENTS, ("axios", "ky", "got"))
        self.assertEqual(lr.WEB_UI_LIBRARIES, ("react", "react-dom", "next"))
        self.assertEqual(lr.TS_FRAMEWORKS, ("express", "fastify", "hono", "koa"))
        self.assertEqual(lr.TS_DATABASE_DRIVERS, ("better-sqlite3", "drizzle-orm", "ioredis", "kysely", "mongodb",
                                                  "mysql2", "pg", "postgres", "@prisma/client"))


if __name__ == "__main__":
    unittest.main()
