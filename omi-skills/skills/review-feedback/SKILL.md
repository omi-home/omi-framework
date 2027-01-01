---
name: review-feedback
description: >
  Use when you receive code review feedback (from your human partner, a teammate, a PR
  comment or a review report) and must decide what to do with it, before implementing
  any suggestion: verify each item against the codebase, ask about unclear items, push
  back with reasons when a suggestion is wrong, then fix one item at a time with a test.
  Not for: reviewing a change yourself (use `review`), or investigating a bug no one has
  diagnosed yet (`debug`).
  Từ khoá: góp ý review, nhận xét code review, phản hồi review, comment PR, sửa theo
  review, reviewer góp ý.
---

# Review Feedback

Review feedback calls for technical evaluation, not emotional performance. Verify before
implementing, ask before assuming, put technical correctness over social comfort.

## Pattern

1. **Read** all the feedback before reacting.
2. **Understand:** restate each item in your own words, or ask.
3. **Verify** it against the codebase: correct for *this* code? breaks something? is there
   a reason for the current code? works on every platform and version the project
   supports? did the reviewer see the full context?
4. **Respond:** a technical acknowledgment or reasoned pushback.
5. **Implement** one item at a time, each with a test (test first, as in `execute`).

**Any item unclear: implement nothing yet.** Items may be related. Say "I understand 1, 2,
3 and 6; I need clarification on 4 and 5 before implementing", not "doing 1-3 and 6 now".

## By source

- **Your human partner:** trusted; implement once understood, still ask if the scope is
  unclear.
- **External reviewers:** be skeptical, but check carefully. Can't verify? Say so: "I
  can't verify this without X. Should I investigate, ask, or proceed?" Conflicts with an
  earlier decision of your human partner: stop and discuss with them first.
- **"Implement it properly"** (metrics, export, a fuller feature): grep for real usage
  first. Used: implement it properly. Unused: "Nothing calls this endpoint. Remove it (YAGNI)? Or is there usage I'm
  missing?" You and the reviewer both report to your human partner: a feature they don't
  need doesn't get added.

## Order

Clarify everything unclear first. Then blocking issues (breakage, security), then simple
fixes (typos, imports), then complex ones (refactoring, logic). Test each fix on its own;
finish with the whole suite and read the output.

**Two rounds in a row with risks in the same mechanism:** before another fix, ask whether the mechanism can be removed or made simpler. A third patch on it is the most expensive answer.

## Push back

When a suggestion breaks existing behaviour, lacks context, adds an unused feature, is wrong
for this stack, ignores a legacy or compatibility reason, or conflicts with your human
partner's architecture. Use technical reasons, specific questions and the tests or code
that prove it; bring your human partner in when it is architectural. Uncomfortable pushing
back? Name the tension and raise the issue anyway.

Example: reviewer says "Remove legacy code" → "Checked: the build targets 10.15+, and this
API needs 13+, so the legacy path is still needed. Its bundle ID is wrong, though: fix it,
or drop pre-13 support?"

## Tone

- **Never:** "You're absolutely right!", "Great point!", "Thanks for…", any gratitude or
  praise, or "Let me implement that now" before verifying.
- **Correct feedback:** "Fixed: <what changed>." or "Good catch: <issue>. Fixed in
  <location>." Or just fix it; the code shows you heard it.
- **Your pushback was wrong:** "You were right: I checked X and it does Y. Fixing now."
  No long apology, no defending the pushback.

## GitHub threads

Reply to an inline review comment in its thread
(`gh api repos/{owner}/{repo}/pulls/{pr}/comments/{id}/replies`), not as a top-level PR
comment.
