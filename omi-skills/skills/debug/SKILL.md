---
name: debug
description: >
  Use when something is broken: a bug, a failing test, a build or integration failure,
  unexpected behaviour or a performance problem. Finds the root cause before any fix,
  then fixes it with a reproducing test. Not for: building new features or carrying out
  a plan (use `execute`), reviewing a change for problems (`review`), or a repo-wide
  health check (`audit`).
  Từ khoá: sửa lỗi, gỡ lỗi, bug, lỗi, test fail, test hỏng, build lỗi, không chạy,
  hành vi lạ, chậm, tìm nguyên nhân.
---

# Debug

**Iron law: no fix without root cause investigation first.** A symptom fix is a failure.
Finish each phase before the next; until Phase 1 is done, propose no fix. This holds most when it feels least needed: under
time pressure, when the fix looks obvious, when the bug looks simple, after a fix failed.

## Phase 1: Root cause

1. **Read the error completely:** the whole stack trace, line numbers, paths, codes,
   warnings. It often names the answer.
2. **Reproduce reliably:** exact steps, every time. Not reproducible: gather more data,
   do not guess.
3. **Check recent changes:** diff, recent commits, new dependencies, config, environment.
4. **Several components** (CI → build → deploy, API → service → database): log what
   enters and leaves each boundary, run once, and let the evidence name the failing
   layer before you look inside it. Example in `references/root-cause-tracing.md`.
5. **Trace the bad value backward** up the call stack to where it starts; fix at the
   source, not where it shows. Full technique: `references/root-cause-tracing.md`.

## Phase 2: Pattern

Find similar code that works in the same codebase. If you follow a reference
implementation, read all of it, not a skim. List every difference between working and
broken, however small, and what each depends on (config, environment, assumptions).

## Phase 3: Hypothesis

State one hypothesis: "X is the root cause because Y". Test it with the smallest change,
one variable at a time. Wrong: form a new hypothesis; never stack another fix on top.
Do not know: say "I don't understand X", look further or ask.

## Phase 4: Fix

1. **Failing test first:** the simplest reproduction, automated if possible, a one-off
   script if there is no framework. Follow the test-first rules of `execute`: watch it
   fail for the right reason.
2. **One fix** for the root cause. No "while I'm here" changes, no bundled refactoring.
3. **Verify:** the test passes, the issue is gone, and the project's whole suite passes.
   Read the output before claiming success.
4. **Fix did not work:** stop and count. Fewer than 3 attempts: back to Phase 1 with what
   you learned. **3 or more: question the architecture**, and do not try a fourth fix.
   Signs: each fix exposes new shared state or coupling elsewhere, needs a large
   refactor, or causes symptoms in another place. Ask whether the pattern is sound at
   all, and discuss it with your human partner before any more fixes.

## Stop and go back to Phase 1 when

- you think "quick fix now, investigate later", "just try X", "it's probably X",
  "I'll test it by hand", or "this might work, though I don't fully understand it";
- you change several things before one test run, adapt a pattern you did not read, or
  change a pattern you did read because "mine is different";
- you list fixes before tracing the data flow;
- your human partner says "Is that not happening?", "Will it show us...?",
  "Stop guessing", or "We're stuck?": you assumed instead of checking. "Ultra-think
  this" means question the fundamentals, not just the symptom.

## No root cause found

If the investigation shows the cause is truly environmental, timing or external: write
down what you checked, add handling (retry, timeout, clear error), and add logging for
next time. But most "no root cause" cases are an investigation that stopped too early.

## Supporting techniques

Part of this process; read one when it applies:

- **`references/root-cause-tracing.md`** - trace a bug backward through the call stack; instrument component boundaries
- **`references/defense-in-depth.md`** - add validation at several layers once the root cause is found
- **`references/condition-based-waiting.md`** - replace arbitrary timeouts with condition polling
- **`references/find-polluter.sh`** - bisect which test creates an unwanted file or state (from the project root: `bash "<skill-dir>/references/find-polluter.sh" <path> '<test glob>' ['<test command>']`, default `npm test`, where `<skill-dir>` is this skill's base directory)
