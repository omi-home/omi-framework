---
name: backend
description: >
  Use when writing or organising server-side code in Go, Python or .NET: where a
  feature's files go, handler → service → repository inside the feature, wiring in the
  entry point, config, errors, logging, data access against the database project, and
  backend tests. Also adding an endpoint or a new backend feature.
  Not for: tables, columns, schema or deploy scripts (use `database`), UI (`ui-design`),
  keeping a change small (`lean`), carrying out a written plan (`execute`), finding a
  bug's cause (`debug`), or creating the app's folders (`setup`).
  Từ khoá: backend, API, endpoint, máy chủ, Go, Python, .NET, C#, tổ chức code,
  tính năng, handler, service, repository, thêm endpoint.
---

# Backend

Code is grouped by feature. A feature folder holds everything that feature needs: its
handler, service, repository, models and tests. The entry point only wires features
together.

## 1. Read what applies

Read the `skills` section of `.omi/omi-setting.json`. For each app whose `stack` is `go`, `python` or `dotnet`, open
only that stack's reference: [go](references/go.md), [python](references/python.md),
[dotnet](references/dotnet.md). No config, or the app's folders are missing: use `setup`
(it writes the config and scaffolds the skeleton). Do not create the top folders by hand.

The project's existing choices (router, ORM, logger, test style) win over the defaults in
the references. Follow what is there; use a default only where nothing is chosen yet.

## 2. Feature anatomy

| Part | Does | Does not |
|---|---|---|
| handler | parse and validate the request, call the service, map the result and errors to HTTP | hold business rules or SQL |
| service | the business rules of the feature | know about HTTP |
| repository | read and write the feature's tables | decide business rules |
| model | the feature's types (request, response, domain) | live in a shared `models` folder |

Small features can merge service into handler or skip the repository; add the layer when
there is a second caller or the logic needs its own test, not before.

- One folder per feature, named by the domain noun (`orders`, `users`), never by layer
  (`controllers/`, `services/`, `repositories/`).
- Code used by two or more features goes to `shared` (Go `internal/platform`). One
  user is not shared: keep it in that feature.
- A feature calls another feature through its service, never through its repository or
  tables.
- The entry point builds config, logger and database pool, constructs each feature and
  registers its routes. No business logic there.

## 3. The database is a separate project

Schema changes belong to the database project (`database/<db_name>/`, skill `database`).
The backend never creates tables, runs `CREATE`/`ALTER`, or adds migrations in a new
project. Data-access code is generated or written from that project's table files (the
references say how per stack). A backend that already keeps migrations goes on with them;
the `database` skill covers those too.

## 4. Errors, config, logging

- Config comes from environment variables, read once at start-up into one typed struct
  or class; missing required values stop the start-up with a clear message.
- Errors: wrap with context where they happen, map to an HTTP status in one place per
  handler. Never send stack traces or SQL errors to the client.
- Log structured key/values at the edges (request in, error out). Never log secrets,
  tokens, passwords or full personal data.

## 5. Tests

Each feature has tests next to it (Go, .NET) or in the stack's test folder (Python): the
service's rules with the repository faked, and the handler through a real HTTP test
server. Repository tests run against a real database when the project has one for tests.
Run the stack's test command (reference) and read the output before saying done.
