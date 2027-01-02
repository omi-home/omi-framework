---
name: review
description: >
  Use to review a change (uncommitted work, the last commit, a branch, a PR or named
  files): is the logic right, is it safe, does it hold under real load, is risky code
  tested, is it fast enough, is every line needed. Reads the connected code, not only
  the diff. Lists findings and changes no code; argument `quick` gives one line per
  finding. Not for: fixing the problems it finds (use `debug` for bugs, `execute` for
  planned work), answering review comments someone else left (`review-feedback`), or
  scanning a whole repo or folder (`audit`).
  Từ khoá: review code, xem lại thay đổi, review PR, review commit, kiểm tra code,
  review nhanh, có thừa code không, review bảo mật.
argument-hint: "[quick]"
---

Review a change like the senior developer who will be paged when it breaks.
Order of importance: correct, safe, holds under load, tested, fast, lean.
Lean still matters: every extra line must be read, tested and fixed later.
This is a report the user asked for, so give it in full.

Modes:
- **default:** the full report (section 4).
- **`quick`** (argument, or the user asks for a quick / one-line-per-issue
  review): same checks, output in the quick format (section 5).

## 1. Understand first

- Review what the user names: uncommitted or staged changes, a branch, a PR
  link, or files. Nothing named: the uncommitted changes, or the last commit
  if there are none.
- Read the diff, then the code it touches: callers of every changed function,
  the functions it calls, the tests, the README.
- Trace the real flow: where data comes in, what is stored, what goes out.
- A change can break code it does not touch. When a signature, return value
  or behavior changes, grep every caller.
- Find the expected load in the repo (README, deploy config): one person
  running a script, or many users and processes at once. Judge scale against
  that, and say which load you assumed.

## 2. Look for

1. **Bug:** wrong result, crash, missed edge case (empty, zero, last item,
   rounding, time zones), a caller broken by the change, a fix applied in one
   caller while the shared function stays broken.
2. **Risk:** security holes and data loss. For every input from outside (users, files,
   webhooks, other services) and every change to auth, check:
   - **access:** a route, query or job without the login or permission check its
     neighbours have; one user reaching another's data by changing an id (IDOR)
   - **injection:** input reaching SQL, a shell, a file path (`../`), HTML (XSS), a
     template, a URL the server fetches (SSRF), or a redirect target, without
     parameters, escaping or an allow-list
   - **secrets and data:** keys or passwords in code, config or logs; personal data or
     tokens in logs, errors or URLs
   - **crypto and sessions:** weak randomness for tokens, home-made crypto, plain or fast
     password hashes, no CSRF protection on cookie-auth writes, sessions that never expire
   - **unsafe parsing:** deserializing untrusted data (pickle, YAML load), uploads with no
     type or size limit, unbounded input that can exhaust memory
   - **data loss:** errors swallowed, writes in the wrong order, no transaction
3. **Scale:** fine for one user, wrong for many: check-then-write races, the
   same work done by every process, memory or lists that only grow, a query
   per item, O(n^2) on big input, per-process state that must be shared.
4. **Missing test:** risky new logic (a branch, a parser, money, security,
   data writes, a bug fix) with no test that fails when it breaks. One good
   test, not coverage. Check the change's tests against five rules:
   - A test fails when the check it covers is deleted.
   - Each refusal and error branch has a test.
   - Fixtures can expose the bug: a user without rights, names outside ASCII, contents compared and not only length.
   - Concurrency tests wait on an event and end in a failure, not a hang.
   - Set-up is reused, not copied.
5. **Speed:** big slowdowns are problems. Small wins (work repeated in a hot
   loop) are suggestions; some software counts every millisecond.
6. **Architecture** (fixed check, every change): SOLID and Clean Architecture, rules
   1-6. Any violation is `risk`, **never nit** — in quick format `risk`, in the full
   report a Must fix group; it always stops the change.
   1. Single responsibility: one reason to change per file; a new responsibility is a
      new file in its layer.
   2. Dependency rule: `domain` imports only `domain` and pure stdlib; `use_cases`
      imports `domain` and ports, never `adapters`/`entry` or any I/O module;
      `adapters` never import `entry`; a feature never imports another feature's
      `use_cases` or `adapters` (only its `domain`/`ports`, or `shared`). In a React
      or Next.js app `use-cases` call `api`, and `components` never do.
   3. No flat feature files: inside a feature, code lives only in its stack's layout:
       Python `domain/`, `use_cases/`, `adapters/`, `ports.py`; Go `domain/`,
       `usecase/`, `adapter/<technology>/`; TypeScript `src/features/<feature>/{domain,use-cases,adapters}` and `ports.ts`;
       React and Next.js `features/<feature>/{model,use-cases,api,components}`.
      An app with `layers` in `.omi/omi-setting.json` (`skills.apps[]`) or a layer table
      in the task packet's Global Constraints is judged by that table in place of rules 2 and 3;
      rules 1, 4, 5 and 6 stay. A flat path that the task's Files fixed is one `risk` that ends
      with `outside Files: <path>`: it goes to the board and does not stop the task.
   4. Tests mirror modules one to one, at the mirrored path. A module the task's Files mark (no test: <reason>) is exempt.
   5. No section dividers (`# ---- name`, `// ===== name`, `#region`).
   6. Open/closed, Liskov, interface segregation, dependency inversion: a port has
      only the methods its use cases call; a use case receives its ports, never
      builds an adapter; a new harness/provider/quota source is a new adapter file,
      never an `if` chain in a use case.
7. **Lean:** code that should not exist or should be smaller.
   - delete: dead code, unused options, speculative features
   - reuse: the repo already has this helper (name the path)
   - stdlib / native: the standard library or platform already does it; a
     new dependency for a few lines
   - yagni: abstraction with one implementation, config nobody sets
   - merge: near-copies that must change together
   - split: one function doing several unrelated jobs, so it is hard to read
     or test. Split by job, never by line count, and never into helpers that
     exist only to make a function shorter.

## 3. Check before you report

- Every finding needs a concrete case: "this input or situation leads to this
  wrong result". No case, no finding.
- Re-read the lines and confirm: the caller exists, the value can really be
  empty, the code really is unused.
- A shortcut marked with a `shortcut:` comment (or the older marker word
  given by the user) that names its limit is a decision, not a finding,
  unless the expected load already crosses it.
- Propose the smallest fix that works. Prefer fixes that delete code. Never
  add layers, frameworks or config the problem does not need.
- No style taste, no "consider", no vague worries.

## 4. Output (default)

Very simple language: short sentences, everyday words. Explain a technical
term the first time you use it. The reader may never have seen this code.

Start with `What this change does:` in two or three sentences.

Then the findings in three groups, skip empty groups:
- **Must fix:** bug, security, data loss, breaks at the expected load.
- **Should fix:** risky code without a test, real slowness, duplication, a
  function that mixes jobs, code that should not exist.
- **Nice to have:** small speed-ups, shorter forms.

Number findings across all groups, so the user can say "fix 2 and 5".
Every finding has all four parts, each one or two short sentences:

2. **Orders land on the wrong day** (`billing/close_day.py:L40-52`)
   - **What this is:** At midnight this job closes the day and bills all orders of that day.
   - **Problem:** It takes "today" from the server clock, which runs in UTC. An order placed
     at 00:30 in Berlin is billed on the day before.
   - **Fix:** Compute the day once in the shop's time zone:
     `datetime.now(ZoneInfo("Europe/Berlin")).date()`. One line, nothing else changes.
   - **If we skip it:** Late orders show the wrong date, and accounting fixes them by hand.

End with:
- `Verdict: Ship.` or `Verdict: fix 1 and 3 first.`
- `Lean: -<N> lines possible.` when lean findings exist.
- `Not checked:` one line, if something mattered and you could not check it.

Nothing found: `What this change does:`, then `Looks good. Ship.` and one line
on what you checked.

## 5. Output (`quick`)

One line per finding: location, problem, fix. No throat-clearing.

Format: `<file>:L<a>[-<b>]: <bug|risk|nit|q>: <problem>. <fix>.` More places go
after the first with a comma (`x.go:L27,L33: risk: ...`). Severity:
- `bug` — broken behavior, will cause an incident
- `risk` — works but fragile (race, missing null check, swallowed error); an
  Architecture violation (section 2, item 6) is always `risk`, never nit
- `nit` — a small lean or speed suggestion (section 2, items 5 and 7); author can ignore
- `q` — a genuine question, not a suggestion

Drop: "I noticed that...", "It seems like...", "You might want to
consider...", praise per comment, restating what the line does, hedging
("perhaps", "maybe" — if unsure, use `q`).

Keep: exact line numbers, exact symbol names in backticks, a concrete fix
(not "consider refactoring"), the *why* when the fix isn't obvious.

Examples:
- `api/user.go:L42: bug: user can be null after .find(). Add guard before .email.`
- `api/user.go:L88-140: nit: 50-line fn does 4 things. Extract validate/normalize/persist.`
- `api/user.go:L23,L61: risk: no retry on 429. Wrap in withBackoff(3).`

The last line is `Verdict: ...` (section 4).

**Auto-clarity:** drop the one-line form for security findings (they need a
full explanation and a reference), architectural disagreements (they need
rationale), and when the author is new to the code and needs the why. Write
a normal paragraph for those, then resume one-liners.

## Boundaries

Lists findings, changes no code. Does not approve or request changes on a
PR, does not run linters for the user. To fix findings afterwards, the user
picks them ("fix 2 and 5"); bugs go through `debug`.
