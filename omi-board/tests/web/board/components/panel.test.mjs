import test from "node:test";
import assert from "node:assert/strict";
import { itemPanelHtml, docPanelHtml } from "../../../../scripts/omi_board/web/board/components/panel.js";

const snap = { items: [{ key: "OMI-2", kind: "task", status: "todo", title: "Fix bug", parent: "OMI-1", stage_since: "2026-12-07T10:00:00Z" }] };

test("itemPanelHtml renders a leaf item (d.key lookup, no ReferenceError)", () => {
  const d = { key: "OMI-2", kind: "task", title: "Fix bug", parent: "OMI-1", milestone: "M1", repo: "r", risk: "high", assignee: null, depends_on: [], links: [], documents: [], body: "details", files: [], runs: [], findings: [], history: [{ at: "2026-12-07T10:00:00Z", field: "status", old: "", new: "todo", actor: "main" }], totals: { cost_usd: 1.5 } };
  const html = itemPanelHtml(d, snap);
  assert.match(html, /OMI-2/);
  assert.match(html, /Fix bug/);
  assert.match(html, /<h4>History<\/h4>/);
  assert.match(html, /todo/);
});

test("itemPanelHtml renders a container with the same bar and lines", () => {
  const d = { key: "OMI-1", kind: "epic", status: "todo", title: "Epic one", parent: null, milestone: "M1", repo: "r", risk: null, assignee: null, depends_on: [], links: [], documents: [], body: "", files: [], runs: [], findings: [], history: [], totals: { cost_usd: 0 } };
  const html = itemPanelHtml(d, snap);
  assert.match(html, /<dt>Progress<\/dt><dd><span class="pbar" role="img" aria-label="0 of 1 tasks done"/);
  assert.match(html, /<span class="ptxt">0\/1<\/span>/);
  assert.match(html, /<dt>Ready<\/dt><dd>1<\/dd>/);
});

test("a stopped item's pill has no active class and In stage for stands still at the last sign", () => {
  // Catches: the detail panel ticking a stopped task's clock.
  const at = "2026-12-24T14:14:00Z";
  const s = { items: [{ key: "OMI-Stop", kind: "task", status: "in_progress", stage: "running", title: "Dead", parent: null, stage_since: "2026-12-24T14:00:00Z", live: { state: "working", at } }] };
  const d = { key: "OMI-Stop", kind: "task", title: "Dead", parent: null, milestone: "M1", repo: "r", risk: null, assignee: null, status: "in_progress", stage: "running", depends_on: [], links: [], documents: [], body: "", files: [], runs: [], findings: [], history: [], totals: { cost_usd: 0 } };
  const html = itemPanelHtml(d, s, Date.parse("2026-12-24T14:20:00Z"));
  assert.match(html, /· stopped/);
  assert.doesNotMatch(html.match(/class="pill[^"]*"/)[0], /active/);
  const instage = html.slice(html.indexOf("In stage for"), html.indexOf("In stage for") + 300);
  assert.doesNotMatch(instage, /data-since/);
  assert.match(instage, /14m/);
});

test("the panel of a task that waits names what it waits for", () => {
  const s = { items: [{ key: "OMI-1", kind: "feature", status: "in_progress", title: "One" },
    { key: "OMI-2", kind: "task", status: "todo", title: "Two", waits_for: ["OMI-1"] }] };
  const d = { ...s.items[1], milestone: "M1", repo: "r", depends_on: ["OMI-1"], links: [], documents: [], body: "", files: [], runs: [], findings: [], history: [], totals: { cost_usd: 0 } };
  const html = itemPanelHtml(d, s);
  assert.match(html, /class="pill s-dep "/);
  assert.match(html, /<span class="d"><\/span>Waiting<\/span>/);
  assert.match(html, /waiting for OMI-1/);
});

test("the panel of a parent in review shows the bar, why lines and tooltip", () => {
  const items = [
    { key: "OMI-10", kind: "change", status: "in_review", title: "Hardening 15", has_plan: true, plan_review: { state: "open", findings: 2 } },
    ...Array.from({ length: 4 }, (_, i) => ({ key: `T-${i}`, kind: "task", parent: "OMI-10", status: "done" })),
  ];
  const d = { ...items[0], milestone: "M1", repo: "r", depends_on: [], links: [], documents: [], body: "", files: [], runs: [], findings: [], history: [], totals: { cost_usd: 0 } };
  const html = itemPanelHtml(d, { items });
  assert.match(html, /class="pill s-in_review " title="Tasks: 4 of 4 done · Plan review: 2 open findings · QC: to come"/);
  assert.match(html, /aria-label="4 of 4 tasks done; plan review running; quality control to come"/);
  assert.match(html, /<dt>Plan review<\/dt><dd>2 open findings<\/dd>/);
  assert.match(html, /<dt>QC<\/dt><dd>to come<\/dd>/);
});

test("a title with <b> is escaped in the panel and in the pill tooltip", () => {
  const items = [
    { key: "P", kind: "feature", status: "todo", title: "<b>Bold</b>", waits_for: ["<b>OMI-9</b>"] },
    { key: "<b>OMI-9</b>", kind: "task", status: "in_progress", title: "Other" },
  ];
  const d = { ...items[0], milestone: "M1", repo: "r", depends_on: [], links: [], documents: [], body: "", files: [], runs: [], findings: [], history: [], totals: { cost_usd: 0 } };
  const html = itemPanelHtml(d, { items });
  assert.match(html, /&lt;b&gt;Bold&lt;\/b&gt;/);
  assert.match(html, /title="Waits for: &lt;b&gt;OMI-9&lt;\/b&gt; \(In progress\)"/);
  assert.doesNotMatch(html, /<b>/);
});

test("docPanelHtml renders a doc with versions and markdown", () => {
  const d = { kind: "spec", path: "docs/a.md", title: "Doc A", status: "approved", latest: 2, version: null, approved_number: 1, content: "# Hello\n\ntext", changed_since_approval: false, missing: false, superseded_by: null };
  const html = docPanelHtml(d, "", { diff: false });
  assert.match(html, /Doc A/);
  assert.match(html, /docs\/a\.md/);
  assert.match(html, /<h1>Hello<\/h1>/);
  assert.match(html, /v2 · latest/);
});

test("docPanelHtml renders a diff", () => {
  const d = { kind: "spec", path: "docs/a.md", title: "Doc A", status: "draft", latest: 1, version: null, approved_number: null, content: "", changed_since_approval: false, missing: false, superseded_by: null };
  const html = docPanelHtml(d, "-old\n+new", { diff: true });
  assert.match(html, /class="diff"/);
  assert.match(html, />-old</);
  assert.match(html, />\+new</);
});
