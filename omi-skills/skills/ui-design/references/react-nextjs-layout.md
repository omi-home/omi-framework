# React and Next.js layout

Read before creating files in a React (Vite) or Next.js app. omi-check enforces the
folders and names below; `setup` scaffolds the empty skeleton.

## React (Vite)

```
web/
  vite.config.ts
  tsconfig.json
  components.json
  src/main.tsx                           entry
  src/App.tsx                            entry: routes are declared here
  src/features/orders/model/order.ts     types and pure rules
  src/features/orders/use-cases/list-orders.ts   calls api; hooks that load or save (useOrders.ts)
  src/features/orders/api/orders-api.ts  fetch, database or SDK calls
  src/features/orders/components/OrderList.tsx   calls use-cases; UI-only hooks (useMenu.ts)
  src/features/orders/components/OrderList.test.tsx   a test sits beside its source
  src/shared/model/utils.ts              shadcn's utils goes here
  src/shared/api/client.ts
  src/components/ui/button.tsx           shadcn, as the CLI writes it
```

A feature has only the folders it needs. A file directly in `features/<feature>/` or in
`shared/` is flat and refused. Routes (React Router or similar) are declared in
`App.tsx` and point at page components inside `src/features/<feature>/components/`.

## Next.js (App Router)

```
web/
  next.config.ts
  next-env.d.ts
  components.json
  proxy.ts                               (middleware.ts before Next.js 16)
  proxy.test.ts                          a test beside an entry file
  app/layout.tsx                         route files only
  app/page.tsx
  app/orders/page.tsx                    imports OrderList from features, renders it
  app/orders/[id]/page.tsx
  app/orders/loading.tsx
  app/api/orders/route.ts                a route handler, delegates to use-cases
  features/orders/model/order.ts
  features/orders/use-cases/list-orders.ts
  features/orders/use-cases/actions.ts   "use server" actions
  features/orders/api/orders-api.ts      data fetching used by use-cases
  features/orders/components/OrderList.tsx       server component by default
  features/orders/components/OrderFilters.tsx    "use client" at the top: needs state or events
  features/orders/components/OrderList.test.tsx
  shared/model/utils.ts
  components/ui/button.tsx
```

A `src/` folder is fine: then `src/app/`, `src/features/`, `src/shared/`. `app/` holds
only route files (`page`, `layout`, `loading`, `error`, `not-found`, `route`, `template`,
`default`, `global-error`, metadata images, `sitemap`, `robots`, `manifest`); route
segment folders such as `[id]`, `(group)`, `@slot` and `_private` are fine there. Any
other component, hook or helper goes into a feature or `shared/`.

```tsx
// app/orders/page.tsx: thin, only wiring
import { OrderList } from "@/features/orders/components/OrderList";

export default async function OrdersPage() {
  return <OrderList />;
}
```

## Layers

| Layer | Refused |
|---|---|
| `model` | `use-cases`, `api`, `components`, `react`, `react-dom`, `next`, Node I/O modules, HTTP clients |
| `use-cases` | `components`, Node I/O modules, HTTP clients |
| `api` | `components` |
| `components` | `api`, Node I/O modules, HTTP clients |
| entry (`App.tsx`, `main.tsx`, `app/`, `middleware.ts`, `proxy.ts`) | `api`: a page or a route handler goes through `use-cases` |
| `shared` | any feature |

- `components` reach data only through `use-cases`, which call `api`. Server actions live
  in `use-cases/`.
- Another feature's `use-cases` and `api` are refused; its `model` and `components` are allowed.
- HTTP clients: `axios`, `ky`, `got`, and a call of the global `fetch(` outside `api/`.
- The alias in `tsconfig.json` `compilerOptions.paths` is resolved; without one, `@/`
  means `src/` when the app has it, else the app folder.
- A test sits beside its source (`OrderList.test.tsx`, `.spec` too). `components/ui/` is
  exempt from the mirror and flat rules.
- omi-check always checks names and places; flat files, layers and mirrored tests need
  `skills.architecture`. Run `npx --no-install eslint .` too (in the app's `lint`;
  `setup` writes `eslint.omi.mjs` and `eslint.config.mjs` and prints the install
  command): it parses the code and catches ordinary errors.

```ts
// src/features/orders/use-cases/list-orders.ts
import type { Order } from "../model/order";
import { fetchOrders } from "../api/orders-api";

export async function listOrders(): Promise<Order[]> {
  return fetchOrders();
}
```

## Server and client components

- Default to server components; fetch data through `use-cases` and pass plain props
  down.
- Add `"use client"` only to the smallest component that needs state, effects, event
  handlers or browser APIs; keep it a leaf, not the page.
- Mutations go through server actions in the feature's `use-cases/` or through a route
  handler under `app/api/`; both call the feature's `use-cases`, not each other.
- Never import server-only code (database access, secrets) into a client component.

## shadcn/ui

`components/ui/` (or `src/components/ui/`) holds the files the shadcn CLI writes, in
kebab-case (`dropdown-menu.tsx`); do not rename them. `shadcn init` always writes
`lib/utils.ts`: move it to `shared/model/utils.ts` and set `aliases.utils` in
`components.json` to `@/shared/model/utils`; later `shadcn add` runs rewrite `@/lib/utils`
imports to it (checked with shadcn CLI 4.24). Wrap or compose shadcn components inside a
feature or `shared/components/`, rather than editing them in place for one feature.

## Naming

Folders kebab-case. `.tsx` components PascalCase, hooks `useThing`, other `.ts` modules
camelCase or kebab-case. `.test`, `.spec`, `.stories` and `.d` suffixes are fine. One
component per file, file name = component name.
