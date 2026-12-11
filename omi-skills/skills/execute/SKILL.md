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

Execute the plan yourself, task by task, in this session. The plan did the thinking:
follow it exactly, prove each step with a test you watched fail then pass, and keep the
record in the plan's checkboxes, which survive your own forgetting.

- **Narrate** at most one short line between tool calls.
- **Keep going** between tasks; report progress briefly after each. Pause to ask only if
  your human partner asked for check-ins.
- **Rule, don't stall.** Decide conflicts, ambiguities and plan defects yourself: the
  spec is the authority, the plan argues from it, your judgment settles the rest. Record
  each decision under its task as `Ruling: <what you decided> — <why> — <what it costs if
  wrong>`. A deviation without a ruling is a decision made in secret.
- **Stop and ask only for:** an irreversible or destructive operation; a
  security-sensitive action; a side effect outside the project that norms say to ask
  about (merge, push to a shared branch, publish, deploy); a plan so broken that every
  path is a guess.

## Setup

- Read the plan once: its context, Global Constraints, and the Spec it names (conflicts
  resolve against the spec).
- **Resuming:** ticked steps are done; start at the first unticked one. Trust the
  checkboxes, the files on disk and `git log` over your memory: compaction erases it.
- Before Task 1, check every Interfaces block against the tasks that consume it; rule on
  each mismatch.
- Never start on main/master of a shared repo without consent. No git: skip commit steps.

## The task loop

Long output stays in your context: redirect it to a file and read the tail.

1. **Re-read the task's text** before starting it; your memory is a summary, the plan has
   the exact values, signatures and test cases.
2. **Work the steps in order, test first** (TDD below). Never add a second responsibility
   to a file; split first if a step needs it. Every command has an expected result:
   run it, read it, compare.
   - **Matches:** tick the step (`- [x]`) in the same edit cycle as the work.
   - **Code is wrong:** switch to `debug`; never patch the symptom to match the output.
   - **Plan is wrong** (contradicts the spec, mismatched interface, a command that cannot
     work): make the smallest change that satisfies the spec, record the ruling, go on.
   Commit where the plan says, if the project uses git.
3. **Completion contract**, all true with evidence from this session before the task's
   last tick: every named test exists and ran, and you read the output; the final run
   passed, including the project's whole suite; every expected result was compared with
   real output; every deviation has a `Ruling:` line.

## TDD

**No production code without a failing test first:** features, bug fixes, refactoring,
behaviour changes. Exceptions only with your human partner's agreement (throwaway
prototype, generated code, config). Code written before its test: delete it and start
from the test; don't keep it as "reference".

1. **Red:** one test, one behaviour, a clear name, real code (mocks only when unavoidable).
2. **Verify red (mandatory):** it *fails* (not errors) with the expected message, because
   the feature is missing. Passes already: it tests existing behaviour; fix the test.
3. **Green:** the simplest code that passes. No extra options, no other refactoring.
4. **Verify green (mandatory):** it passes, the project's whole suite passes (`pytest -n 10`,
   `npm test`, `go test ./...`, `dotnet test`, whatever the repo uses), output is clean.
   Fails: fix the code, not the test. Report any failure by name, even one you didn't cause.
5. **Refactor** only when green: duplication, names, helpers. Stay green, no new behaviour.

**Bug fix:** the test reproducing the bug comes first and must fail. Never fix without one.

**Independent tests:** each test has its own temp dir, database, port and env, passes in any order and alongside others, and never waits with `sleep`. Anything that must run alone is marked as the stack allows (see setup's parallel table in `setup/references/config.md`).

When writing or changing a test, read [references/testing.md](references/testing.md):
name the break each test catches, assert real behaviour not mocks, keep test-only code out
of production, understand a dependency before mocking it.

Hard to test means the design is too complicated: write the wished-for API and the
assertion first; must mock everything → inject the dependency; huge setup → simplify.
"Too simple to test", "I'll test after", "already tested by hand", "existing code has no
tests" are not exceptions. Need to explore first? Fine: throw the exploration away, then
start from a test.

## Verify before any claim

**No "done", "fixed" or "passing", no tick, commit or next task, without fresh evidence:**
find the command that proves the claim, run it fresh and complete, read the exit code and
failure count, and only then claim, quoting the evidence. Otherwise state the real status.

In a project with `.omi/omi-setting.json` (section `skills`), verifying includes omi-check (the command is in the
always-on conventions).

| Claim | Requires | Not enough |
|-------|----------|------------|
| Tests pass | test output, 0 failures | an earlier run, "should pass" |
| Linter clean | linter output, 0 errors | a partial check |
| Build succeeds | build exit 0 | linter passing |
| Bug fixed | the original symptom re-tested | code changed |
| Regression test works | red → green observed | passes once |
| Delegated work done | the diff shows it | the worker says "success" |
| Requirements met | line-by-line check against the plan | tests passing |

Red flags: "should", "probably", "seems to"; "Done!" before evidence; trusting a report
you didn't check; "just this once".

## Finish

1. Run the full test/verify command once more and read it.
2. Re-read the plan and spec as a checklist; report any gap.
3. In your final message, list every `Ruling:` in order, each with its cost if wrong: decisions you took for
   your human partner.
4. Suggest a `review` of the whole change, ideally in a fresh session.
