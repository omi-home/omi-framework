---
name: audit
description: >
  Use for a quality audit of a whole repo or a named folder: bugs, security holes, what
  breaks under real load, risky code without tests, slow paths, and what to delete,
  merge or split; ranked, each finding explained plainly. Argument `debt` instead lists
  every `shortcut:` comment as a technical-debt ledger. One-shot report, changes nothing.
  Not for: reviewing one change, commit, branch or PR (use `review`), or fixing what it
  finds (`debug`, `execute`).
  Từ khoá: audit, rà soát toàn bộ repo, kiểm tra cả dự án, tìm code thừa, xoá được gì,
  nợ kỹ thuật, liệt kê shortcut, rà soát bảo mật.
argument-hint: "[debt] [folder]"
---

Two modes:
- **default:** audit the repo or folder (sections 1–4).
- **`debt`** (argument, or the user asks to list deferred shortcuts / tech
  debt markers): build the shortcut ledger (section 5) and nothing else.

Audit the whole repo like the senior developer who just inherited it and
will be paged when it breaks. Order of importance: correct, safe, holds under
load, tested, fast, lean. Lean still matters: every extra line must be read,
tested and fixed later. This is a report the user asked for, so give it in full.

## 1. Map first

- Audit what the user names: a folder, a package, or the whole repo.
  Nothing named: the whole repo.
- Read the README, the deploy and build config, the dependency list, the
  entry points (main, routes, handlers, jobs, CLI commands) and the tests.
- Find the expected load: one person running a script, or many users and
  processes at once. Judge scale against that, and say which load you assumed.
- Trace the main flows end to end: where data comes in, what is stored,
  what goes out. Read those paths fully: input from users, money, auth,
  data writes, background jobs, anything shared between processes.
- Big repo: go deep where a mistake costs the most, not file by file. Say
  which parts you did not read.

## 2. Look for

1. **Bug:** wrong result, crash, missed edge case (empty, zero, last item,
   rounding, time zones), callers that disagree with what a function returns,
   the same rule applied differently in two places.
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
4. **Missing test:** risky logic (a branch, a parser, money, security, data
   writes) with no test that fails when it breaks. One good test, not coverage.
5. **Speed:** big slowdowns are problems. Small wins (work repeated in a hot
   loop) are suggestions; some software counts every millisecond.
6. **Architecture:** files with several responsibilities (one reason to change per
   file is the rule). List each such file and propose the split as plan tasks: the
   layer each new file belongs to (`domain/`, `use_cases/`, `ports.py`, `adapters/`,
   `shared/`, `entry/`), its mirrored test, and the behaviour that must not change.
7. **Lean:** code that should not exist or should be smaller.
   - delete: dead code, unused options, flags and config, speculative features
   - reuse: two helpers doing the same thing (keep one, name the path)
   - stdlib / native: the standard library or platform already does it;
     a dependency doing what a few lines or the platform can do
   - yagni: interface with one implementation, factory with one product,
     wrapper that only passes calls through
   - merge: near-copies that must change together
   - split: one function or class doing several unrelated jobs, so it is
     hard to read or test. Split by job, never by line count, and never into
     helpers that exist only to make a function shorter.

## 3. Check before you report

- Every finding needs a concrete case: "this input or situation leads to this
  wrong result". No case, no finding.
- Before calling code unused, grep the whole tree for it, including tests,
  fixtures, config, and string or dynamic references.
- A shortcut marked with a `shortcut:` comment (or the older marker word
  given by the user) that names its limit is a decision, not a finding,
  unless the expected load already crosses it.
- Propose the smallest fix that works. Prefer fixes that delete code. Never
  add layers, frameworks or config the problem does not need.
- No style taste, no "consider", no vague worries.

## 4. Output

Very simple language: short sentences, everyday words. Explain a technical
term the first time you use it. The reader may never have seen this code.

Start with `What this repo does:` in two or three sentences, and the load
you assumed.

Then the findings in three groups, most important first, skip empty groups:
- **Must fix:** bug, security, data loss, breaks at the expected load.
- **Should fix:** risky code without a test, real slowness, duplication, a
  function that mixes jobs, code that should not exist.
- **Nice to have:** small speed-ups, shorter forms.

Number findings across all groups, so the user can say "fix 2 and 5". At
most 20 findings; if you left smaller ones out, say how many.
Every finding has all four parts, each one or two short sentences:

2. **Orders land on the wrong day** (`billing/close_day.py:L40-52`)
   - **What this is:** At midnight this job closes the day and bills all orders of that day.
   - **Problem:** It takes "today" from the server clock, which runs in UTC. An order placed
     at 00:30 in Berlin is billed on the day before.
   - **Fix:** Compute the day once in the shop's time zone:
     `datetime.now(ZoneInfo("Europe/Berlin")).date()`. One line, nothing else changes.
   - **If we skip it:** Late orders show the wrong date, and accounting fixes them by hand.

End with:
- `Verdict:` one line: healthy, or what to fix first.
- `Lean: -<N> lines, -<M> dependencies possible.` when lean findings exist.
- `Not checked:` the parts you did not read or could not run.

Nothing found: `What this repo does:`, then `Healthy. Nothing to fix.` and
one line on what you checked.

## 5. `debt` mode: the shortcut ledger

Every deliberate shortcut is marked with a `shortcut:` comment naming its
ceiling and upgrade path (see the `lean` skill). This collects them into one
ledger so a deferral can't quietly become permanent.

**Run the script, do not grep yourself:**

`python "<skill-dir>/../../scripts/omi_debt.py" --root "<project-root>" [folder]`

It finds the `shortcut:` comments (after `#`, `//`, `/*`, `--`, `<!--`), skips what the
`.gitignore` files ignore, dependency and build folders, and Markdown, splits each
comment into ceiling and upgrade at the first comma or semicolon, tags rows with no upgrade
`no-trigger`, and prints the ledger grouped by file with the closing count
(`<N> markers, <M> with no trigger.`, or `No shortcut debt. Clean ledger.`).

Options: `--marker <word>` when the user names their own marker word (an older marker,
or `TODO`); `--blame` for the author of each row (git projects); `--out <file>` to save
the ledger (ask first; e.g. `SHORTCUT-DEBT.md`).

Show the output as it is. Read code only to drop a hit that is plainly not a deferral
(a note about a keyboard shortcut), and say which rows you dropped.

## Boundaries

One-shot report in both modes; changes no code.
