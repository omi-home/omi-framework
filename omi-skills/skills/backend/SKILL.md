---
name: backend
description: >
  Use when writing or organising server-side code in Go, Python, .NET or TypeScript:
  where a feature's files go, the Clean Architecture layers inside the feature (domain,
  use_cases, ports.py, adapters), wiring in the entry point, config, errors, logging,
  data access against the database project, and backend tests. Also adding an endpoint
  or a new backend feature.
  Not for: tables, columns, schema or deploy scripts (use `database`), UI (`ui-design`),
  keeping a change small (`lean`), carrying out a written plan (`execute`), finding a
  bug's cause (`debug`), or creating the app's folders (`setup`).
  Từ khoá: backend, API, endpoint, máy chủ, Go, Python, .NET, C#, TypeScript, tổ chức code,
  tính năng, use_cases, ports, thêm endpoint.
---

# Backend

Code is grouped by feature, with Clean Architecture layers inside each feature. A
feature folder holds everything that feature needs; the entry point only wires features
together. The layout per stack (spec Layout section):

```
<package>/<feature>/
  domain/        rules and data, pure: no I/O, no clock, no subprocess, no db, no network
  use_cases/     one use case per file; uses domain and the feature's ports only
  ports.py       the interfaces (typing.Protocol) the use cases need
  adapters/      the feature's own implementations of its ports (optional)
<package>/shared/
  domain/        rules used by several features
  adapters/      implementations used by several features (board client, docker, git, sqlite, http)
<package>/entry/ command line, web routes, container jobs: parse input, wire adapters
                 into use cases, print
```

An app with `layers` in its settings follows its table, not the feature folders; ports stay beside the layer that uses them. Go `internal/<feature>/{domain,usecase,adapter}` with `cmd/` as entry; .NET
`src/<App>/<Feature>/{Domain,UseCases,Adapters}` with `Api/` as entry; TypeScript
`src/features/<feature>/{domain,use-cases,adapters}` with `ports.ts` and `src/entry/` as entry; React
`src/features/<feature>/{model,use-cases,api,components}` with `app/` as entry.
A script in `scripts/` is only a wrapper of an entry module: no `def`, no `class`.
Tests mirror modules one to one (Python `tests/<feature>/<layer>/test_x.py`, Go
`x_test.go` beside `x.go`, .NET `XTests.cs` in the mirrored test project, TypeScript
`x.test.ts` beside `x.ts`, React `X.test.tsx` beside `X.tsx`).

## 1. Read what applies

Read the `skills` section of `.omi/omi-setting.json`. For each app whose `stack` is `go`, `python`, `dotnet` or `typescript`, open
only that stack's reference: [go](references/go.md), [python](references/python.md),
[dotnet](references/dotnet.md), [typescript](references/typescript.md). No config, or the app's folders are missing: use `setup`
(it writes the config and scaffolds the skeleton). Do not create the top folders by hand.

The project's existing choices (router, ORM, logger, test style) win over the defaults in
the references. Follow what is there; use a default only where nothing is chosen yet.

## 2. Feature anatomy

Inside a feature, code lives only in `domain/`, `use_cases/`, `adapters/` or `ports.py`
(Go: `{domain,usecase,adapter}`, where an adapter folder is named by its
technology, `adapter/httpapi/` or `adapter/postgres/`; .NET: `{Domain,UseCases,Adapters}`). One responsibility
per file; a new responsibility is a new file in its layer.

| Part | Does | Does not |
|---|---|---|
| domain | the feature's rules and data, pure | do I/O: no clock, subprocess, db, network |
| use_cases | one use case per file; orchestrates domain through ports | import adapters or entry, or any I/O module |
| ports.py | the interfaces (typing.Protocol) the use cases need | hold implementations |
| adapters | the feature's own implementations of its ports (optional) | import entry |

- `ports.py` has only the methods its use cases call. A use case receives its ports,
  never builds an adapter. Adding a harness, provider or quota source is a new adapter
  file, never an `if` chain in a use case.
- Small features can have one use case file with no `adapters/`; add the layer when
  there is a second caller or the logic needs its own test, not before.
- One folder per feature, named by the domain noun (`orders`, `users`), never by layer
  (`controllers/`, `services/`, `repositories/`).
- Code used by two or more features goes to `shared` (Go `internal/platform`). One
  user is not shared: keep it in that feature.
- A feature calls another feature only through its `domain` or `ports`, or `shared`;
  never through its `use_cases` or `adapters`.
- The entry point (`entry/`, `cmd/`, `Api/`, `app/`) builds config, logger and database
  pool, wires adapters into use cases and registers its routes. No business logic there.
- No section dividers (`# ---- name`, `// ===== name`, `#region`): a divided file is
  several files.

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

Tests mirror modules one to one: each test file tests one source module, at the
mirrored path (Python `tests/<feature>/<layer>/test_x.py`; Go `x_test.go` beside
`x.go`; .NET `XTests.cs` in the mirrored test project;
TypeScript `x.test.ts` beside `x.ts`; React `X.test.tsx` beside `X.tsx`).
Use-case tests pass fakes for the ports; entry tests go through a real HTTP
test server. Adapter tests run against a real database when the project has one for
tests. Run the stack's test command (reference) and read the output before saying done.
