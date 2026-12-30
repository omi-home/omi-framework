When you finish, write `{report}` with exactly these lines:

```
Status: DONE | BLOCKED | NEEDS_DECISION
Rulings: <your "Ruling: ..." lines, one per line, or "none">
Proof: <file>:<line>[,<line>] <what was removed or changed> -> <test id> failed
Question: <only when BLOCKED or NEEDS_DECISION: what you need decided, and your recommended answer>
```

One `Proof:` line per new check, limit, permission or error branch, or `Proof: none (<reason>)` when the task adds none. Paths are relative to the repo root. In a task that adds only tests, name the production file you broke and restored. Really make each change, run the named test, see it fail, and restore the code before committing. In a fix round write the whole report again, with the earlier `Proof:` lines that still hold.

Do not list changed files or test results; the scripts record them. Do not push.
