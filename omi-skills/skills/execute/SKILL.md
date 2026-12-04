---
name: execute
description: >
  Use when carrying out a written implementation plan, or implementing a feature or
  bugfix whose design is settled: works task by task with test-first (red, green,
  refactor), ticks the plan's checkboxes, and verifies with real command output before
  calling anything done. Not for: deciding what to build (use `brainstorm`), writing the
  plan (`plan`), finding the cause of a bug or failing test (`debug`), or reviewing
  finished work (`review`).
  Từ khoá: thực thi kế hoạch, triển khai, làm theo plan, code tính năng, TDD,
  viết test trước, kiểm chứng trước khi báo xong.
---

# Execute

Execute the plan yourself, task by task, in this session.

**Core principle:** The plan already did the thinking. Execute it exactly,
prove each step with a test you watched fail and then pass, and leave a
record (the plan's checkboxes) that survives your own forgetting.

**Narration:** between tool calls, narrate at most one short line — the
checkboxes and the tool results carry the record.

**Continuous execution:** Do not pause to ask "should I continue?" between
tasks unless your human partner asked for check-ins. Report progress
briefly after each task and keep going.

**Rulings, not stalls.** Conflicts, ambiguities, plan defects — decide them.
The spec is the binding authority, the plan is its argument, and your
judgment settles what neither answers. Record every decision in the plan,
under the task, as `Ruling: <what you decided> — <why> — <what it costs if
wrong>`, and keep going. Deviating from the plan without a recorded ruling
is a decision made in secret.

Four things stop you, and only these: an irreversible or destructive
operation; a security-sensitive action; a side effect outside the project
that norms say you ask about first (a merge, a push to a shared branch, a
publish, a deploy); and a plan so broken that every path forward is a
guess. For those, stop and ask.

## Setup

Conversation memory does not survive compaction. An executor that loses its
place re-implements finished tasks. The plan's checkboxes are the record:
tick each step (`- [x]`) as soon as it is verified, in the same edit cycle
as the work.

- Read the plan once; note its context and Global Constraints. If the plan
  names a Spec, read that too: the spec is the authority the plan argues
  from, and conflicts inside the plan resolve against it.
- Resuming? Steps already ticked are DONE — do not redo them; continue at
  the first unticked step. Trust the checkboxes (and the files on disk, or
  `git log` if the project uses git) over your recollection.
- Before Task 1, scan the Interfaces blocks: for every task that consumes
  what an earlier task produces, check the two agree. Rule on each conflict
  with the spec as the binding authority and record the ruling.
- Never start on a main/master branch of a shared repo without your human
  partner's consent. Git is optional: if the project has none, skip every
  commit step.

## The Task Loop

Everything you print, and every tool result, stays resident in your
context. Redirect long test output to a file and read its tail.

### 1. Take the task

Re-read the task's own text before starting it, even if you remember it:
what you remember is a summary, the plan has the exact values, signatures,
and test cases.

### 2. Work the steps — test first

Follow the steps in order under the TDD rules below. A test step's code is
written first and run first. Watching it fail is a step, not a formality —
a test that passes before the implementation exists is a finding about the
test.

Every step that runs a command has an expected result. Run the command,
read its output, and compare. Three outcomes:

- **Matches.** Tick the step; next step.
- **The code is wrong.** Switch to the `debug` skill. Find the cause; never
  patch the symptom to make the output match.
- **The plan is wrong** — a step contradicts the spec, an interface from an
  earlier task doesn't match, a command that cannot work. Rule on the
  smallest change that satisfies the spec, record the ruling, and continue.

Commit as the plan's commit steps say, if the project uses git.

### 3. The completion contract

Before ticking a task's last step, all of the following are true, with
evidence in this session — not inferred from the diff looking right:

- Every test the task names exists and ran in this task, and you read the
  output.
- The final test run for the task passed, and you ran the project's whole
  suite, not only your file.
- Every expected result in the task was compared against real output.
- Every deviation from the task has a `Ruling:` line.

If any item is missing, the task is not complete: finish it.

## TDD Rules

```
NO PRODUCTION CODE WITHOUT A FAILING TEST FIRST
```

Applies to new features, bug fixes, refactoring, behaviour changes.
Exceptions only with your human partner's agreement: throwaway prototypes,
generated code, configuration files.

Wrote code before the test? Delete it and start over from the test. Don't
keep it as "reference" or "adapt" it — that is testing after.

**RED — write one failing test.** One behaviour, a clear name, real code
(mocks only when unavoidable).

**Verify RED — mandatory.** Run it. Confirm it *fails* (not errors), the
message is the expected one, and it fails because the feature is missing,
not because of a typo. Passes already? You're testing existing behaviour:
fix the test.

**GREEN — minimal code.** The simplest code that passes. No extra options,
no refactoring other code, no "improvements" beyond the test.

**Verify GREEN — mandatory.** The test passes, other tests still pass,
output is clean (no errors, warnings). Test fails? Fix code, not the test.
"Other tests" means the project's suite (bare `pytest`, `npm test`,
`go test ./...`, `dotnet test` — whatever the repo uses), even when the task
named one file. Any failure that run shows — including one you didn't
cause — goes in your report by name.

**REFACTOR — after green only.** Remove duplication, improve names,
extract helpers. Stay green. No new behaviour.

**Bug fix:** first write the test that reproduces the bug and watch it fail;
the test proves the fix and prevents regression. Never fix a bug without
one.

When writing or changing any test, read
[references/testing.md](references/testing.md): name the break each test
catches, assert on real behaviour not mocks, keep test-only code out of
production, understand a dependency before mocking it.

| Excuse | Reality |
|--------|---------|
| "Too simple to test" | Simple code breaks. The test takes 30 seconds. |
| "I'll test after" | Tests written after pass immediately, which proves nothing. |
| "Already manually tested" | Ad-hoc, unrecorded, not re-runnable. |
| "Deleting X hours is wasteful" | Sunk cost. Code you can't trust is the waste. |
| "Need to explore first" | Fine. Throw the exploration away, then start with a test. |
| "Test is hard to write" | Hard to test = hard to use. Simplify the design. |
| "Existing code has no tests" | You're changing it. Add tests for what you touch. |

| Problem | Solution |
|---------|----------|
| Don't know how to test | Write the wished-for API. Write the assertion first. |
| Test too complicated | Design too complicated. Simplify the interface. |
| Must mock everything | Code too coupled. Inject the dependency. |
| Setup huge | Extract helpers. Still complex? Simplify the design. |

## Verification Before Any Claim

```
NO COMPLETION CLAIMS WITHOUT FRESH VERIFICATION EVIDENCE
```

Before saying "done", "fixed", "passing", ticking a task, committing, or
moving to the next task:

1. **Identify** the command that proves the claim.
2. **Run** it, fresh and complete.
3. **Read** the full output: exit code, failure count.
4. **Verify** the output confirms the claim. If not, state the actual
   status with the evidence.
5. **Only then** make the claim, quoting the evidence.

In a project with `.omi-skills.json`, "the verify command" includes omi-check
(the exact command is in the always-on conventions loaded at session start).

| Claim | Requires | Not sufficient |
|-------|----------|----------------|
| Tests pass | Test output: 0 failures | A previous run, "should pass" |
| Linter clean | Linter output: 0 errors | Partial check |
| Build succeeds | Build command: exit 0 | Linter passing |
| Bug fixed | Original symptom re-tested: passes | Code changed |
| Regression test works | Red → green observed | Test passes once |
| Delegated work done | Diff shows the changes | The worker says "success" |
| Requirements met | Line-by-line checklist against the plan | Tests passing |

Red flags — stop and verify: "should", "probably", "seems to"; satisfaction
before evidence ("Great!", "Done!"); trusting a report you didn't check;
"just this once"; wanting to be finished.

## Finish

After the last task:

1. Run the project's full test/verify command once more and read it.
2. Re-read the plan and spec as a checklist; report any gap.
3. Your final message lists every `Ruling:` you made, in order, each with
   what it costs if wrong — these are decisions you took on your human
   partner's behalf.
4. Suggest a review of the whole change with the `review` skill (ideally in
   a fresh session, since the author has the author's blind spots).

## Common Rationalizations

| Excuse | Reality |
|--------|---------|
| "I remember what Task N says" | You remember a summary. Re-read the task. |
| "The plan's code is right, skip watching the test fail" | A test you never saw fail proves nothing. |
| "I'll run the full suite at the end instead" | Per-step runs show which step broke it. |
| "The plan is wrong here, I'll just do the right thing" | Do it and record the ruling. |
| "I'll tick the boxes after a few tasks" | Compaction does not wait. Tick as you go. |
| "Tests should pass, the change was trivial" | "Should" is not evidence. Run it. |
