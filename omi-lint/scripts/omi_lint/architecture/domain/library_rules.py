"""Libraries a layer must not import, shared by the Go, web and TypeScript API rules (pure)."""
from .dependency import JS_IO_MODULES

GO_IO_PACKAGES = (
    "net", "os", "io/ioutil", "database/sql", "syscall",
    "github.com/jackc/pgx", "github.com/lib/pq", "github.com/jmoiron/sqlx",
    "gorm.io/gorm", "github.com/redis/go-redis",
)
GO_PURE_PACKAGES = ("net/url", "net/netip", "net/mail")

WEB_HTTP_CLIENTS = ("axios", "ky", "got")
WEB_UI_LIBRARIES = ("react", "react-dom", "next")
TS_FRAMEWORKS = ("express", "fastify", "hono", "koa")
TS_DATABASE_DRIVERS = (
    "better-sqlite3", "drizzle-orm", "ioredis", "kysely", "mongodb", "mysql2", "pg", "postgres", "@prisma/client",
)
NODE_IO_MODULES = tuple(sorted(JS_IO_MODULES))


def _under(package: str, names) -> bool:
    return any(package == n or package.startswith(n + "/") for n in names)


def is_go_io(package: str) -> bool:
    """True for an I/O package or anything under it, except the pure ones."""
    return _under(package, GO_IO_PACKAGES) and not _under(package, GO_PURE_PACKAGES)


def library_of(specifier: str) -> str:
    """`next/link` -> `next`, `node:fs/promises` -> `fs`, `@scope/x/y` -> `@scope/x`."""
    parts = specifier.removeprefix("node:").split("/")
    if parts[0].startswith("@") and len(parts) > 1:
        return "/".join(parts[:2])
    return parts[0]
