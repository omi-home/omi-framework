# React and Next.js layout

Read before creating files in a React (Vite) or Next.js app. omi-check enforces the
folders and names below; `setup` scaffolds the empty skeleton.

## React (Vite)

```
web/
  vite.config.ts  tsconfig.json  components.json
  src/
    main.tsx  App.tsx  vite-env.d.ts
    features/
      orders/
        OrderList.tsx          component (PascalCase)
        OrderList.test.tsx     test next to it
        useOrders.ts           hook (useThing)
        orders-api.ts          fetch calls for this feature (camelCase or kebab-case)
        types.ts
    shared/                    used by two or more features: utils.ts, layout, api client
    components/ui/             shadcn components, kebab-case as the CLI writes them
```

Routes (React Router or similar) are declared in `App.tsx` or `src/shared/routes.tsx`
and point at page components inside `src/features/<feature>/`.

## Next.js (App Router)

```
web/
  next.config.ts  next-env.d.ts  components.json
  app/                         route files only
    layout.tsx  page.tsx
    orders/
      page.tsx                 imports OrderList from features, renders it
      [id]/page.tsx
      loading.tsx  error.tsx
    api/orders/route.ts        a route handler, delegates to features/orders
  features/
    orders/
      OrderList.tsx            server component by default
      OrderFilters.tsx         "use client" at the top: needs state or events
      actions.ts               "use server" actions for this feature
      orders-api.ts            data fetching used by server components
      OrderList.test.tsx
  shared/
  components/ui/
  middleware.ts
```

A `src/` folder is fine: then `src/app/`, `src/features/`, `src/shared/`. `app/` holds
only route files (`page`, `layout`, `loading`, `error`, `not-found`, `route`, `template`,
`default`, `global-error`, metadata images, `sitemap`, `robots`, `manifest`); route
segment folders such as `[id]`, `(group)`, `@slot` and `_private` are fine there. Any
other component, hook or helper goes into a feature or `shared/`.

```tsx
// app/orders/page.tsx: thin, only wiring
import { OrderList } from "@/features/orders/OrderList";

export default async function OrdersPage() {
  return <OrderList />;
}
```

## Server and client components

- Default to server components; fetch data there (`orders-api.ts`) and pass plain props
  down.
- Add `"use client"` only to the smallest component that needs state, effects, event
  handlers or browser APIs; keep it a leaf, not the page.
- Mutations go through server actions in the feature's `actions.ts` or through a route
  handler under `app/api/`; both call the feature's code, not each other.
- Never import server-only code (database access, secrets) into a client component.

## shadcn/ui

`components/ui/` (or `src/components/ui/`) holds the files the shadcn CLI writes, in
kebab-case (`dropdown-menu.tsx`); do not rename them. `shadcn init` always writes
`lib/utils.ts`: move it to `shared/utils.ts` and set `aliases.utils` in
`components.json` to `@/shared/utils`; later `shadcn add` runs rewrite `@/lib/utils`
imports to it (checked with shadcn CLI 4.24). Wrap or compose shadcn components inside a
feature or `shared/`, rather than editing them in place for one feature.

## Naming

Folders kebab-case. `.tsx` components PascalCase, hooks `useThing`, other `.ts` modules
camelCase or kebab-case. `.test`, `.spec`, `.stories` and `.d` suffixes are fine. One
component per file, file name = component name.
