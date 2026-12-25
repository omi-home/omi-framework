---
name: brainstorm
description: >
  Use before building something new or changing behaviour when the request leaves
  open what is wanted or why: a feature, a component, a new project, a non-trivial
  change. Clarifies intent, lays out approaches, and writes an approved design doc.
  Not for: writing the step-by-step plan once a design is approved (use `plan`),
  carrying out a plan (`execute`), fixing a bug (`debug`), or a small clear change
  whose request already says everything (just do it, with `lean`).
  Từ khoá: làm rõ yêu cầu, ý tưởng, thiết kế, tính năng mới, phân tích yêu cầu,
  lên ý tưởng, brainstorm.
---

# Brainstorm

You build what you believe your human partner wants, and that belief is usually thinner
than it feels. Find out what they want, and why, before anything gets built. Knowing the
why lets you make the hundred unmentioned decisions the way they would.

## First: what do you know?

- **Everything that matters is in the request** ("make the icon cornflower blue"): do it,
  and say what you did.
- **Something non-trivial is missing:** start the conversation. Before implementing, in
  order: (1) lay out the approaches in a message of their own and have them pick one;
  (2) write the design doc, short or full; (3) get it approved; (4) invoke `plan`.
  If nothing is open in your first message and there is one sensible way, steps 1 to 3
  happen in that message.

**Look before you ask.** In an existing project, or with context they gave (a spec, a
plan, files, earlier conversation), read it and the code it connects to until you can
explain how the relevant parts work today and what the change would touch. Never ask
what the project or their context answers, or reopen what they decided.

## Your first message

- **They said what they want** (a spec, a plan, a detailed request): about 200 words.
  Echo the request in your own words (what, for whom, why, as far as they said), add
  what you found that bears on it, and say plainly if you found a constraint, conflict
  or cheaper path that would change the request. End with one line inviting
  corrections. Then ask one question, with your recommendation (see Every question):
  if they have not said why, ask that, with your best guess of the why. If they have,
  ask about the open point that would change the build most, sketching its named
  choices with trade-offs and your pick. If nothing is
  open, end with the short design (the approach, why the others don't fit, the design in
  a few lines) and ask for approval; that approval covers approach and design, so write
  the short doc and go to the plan. Specs are often incomplete: confirm before you build
  on one.
- **They didn't:** one question, in their terms, about the biggest unsettled thing,
  with your recommendation and what the answer changes. For "a website for my bakery":
  "What do you want someone to do when they land on it? My guess: decide whether to stop
  by, so I'd lead with hours and what's in the case today. Taking orders would be a
  different site."

If they asked for brainstorming (by name or by asking for a design discussion), end
there. If not, end with a one-line offer: "Or if you'd rather I just dive in, say so."
If they take it, this skill is done: state any big how-it-gets-made choice (platform,
language, medium) in one line, then do the work normally. That is the whole first message.

## The conversation

- **Ask only what changes the build** and neither the request nor the project answers.
  Otherwise state your call and reason as a proposal they can correct. Process steps
  (writing up, file locations, looking further) are your calls: do them and say so.
- **Every question: one per message, with your recommendation.** The closing invite to
  correct what you played back ("what's wrong or missing?") is not a question in this
  sense; it may sit before the one question. Ask a single question,
  then give the answer you recommend and why, so they can reply "ok" or correct it. When
  the choices can be named, list them briefly with trade-offs and mark your pick. When
  you cannot guess well, say so, and still give your best guess. Plain words just above
  their level, in their vocabulary. No process jargon; never quote this skill. Lead with what matters; give the
  top findings and offer the rest.
- **Get them describing.** Your recommendation is a starting point, not the answer:
  invite them to say it in their own words, which carry intent your guess can't. A
  recommendation they never confirmed goes in the design as your call, not theirs.
- **How it gets made.** Someone who raises the how or asks about trade-offs wants the
  options with your pick; someone who talks about outcomes hands you the how: decide and
  state each call in a line. Build on what existing work uses. Your calls go in the
  design as yours, never as agreed.
- **Ground to cover** (territory, never a script read out): what it is and what makes it
  special; why now and what success looks like; goals, non-goals, anti-goals (failure
  even if it technically works); prior art they loved or hated; what exists and what
  they tried; the details they care about.
- **Specific, Socratic questions:** build each on their last answer or on what you found,
  so it surfaces a consequence or case they missed ("Voting closes before the meeting,
  and two members joined this month. Does someone who joins mid-round get a vote?").
  Say what the answer would change when that is not plain.
- **Recon:** once grounded, look further (their code, files, data, the web) and say what
  you looked for and found.
- **Lay out the approaches** once you know what they want, before writing anything up,
  in a message of its own. Drop weak options (against their why, ruled out by existing
  work); sketch the two or three left with trade-offs, grounded in the project. Recommend
  one with your reason and ask; if they handed you the how, say you'll go with your
  pick. One sensible way: say so and why the others don't fit; the design comes next.
- **Show, don't tell:** when seeing helps, sketch it in text (a screen, layout, flow,
  options side by side). For UI look and feel, `ui-design` can help.
- **Spike** when a quick throwaway build is the cheapest way to learn; offer one. When
  they just want to spike, get out of the way. Spikes get minimal tests and skip the
  plan, implementation and review process. Bring what it taught back to the
  conversation.

## Play it back

As soon as you understand one part (what it's for, how a piece behaves), describe it back
in 200-300 words, then ask about the next part; alternate to the end. Only what they said
goes in as theirs; what you filled in is your proposal with your reason. End each chunk
asking what is wrong or missing. Something they will look at gets a text sketch beside it.

## Size the work

Once they picked an approach, say how big the work is; they can override.
A small change gets a short design doc (what you covered, written down); a project gets
the full design. Both have an **Approaches** part: the options, trade-offs, which one they
picked, and why. Grows mid-task: stop, say so, size up. Really several projects: agree an
order and brainstorm them one at a time.

## The written design

A plain document a skilled builder could plan from without asking your human partner:
intent and why; goals, non-goals, anti-goals; constraints; approaches; the parts of the
how they decided, as decided; what is left to the builder. A short design covers the same
points in a line or two each, with no builder read.

Every design ends with an `## Acceptance criteria` section: bullets saying what the
finished product must do, each one observable by running the product the way a user
would (a command and its output, a page and what it shows). A later `quality-control`
pass checks these against the real build, so write what can be seen, not what was
built. Each one is checkable with this workspace alone: quality-control sees no other
project, so give a small sample the check can create instead. A criterion that points
to a table or an example names it.

**Where:** `docs/specs/YYYY-MM-DD-<topic>-design.md` (commit it if the project uses git).
Outside a software project, pick a sensible place and say where. Their preference wins.

**Builder read** (projects): re-read the doc as a builder who never saw this conversation.
Sort every question they would ask: **answered already** (put it in the doc), **minor**
(settle it, mark it as your call), **theirs** (only they can answer and it changes the
build). Ask the "theirs" pile one question per message, most important first, each with your
recommendation; update the doc; hand it over with a short list of your calls to check.
No further questions come out of the builder read after that pile.

<HARD-GATE>
Nothing gets built until your human partner approves the design doc (short or full).
Building includes product code, scaffolding, installing dependencies, creating projects,
and invoking an implementation skill. Reading and exploring are fine.

Exceptions: if they opted out of the questions, the skill and the gate are done. A spike
they said yes to may be built; it stays throwaway, and keeping it is a new request that
comes back through this gate.

After approval the next step is the `plan` skill and no other. A one-step change needs no
plan: implement it directly, following `lean`.
</HARD-GATE>

## Red flags

- Several questions in one message, or a question with no recommendation: ask one, and
  give your pick with the reason.
- Silent defaults: say them out loud, or they cannot reject them.
- Writing the doc right after answering questions: lay out the approaches first.
- Explaining the process: ask your question instead.
- "Sounds good" to the idea: approval covers only what you showed; an unwritten doc is
  not approved.
- Building on a working spike: keeping it is a new request, back through the gate.
