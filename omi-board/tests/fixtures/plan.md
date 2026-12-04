# Shop Implementation Plan

> **For agentic workers:** Implement this plan task by task with the `execute` skill.

**Goal:** Sell things online.

**Spec:** `docs/specs/shop.md`, section 2.

## Global Constraints

- Keep it small.

---

### Task 1: Alpha

**Depends:** none · **Risk:** low

**Files:**
- Create: `a.py`
- Modify: `b.py`

- [ ] **Step 1: Write the failing test.**

### Task 2: Beta

**Depends:** Task 1 · **Risk:** high (touches money)

**Files:**
- Modify: `b.py`

```markdown
**Depends:** Task 3 · **Risk:** low
- Modify: `not-a-file.py`
```

- [ ] **Step 1: Write the failing test.**

### Task 3: Gamma

**Depends:** none · **Risk:** low
**Design:** `docs/design/orders/list.html`

**Files:**
- Create: `c.py`

- [ ] **Step 1: Write the failing test.**
