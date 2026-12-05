# Shop Plan

> **For agentic workers:** Implement this plan task by task with the `execute` skill.

**Goal:** Orders and users screens.

**Spec:** `docs/specs/shop.md`

## Global Constraints

- Go 1.25; no new dependency.
- Copy is English.

## Review Focus

1. Empty list shows the empty state.

---

### Task 1: Orders list

**Depends:** none · **Risk:** low
**Design:** `docs/design/orders/list.html`

**Files:**
- Create: `web/orders.go`
- Modify: `web/routes.go`

**Interfaces:**
- Produces: `func OrdersList(w http.ResponseWriter, r *http.Request)`

- [ ] **Step 1: Write the failing test.**

### Task 2: Users list

**Depends:** none · **Risk:** low
**Design:** `docs/design/users/list.html`

**Files:**
- Create: `web/users.go`

- [ ] **Step 1: Write the failing test.**
