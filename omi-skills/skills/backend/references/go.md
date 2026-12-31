# Go backend

Defaults: Go 1.22+, `net/http` with method and path patterns, `log/slog`, `pgx/v5`,
`sqlc` for queries. Existing project choices win.

## Layout

```
api/
  go.mod
  sqlc.yaml
  cmd/api/main.go                      entry: wiring only, may import everything
  internal/orders/                     one folder per feature
    domain/order.go                    types and pure rules: no I/O, no clock
    usecase/create_order.go            one use case per file
    usecase/create_order_test.go       a test sits beside its source
    usecase/ports.go                   the interfaces the use cases need
    adapter/httpapi/handler.go         HTTP: decode, call the use case, encode; exposes Register
    adapter/postgres/repository.go     implements the ports with the sqlc queries
    adapter/postgres/queries.sql       sqlc input for this feature
    adapter/postgres/db/               sqlc output, generated, do not edit
  internal/platform/config.go          config, database pool, logging: counts as adapter
  internal/platform/database.go
  internal/platform/domain/rules.go    pure rules shared by features
```

An app with `layers` follows its table, not the feature layout in this file; ports stay beside the layer that uses them. Files snake_case, package folders lowercase without `_`. A feature folder holds only
`domain/`, `usecase/` and `adapter/`: a file directly in `internal/<feature>/` or in
`adapter/` is flat and refused. A Go adapter folder is named by its technology
(`httpapi`, `postgres`, `redis`), and a handler cannot reach the database: one
`adapter/<tech>` folder never imports another.

| Layer | May import | Refused |
|---|---|---|
| `domain` | pure standard library, `domain` of any feature, `platform/domain` | `usecase`, `adapter`, `platform`, I/O packages |
| `usecase` | the same, plus its own feature's `usecase` | `adapter`, `platform`, another feature's `usecase`, I/O packages |
| `adapter/<tech>` | its own feature's `domain` and `usecase`, any `domain`, `platform` | another `<tech>` folder of the feature, another feature's `usecase` or `adapter`, `cmd` |
| `platform` | `platform`, any library | any feature |

I/O packages: `net` and everything under it except `net/url`, `net/netip` and `net/mail`,
`os` and `os/*`, `io/ioutil`, `database/sql`, `syscall`, and the drivers `pgx`, `lib/pq`,
`sqlx`, `gorm`, `go-redis`. A test sits beside its source; `main_test.go`, `export_test.go`,
`helpers_test.go`, `fake_*`, `e2e/` and a file with a `//go:build` line before `package` need
no source. `x_internal_test.go` may sit beside `x.go` instead of `x_internal.go`. A file with
Go's `// Code generated ... DO NOT EDIT.` line (sqlc output) is skipped by every rule.

omi-check enforces the folders and the import directions. Run `golangci-lint run ./...`
too (it is in the app's `lint`; `setup` writes `.golangci.yml` and prints the install
command): it parses the code and catches the ordinary errors and the banned libraries.

## Entry and wiring

```go
// cmd/api/main.go
package main

import (
	"context"
	"log/slog"
	"net/http"
	"os"

	"example.com/shop/internal/orders/adapter/httpapi"
	"example.com/shop/internal/orders/adapter/postgres"
	"example.com/shop/internal/orders/usecase"
	"example.com/shop/internal/platform"
)

func main() {
	if err := run(); err != nil {
		slog.Error("stopped", "err", err)
		os.Exit(1)
	}
}

func run() error { // returns instead of os.Exit, so deferred Close calls run
	cfg, err := platform.LoadConfig()
	if err != nil {
		return err
	}
	pool, err := platform.OpenDatabase(context.Background(), cfg.DatabaseURL)
	if err != nil {
		return err
	}
	defer pool.Close()

	mux := http.NewServeMux()
	create := usecase.NewCreateOrder(postgres.NewRepository(pool))
	httpapi.Register(mux, create)
	slog.Info("listening", "addr", cfg.Addr)
	return http.ListenAndServe(cfg.Addr, mux)
}
```

`usecase/ports.go` declares the small interfaces the use cases need (what they need from
the repository), so tests pass a fake. `adapter/postgres` implements them.

Each feature exposes `Register` in `adapter/httpapi/` that adds its routes:

```go
// internal/orders/adapter/httpapi/handler.go
package httpapi

import (
	"net/http"

	"example.com/shop/internal/orders/usecase"
)

func Register(mux *http.ServeMux, create *usecase.CreateOrder) {
	h := &handler{create: create}
	mux.HandleFunc("POST /orders", h.post)
}
```

Read path values with `r.PathValue("id")`.

## Config, errors, logging

- `platform.LoadConfig()` reads `os.Getenv` into a struct; a missing required value is
  an error.
- Wrap errors with `fmt.Errorf("load order %d: %w", id, err)`. A feature declares its
  sentinel errors in `domain` (`var ErrNotFound = errors.New("order not found")`); the handler maps
  them with `errors.Is` to 404/409/422, anything else to 500 with a logged error.
- `slog` with a JSON handler in production; pass `context.Context` as the first argument
  through use case and repository.

## Data access from the database project

`sqlc` reads the database project's table files as its schema; queries stay in the
feature's postgres adapter:

```yaml
# sqlc.yaml
version: "2"
sql:
  - engine: postgresql
    schema: ../database/shop_db/public/tables
    queries: internal/orders/adapter/postgres/queries.sql
    gen:
      go: { package: db, out: internal/orders/adapter/postgres/db, sql_package: pgx/v5 }
```

Add one `sql:` entry per feature. Point `schema` at `tables/` (and `views/` when queries
read views), not at `functions/`: function bodies can confuse the parser. Run
`sqlc generate` after a schema or query change and commit the output (its
`<queries>.sql.go` names are accepted by omi-check). A schema change
itself goes through the `database` skill first.

## Tests

`go test ./...` from the app folder. Tests sit next to the code (`usecase/create_order_test.go`).
Handler tests use `httptest.NewRecorder` or `httptest.NewServer` with the real `mux`;
use case tests use a small fake that satisfies the port in `usecase/ports.go`. Table-driven tests for rules with several cases.
