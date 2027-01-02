# TypeScript backend

Defaults: TypeScript 5+, Hono on a Cloudflare Worker, `pg` with parameterized SQL,
`node:test` or Vitest. Existing project choices win.

## Layout

```
api/
  package.json
  tsconfig.json
  worker-configuration.d.ts          generated binding types, do not edit
  src/
    features/
      orders/
        domain/
          order.ts                   entities and rules, no I/O
          order.test.ts              a test sits beside its source
        use-cases/
          placeOrder.ts              one file per use case
        adapters/
          orderRepository.ts         SQL for this feature
        ports.ts                     interfaces the use cases need
    shared/
      domain/
      adapters/
        errors.ts                    maps domain errors to HTTP
        database.ts                  connection pool
    entry/
      index.ts                       settings, wiring, start file
      config.ts                      settings from the environment
      http/
        orders.ts                    one route file per feature
```

Every `.ts`, `.tsx`, `.js` or `.jsx` file sits under `src/features/<feature>/`,
`src/shared/` or `src/entry/`, or is a root `*.config.*` or `*.d.ts` (omi-lint).
Folders are kebab-case, files camelCase or kebab-case, and a test sits beside its
source. Only `ports.ts` may sit directly in a feature or shared folder; any other
flat file there is refused.

Inside a feature, `domain` holds pure rules and data: it imports no other layer,
no Node I/O, HTTP client, web framework or database driver, and never calls `fetch(`.
`ports.ts` declares only interfaces over `domain` types; it may import `domain`,
never `use-cases`, `adapters` or `entry`, and no I/O library or `fetch(`.
`use-cases` has one use case per file and imports `domain` and `ports.ts` only:
never `adapters`, `entry`, an I/O module or a `fetch(` call. `adapters` implement
`ports.ts` and may import `domain`, `ports.ts` and `use-cases`, but never `entry/`.
`entry/` wires the parts and may import any layer; `shared/` never imports a
feature. A feature reaches another feature only through its `domain` or `ports.ts`,
or through `shared/`, never through its `use-cases` or `adapters`.

Banned in `domain`, `ports.ts` and `use-cases`: Node I/O such as `node:fs`, HTTP
clients, web frameworks (`express`, `fastify`, `hono`, `koa`) and database drivers
(`pg`, `postgres`, `mysql2`, `mongodb`, `better-sqlite3`, `drizzle-orm`, `kysely`,
`ioredis`, `@prisma/client`). Pure helpers such as `node:crypto` and `zod` are
allowed in `domain`. Adapters and `entry/` may do I/O and call `fetch(`.

## Entry and wiring

`src/entry/` is the only place that builds settings, creates adapters, passes them
into use cases and registers routes. One route file per feature lives in
`src/entry/http/`; it decodes the request, calls a use case and encodes the
response, with no business logic. `use-cases/placeOrder.ts` receives the repository
typed by `ports.ts`, and `adapters/orderRepository.ts` implements it.

Hono on a Cloudflare Worker:

```ts
// src/entry/http/orders.ts
import { Hono } from "hono";
import { placeOrder } from "../../features/orders/use-cases/placeOrder";
import type { OrderRepository } from "../../features/orders/ports";

export function orders(repo: OrderRepository) {
  const app = new Hono();
  app.post("/", async (c) => c.json(await placeOrder(repo)(await c.req.json()), 201));
  return app;
}
```

```ts
// src/entry/index.ts
import { Hono } from "hono";
import { loadConfig } from "./config";
import { orders } from "./http/orders";
import { toHttpError } from "../shared/adapters/errors";
import { PgOrderRepository } from "../features/orders/adapters/orderRepository";

export default {
  fetch(request: Request, env: Env, ctx: ExecutionContext) {
    const config = loadConfig(env);
    const app = new Hono();
    app.onError(toHttpError);
    app.route("/orders", orders(new PgOrderRepository(config.databaseUrl)));
    return app.fetch(request, env, ctx);
  },
};
```

With Express, mount one `Router` per feature from `src/entry/http/<feature>.ts` on
the Express app in `src/entry/index.ts`. With a plain Worker, dispatch paths to
those route modules from `src/entry/index.ts` using the `Request` and `Response`
API and pass the validated bindings in.

## Config, errors, logging

- `entry/config.ts` reads the environment once into one typed settings object and
  checks every required value before routes are registered; a missing value stops
  start-up with a clear message. Features never read the environment. In a Worker,
  validate `env` once and pass the object into the route factory.
- Feature errors are declared in `domain/` (for example `class OrderNotFound extends Error`).
  One handler in `shared/adapters/errors.ts` maps them to HTTP statuses (404, 409,
  422) and sends anything else as 500 with a logged error; routes never catch and
  re-raise generic errors, and no stack trace or SQL error reaches the client.
- Log structured key/value JSON at the edges (request in, error out). Never log
  secrets, tokens, passwords or full personal data.

## Data access from the database project

SQL lives in `adapters/`, with bound parameters (`$1`, `$2` for `pg`), never string
interpolation of user input. When several writes belong together (an order and its
items), run them in one transaction and roll back on error. The database project
owns the schema: do not create tables at start-up in a new project, and go through
the `database` skill before changing it.

## Tests

Run `npm test`, `npx --no-install eslint .` and `npx --no-install tsc --noEmit`
from the app folder. Tests sit beside their source (`placeOrder.test.ts` beside
`placeOrder.ts`). Use-case tests pass a fake repository that satisfies `ports.ts`;
adapter tests run against a real PostgreSQL test database, including transaction
rollback. Route tests go through the real app with a fake adapter.
