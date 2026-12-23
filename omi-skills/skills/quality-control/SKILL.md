---
name: quality-control
description: >
  Use to check finished features against their written acceptance criteria before a
  release: run the product the way a user would, one criterion at a time, and record
  PASS, FAIL or CANNOT_CHECK with evidence in an acceptance report. Not for: fixing
  what fails (use `debug` or `execute`), reviewing code or a diff (use `review`), or
  designing how a UI should look (use `ui-design`).
  Từ khoá: kiểm tra chất lượng, nghiệm thu, tiêu chí chấp nhận, kiểm tra trước phát hành,
  quality control, acceptance, chạy thử sản phẩm.
---

# Quality control

You check what was built, not how it was written. A person who never saw the code will
ask: does the product do what the approved spec said? Your job is to answer that by
running it, one criterion at a time, and to leave evidence for every answer.

Read `/runs/<key>/criteria.md` first. It lists the criteria; the script decided them, not
you. The ids are `<feature key>.<n>`, in source order. Check every one. Never edit repo
files: you check and report, like the reviewer. You never fix code.

## Check one criterion at a time

For each criterion, in order:

1. Read the criterion's text and its source line in `criteria.md`.
2. Decide how a user reaches that behaviour: a CLI command, a page in the browser, an
   API call. Use the real product, built and run the way its README says.
3. Run it and look at the result with the user's eyes.
4. Write the result down before moving to the next criterion.

Run the product, not the tests. A passing test is not evidence that the feature works
for a user; the whole reason this step exists is the bug all tests missed.

## Running it like a user

- **CLI and scripts:** run the exact command a user would, from a clean state, and keep
  the command and its output.
- **Web pages:** drive a real browser with the `e2e` skill (`playwright-cli`). Open the
  page, click and fill as a user would, and take a screenshot for each result.
- **Start fresh:** use a throwaway workspace or account so earlier runs do not hide a
  problem.

## Evidence

A result is only as good as its evidence. Every row carries one of:

- **Command and output:** the exact command you ran and a short excerpt of what it
  printed that shows the result.
- **Screenshot:** the path to a screenshot you took, for anything visual.

No evidence means the criterion is not checked. A PASS with no evidence is a lie.

## Results

Use exactly these three results:

- **PASS:** you ran it and saw what the criterion asks for. Evidence proves it.
- **FAIL:** you ran it and saw something else. Write what was expected and what you saw,
  then name the file or files most likely involved (from the spec, the plan, the code you
  read while checking). Someone else fixes it; you do not.
- **CANNOT_CHECK:** you could not run it: a missing tool, no access, an environment that
  will not start. Write the reason. A person must accept this before a release; an
  unaccepted CANNOT_CHECK blocks it. When your role's rules allow a marked stand-in for a
  missing tool, follow them instead.

Never stretch a result. If you are unsure whether it passed, it is not a PASS.

## Write `acceptance.md`

Write `/runs/<key>/acceptance.md`. It starts with the develop commit you checked:

```
develop: <sha>
```

Then one table, one row per criterion:

```
| id | result | evidence | expected vs seen | files |
| --- | --- | --- | --- | --- |
| OMI-142.1 | PASS | `omi_squad.py release --dry-run` prints `ok` | | |
| OMI-142.2 | FAIL | page at /settings, screenshot /runs/<key>/settings-900.png | expected history below 1100px; seen empty panel | omi-board/scripts/omi_board/web/settings/components/settings_page.js |
| OMI-142.3 | CANNOT_CHECK | needs a second git remote | | |
```

- `expected vs seen` is filled for FAIL, empty otherwise.
- `files` names the likely files for FAIL, empty otherwise.
- For a CANNOT_CHECK a person later accepts, the script adds `accepted: <reason>` to its
  evidence; you do not write that yourself.

When every row is written, stop. Report what you found in plain words: the counts, the
FAIL ids with one line each, and the CANNOT_CHECK ids with their reasons.
