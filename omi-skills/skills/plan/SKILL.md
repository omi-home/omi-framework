---
name: plan
description: >
  Use when there is an approved design, spec or clear requirements for a multi-step
  task and the implementation plan has not been written yet, before touching code.
  Writes a task-by-task plan with exact files, interfaces, tests and checkboxes.
  Not for: working out what to build when intent is unclear (use `brainstorm`),
  carrying out an existing plan (`execute`), or a one-step change (just do it, with `lean`).
  Từ khoá: lập kế hoạch, kế hoạch triển khai, chia task, viết plan, các bước thực hiện.
---

# Plan

Write the plan for an engineer who has not seen this codebase or spec. They write
idiomatic code once they know the exact interface and test, and choose sensibly where the
plan leaves a choice. What they cannot know is what you decided: files, names and
signatures, the spec's values, the tests that prove each task. Write those down, as
bite-sized tasks. DRY, YAGNI, TDD.

**Save to** `docs/plans/YYYY-MM-DD-<feature-name>.md` (the user's preference wins).

**Scope:** a spec covering several independent subsystems should become one plan per
subsystem, each producing working, testable software on its own. Suggest the split.

## Files first

Before tasks, list each file to create or modify and its one responsibility; this locks
the decomposition. Small focused files, split by feature outside, layers inside
(`domain/`, `use_cases/`, `ports.py`, `adapters/`); one responsibility per file. Every
created path names its layer folder; each created module has its mirrored test as
`Create:`; `(no test: <reason>)` after the module's path is the only way to leave its
test out, and no step puts one module's tests in another module's test file. For every
signature a task changes, generated code included (regenerating a client changes its
methods), grep its callers and list each one that must change as `Modify:`. In an existing codebase follow its patterns; a split of a file you touch
that has grown unwieldy is fine.

For each file a task modifies, list every test that uses it (imports the module, or reads the file when it is not code) as `Test:` in
that task. Write a test the task only runs as `- Test: \`path\` (uses <module>)`, the form `files-check --fix` writes: it does not make tasks wait for each other. A test you judge unaffected by the change goes on the task's Unaffected line instead,
with the reason: `- Unaffected: \`path/to/test.py\` (fixtures only)`. `init` refuses a plan with a
test missing from both.

## Tasks and steps

- **A task** is the smallest unit with its own test cycle that a reviewer could reject
  while approving its neighbour. Fold setup, config, scaffolding and docs into the task
  that needs them. Never split below one testable result: each task costs a gate and maybe a review.
- A task has 1-4 source files (tests and documents do not count) and about 12 rules in
  its Interfaces; above that, split it, or give the reason on a `**Size:** <reason>` line:
  `files-check` warns with both numbers and the line silences it.
- A task that turns out too big gets `### Task 5.1:`, `### Task 5.2:` below it, one level only; the text of Task 5 stays as their common introduction, its Files move to the sub-tasks; what depends on Task 5 waits for all of them; never renumber.
- A task that fixes a feedback report on the board names it in a line `**Fixes:** FB-81, FB-90`, and the report closes when the task is done.
- A medium or high task lists its error and edge cases as a table, input to result; each
  row is a test, and each message is given word for word.
- A task names an existing function or file whose pattern to copy, and the signature of
  each neighbour it calls.
- Before writing Files, grep for every copy and every plugin that uses what the task
  changes: a rule with a copy left behind is the most common fault of a plan.
- A plan with a new interface works in this order: the main session adds the new app to the project's settings file before the first task starts. The first task makes the tokens file, adds `typescript@6` to the app's `devDependencies`, writes the script with `--tokens <file>`: `python3 /opt/omi/engineer/scripts/omi_setup.py lint --root /ws --app <path> --tokens <file>` (in the image of an engineer; `<omi-setup>` of the `setup` skill elsewhere), commits `<app>/scripts/check-tokens.mjs`, and ends only when `node scripts/check-tokens.mjs <source folder> <tokens file>` prints `tokens: ok`. After it is merged, and before the next task starts, the main session runs the same command on its own computer, which adds the check to the settings file: the settings file of an engineer is a copy. A later task that needs a new token lists that file in its Files and changes the tokens file.
- **A step** is one action with a checkable result: write the failing test; run it and
  see it fail; implement the minimal code; run and see it pass; commit (git projects).
- When `.omi/omi-setting.json` has `constraints`, read that file before writing tasks; do not repeat its lines in Global Constraints, compare the plan with it before asking for approval, and ask the user which text to correct on a contradiction. An exception for one plan belongs in the project file.
- **A step is done** when the implementer can write exactly one reasonable thing from it:
  unambiguous, not complete.
  - test step: the test name and assertions as code, with the spec's exact values;
  - code step: the exact signature, its file, and the values the spec pins; a body only
    for an algorithm the signature and tests leave open, or copy the spec fixes;
  - verification step: the command and the output that means it passed. Run steps name only the task's own test files (or test ids), never a whole test folder or
    suite, because the gate runs the configured suites after the engineer; a pytest step on whole files adds `-n 10 --dist worksteal`. One test command per test root: two plugins or packages whose tests share a top-level module name (`helpers`) cannot be collected together;
  - another task's output: point to its Interfaces block, don't repeat its code.
- Risk is what can break, not the size: high when the task touches auth, money, schema or migrations, concurrency, or input from outside; medium for a non-trivial change of behaviour in shared code or across modules; low for the rest. Depends lists the tasks whose output this one consumes; tasks that edit the same file depend on each other; a (uses ...) test counts as edited only when the task's text below Files names it.
- Level is the cheapest engineer that fits: low is mechanical and fully specified; medium is an ordinary task in one module with interfaces given; high crosses modules, concurrency, security or secrets, schema, an open algorithm, or failed once at medium. Level defaults to the Risk; a lower Level needs a reason (every case is listed): `**Level:** low (cherry-pick only)`. `import-plan` refuses a Level below the Risk with no reason in `(...)`.
- A task that removes tests on purpose adds `**Tests:** may drop (<reason>)` on its own line of the task; otherwise the gate refuses a net loss of test definitions or assertion lines.
- A task that deletes comments on purpose adds `**Comments:** may drop (<reason>)` on its own line of the task; otherwise the gate refuses a net loss of comment, docstring or `shortcut:` lines.
- A task whose report needs no checked `Proof:` lines adds `**Proof:** not checked (<reason>)` on its own line of the task; otherwise the gate refuses a `Proof:` line that does not name `a real file and a real test`.
- When Spec is none, the plan gets an `## Acceptance criteria` section: what the finished product does, seen by running it; process rules never go there. quality-control reads it before the Goal. A plan that covers a part of its spec also gets its own `## Acceptance criteria`, the criteria of the spec's list it covers, copied word for word: quality-control reads the plan's list before the spec's. Each one is checkable with this workspace alone: quality-control sees no other project, so give a small sample the check can create instead. A criterion that points to a table or an example names it.
- A plan longer than its code has written the code. Lines that decide nothing ("TBD",
  "handle edge cases", "add validation", "write tests", a type no task defines) are the
  opposite failure.

## Template

Every plan starts with this header; every task follows the task shape.

```markdown
# [Feature Name] Implementation Plan

> **For agentic workers:** Implement this plan task by task with the `execute` skill. Steps use checkbox (`- [ ]`) syntax for tracking: tick each step as it is done.

**Goal:** [One sentence describing what this builds]

**Architecture:** [2-3 sentences about approach]

**Tech Stack:** [Key technologies/libraries]

**Spec:** [path to the spec/design doc this plan implements — the plan
argues from the spec, so the spec travels with it; executors read both]

## Global Constraints

[The spec's project-wide requirements — version floors, dependency limits,
naming and copy rules, platform requirements — one line each, with exact
values copied verbatim from the spec. Every task's requirements implicitly
include this section; when a project `constraints` file is configured, do
not repeat its lines here, include only what this plan adds.]

## Acceptance criteria

[When Spec is none: what the finished product does, seen by running it,
one bullet each; process rules never go there. When the plan covers a part of
its spec: the criteria of the spec's list it covers, copied word for word.]

## Review Focus

[Up to five inputs or failure modes the spec implies but no task's tests
exercise, most likely to bite a user first: one line each, the input or
condition and the behaviour a reasonable person expects. The spec's silence
is not permission to break. Each line gets its test in the owning task.]

---
```

````markdown
### Task N: [Component Name]

**Files:**
- Create: `exact/path/to/file.py`
- Modify: `exact/path/to/existing.py:123-145`
- Test: `tests/exact/path/to/test.py`
- Test: `tests/exact/path/to/run_only_test.py` (uses exact/path/to/existing.py)
- Unaffected: `tests/exact/path/to/other_test.py` (reason it is not affected)

**Depends:** Task 2, Task 3 (or `none`) · **Risk:** low | medium | high · **Level:** low | medium | high
**Design:** `docs/design/<feature>/<screen>.html` (UI tasks only; omit otherwise)

**Interfaces:**
- Consumes: [what this task uses from earlier tasks — exact signatures]
- Produces: [what later tasks rely on — exact function names, parameter
  and return types. Whoever implements a task may see only that task;
  this block is how they learn the names and types neighboring tasks use.]

- [ ] **Step 1: Write the failing test**

```python
def test_specific_behavior():
    result = function(input)
    assert result == expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/path/test.py::test_name -v`
Expected: FAIL with "function not defined"

- [ ] **Step 3: Implement `function(input: InputType) -> ResultType` in `exact/path/to/file.py`**

One line on the approach when the signature and the test leave a choice
(which library call, which data structure); a code block only for an
algorithm they do not determine.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/path/test.py::test_name -v`
Expected: PASS

- [ ] **Step 5: Commit** (if the project uses git)

```bash
git add tests/path/test.py src/path/file.py
git commit -m "feat: add specific feature"
```
````


## Self-review

With the spec in front of you, fix inline (no second review):

1. **Coverage:** every spec requirement points to a task; add a task for any gap.
   When the plan departs from the spec (a path, a name, a value, an acceptance criterion), edit the spec to match and have it approved again; never write a "where the spec says X, read Y" note: quality-control checks the spec's words.
   Each acceptance criterion has a task for every variant it covers (harness, stack, system, role), or is narrowed.
2. **Steps:** each lets the implementer write exactly one reasonable thing; no
   decide-nothing lines, no bodies the signature and tests already fix.
3. **Types:** names and signatures in later tasks match earlier ones (`clearLayers()` in
   Task 3 vs `clearFullLayers()` in Task 7 is a bug).
4. **Review Focus:** up to five uncovered inputs or failure modes, each with its test in
   the owning task. Empty means you checked and found none.
5. **Proportion:** several times longer than the spec, or mostly code blocks: replace
   bodies with signatures, test names and assertions, and check each step is still
   unambiguous.

## Handoff

With omi-squad installed, before asking for approval, run `omi_squad.py review-draft <plan> --repo <repo>` in the background, fix or reject each finding, write the answers file and run it again with `--answers <file>`. Then show the user the plan with what the review found and fixed, what was rejected and why, and each open question. Without omi-squad: run `files-check` and `omi-lint.py plan <plan> --repo <repo>` before asking for approval, and fix every line and warning it prints. In a project that keeps `skills.architecture` false on purpose, tell the user the `architecture rules off` warning instead of fixing it.

"Plan saved to `docs/plans/<filename>.md`. Please review it. Does it capture what you
want?" Wait for approval, then implement it with the `execute` skill.
