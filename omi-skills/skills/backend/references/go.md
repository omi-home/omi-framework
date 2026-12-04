# Go backend

Defaults: Go 1.22+, `net/http` with method and path patterns, `log/slog`, `pgx/v5`,
`sqlc` for queries. Existing project choices win.

## Layout

```
api/
  go.mod
  cmd/api/main.go                  entry point: wiring only
  internal/orders/                 one package per feature
    handler.go                     HTTP: decode, validate, call service, encode
    service.go                     business rules
    repository.go                  wraps the sqlc queries for this feature
    model.go                       request, response and domain types
    queries.sql                    sqlc input for this feature
    db/                            sqlc output (generated, do not edit)
    handler_test.go  service_test.go
  internal/platform/               shared: config, database pool, logging, HTTP helpers
    config.go  database.go  httpx.go
  sqlc.yaml
```

Files snake_case, package folders lowercase without `_` (omi-check). Every `.go` file is
under `cmd/<name>/` or `internal/<feature>/` or `internal/platform/`.

## Entry and wiring

```go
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
	orders.Register(mux, orders.NewService(orders.NewRepository(pool)))
	slog.Info("listening", "addr", cfg.Addr)
	return http.ListenAndServe(cfg.Addr, mux)
}
```

`NewService` takes a small interface declared in `service.go` (what the service needs
from the repository), so tests can pass a fake.

Each feature exposes `Register(mux *http.ServeMux, svc *Service)` that adds its routes:
`mux.HandleFunc("GET /orders/{id}", h.get)`; read path values with `r.PathValue("id")`.

## Config, errors, logging

- `platform.LoadConfig()` reads `os.Getenv` into a struct; a missing required value is
  an error.
- Wrap errors with `fmt.Errorf("load order %d: %w", id, err)`. A feature declares its
  sentinel errors (`var ErrNotFound = errors.New("order not found")`); the handler maps
  them with `errors.Is` to 404/409/422, anything else to 500 with a logged error.
- `slog` with a JSON handler in production; pass `context.Context` as the first argument
  through service and repository.

## Data access from the database project

`sqlc` reads the database project's table files as its schema; queries stay in the
feature:

```yaml
# sqlc.yaml
version: "2"
sql:
  - engine: postgresql
    schema: ../database/shop_db/public/tables
    queries: internal/orders/queries.sql
    gen:
      go: { package: db, out: internal/orders/db, sql_package: pgx/v5 }
```

Add one `sql:` entry per feature. Point `schema` at `tables/` (and `views/` when queries
read views), not at `functions/`: function bodies can confuse the parser. Run
`sqlc generate` after a schema or query change and commit the output (its
`<queries>.sql.go` names are accepted by omi-check). A schema change
itself goes through the `database` skill first.

## Tests

`go test ./...` from the app folder. Tests sit next to the code (`service_test.go`).
Handler tests use `httptest.NewRecorder` or `httptest.NewServer` with the real `mux`;
service tests use a small fake that satisfies the repository interface the service
declares. Table-driven tests for rules with several cases.
