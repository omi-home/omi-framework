import test from "node:test";
import assert from "node:assert/strict";
import { feedbackHtml, feedbackPanelHtml } from "../../../../scripts/omi_board/web/feedback/components/feedback_page.js";
import { fetchFeedback } from "../../../../scripts/omi_board/web/feedback/api/feedback_api.js";
import { chromeHtml } from "../../../../scripts/omi_board/web/board/components/chrome.js";

const row = (key, o = {}) => ({
  key, kind: "bug", status: "new", plugin: "omi-board", title: `${key} title`,
  blocked: false, seen: 1, last_seen: "2026-12-27", former_item: null, fixes: [], reason: null,
  created_at: "2026-12-27T10:00:00Z", ...o,
});

const snapOf = (...rows) => ({ feedback: rows });

const tabCount = (html, t) => {
  const m = html.match(new RegExp(`data-t="${t}"[^>]*>[^<]*<span class="n">(\\d+)</span>`));
  assert.ok(m, `no tab ${t}`);
  return Number(m[1]);
};

test("feedbackHtml: tabs carry counts and aria-pressed", () => {
  const snap = snapOf(row("FB-1"), row("FB-2"), row("FB-3", { status: "planned" }),
    row("FB-4", { status: "done" }), row("FB-5", { status: "dismissed" }));
  const html = feedbackHtml(snap, { fbs: "new" });
  assert.equal(tabCount(html, "open"), 3);
  assert.equal(tabCount(html, "new"), 2);
  assert.equal(tabCount(html, "planned"), 1);
  assert.equal(tabCount(html, "done"), 1);
  assert.equal(tabCount(html, "dismissed"), 1);
  assert.match(html, /data-t="new" aria-pressed="true"/);
  assert.match(html, /data-t="open" aria-pressed="false"/);
  assert.match(html, /data-t="done" aria-pressed="false"/);
  const open = feedbackHtml(snap, {});
  assert.match(open, /data-t="open" aria-pressed="true"/);
  assert.match(open, /data-t="new" aria-pressed="false"/);
});

test("feedbackHtml: a row is a keyboard button with its columns and fix link", () => {
  const html = feedbackHtml(snapOf(row("FB-7", {
    blocked: true, seen: 3, last_seen: "2026-12-29", plugin: "omi-lint",
    title: "layout rule misses flat files", former_item: "OMI-638", fixes: ["OMI-749"],
  })), {});
  assert.match(html, /class="hrow item fbrow" data-feedback="FB-7" tabindex="0" role="button"/);
  assert.match(html, /aria-label="FB-7 layout rule misses flat files"/);
  assert.match(html, /<span class="badge high">bug<\/span>/);
  assert.match(html, /<span class="fbstat" style="--c:var\(--st-waiting\)">new<\/span>/);
  assert.match(html, /<span class="muted c-plugin">omi-lint<\/span>/);
  assert.match(html, /<span class="badge medium">stopped work<\/span>/);
  assert.match(html, /<span class="num">3×<\/span>/);
  assert.match(html, /<span class="faint c-last">2026-12-29<\/span>/);
  assert.match(html, /<button class="link" title="Open the task" data-key="OMI-749">OMI-749<\/button>/);
});

test("feedbackHtml: filters by search, plugin and kind; empty text", () => {
  const snap = snapOf(row("FB-1", { title: "gate fails", plugin: "omi-squad", kind: "bug" }),
    row("FB-2", { title: "a page", plugin: "omi-board", kind: "idea" }));
  assert.match(feedbackHtml(snap, { text: "GATE" }), /data-feedback="FB-1"/);
  assert.doesNotMatch(feedbackHtml(snap, { text: "GATE" }), /data-feedback="FB-2"/);
  assert.match(feedbackHtml(snap, { fbp: "omi-board" }), /data-feedback="FB-2"/);
  assert.match(feedbackHtml(snap, { fbk: "idea" }), /data-feedback="FB-2"/);
  assert.match(feedbackHtml(snap, { text: "nothing" }), /No feedback here/);
  assert.match(feedbackHtml(snapOf(), {}), /No feedback here/);
});

test("feedbackHtml: <script> in a title is escaped", () => {
  const html = feedbackHtml(snapOf(row("FB-1", { title: "<script>alert(1)</script>", reason: "<img onerror=x>" })), {});
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /&lt;img onerror=x&gt;/);
  assert.doesNotMatch(html, /<script>/);
});

test("feedbackPanelHtml: two fixes, a reason, plain former item and close button", () => {
  const html = feedbackPanelHtml({
    ...row("FB-7", { title: "bad <script>", plugin: "omi-lint", former_item: "OMI-638",
      fixes: ["OMI-749", "OMI-752"], reason: "same as FB-3" }),
    body: "## What happened\nIt broke.\n",
  });
  assert.match(html, /<span class="mono">FB-7<\/span><span class="faint">was OMI-638<\/span>/);
  assert.match(html, /<button class="close" id="close" aria-label="Close">/);
  assert.match(html, /bad &lt;script&gt;/);
  assert.doesNotMatch(html, /bad <script>/);
  assert.match(html, /<dt>Fixed by<\/dt><dd class="mono">.*data-key="OMI-749".*data-key="OMI-752".*<\/dd>/s);
  assert.match(html, /<dt>Reason<\/dt><dd>same as FB-3<\/dd>/);
  assert.doesNotMatch(html, /was <button|was <a/);
  assert.match(html, /<span class="chip-slot">omi-lint<\/span>/);
});

test("feedbackPanelHtml: escapes <script> in the body and moves Occurrences into Seen", () => {
  const html = feedbackPanelHtml({
    ...row("FB-7"),
    body: "## What happened\n<script>alert(1)</script>\nwith `code`\n\n## Occurrences\n\n- 2026-12-27 smoke-workspace omi-board 0.1\n- 2026-12-26 other omi-board 0.1\n",
  });
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /<h4>Seen 2×<\/h4>/);
  assert.match(html, /<li><span class="mono">2026-12-27<\/span> <span class="muted">smoke-workspace omi-board 0\.1<\/span><\/li>/);
  const md = html.slice(html.indexOf('<div class="md">'), html.indexOf("</div>", html.indexOf('<div class="md">')));
  assert.doesNotMatch(md, /Occurrences|2026-12-27/);
  assert.match(md, /<code>code<\/code>/);
});

test("feedbackPanelHtml shows the whole occurrence line after the date in Seen", () => {
  const html = feedbackPanelHtml({
    ...row("FB-7"),
    body: "## Occurrences\n\n- 2026-12-31 a project omi-squad 0.25.0\n- 2026-12-31 minibox\n",
  });
  assert.match(html, /<h4>Seen 2×<\/h4>/);
  assert.match(html, /<li><span class="mono">2026-12-31<\/span> <span class="muted">a project omi-squad 0\.25\.0<\/span><\/li>/);
  assert.match(html, /<li><span class="mono">2026-12-31<\/span> <span class="muted">minibox<\/span><\/li>/);
});

test("fetchFeedback reads /api/feedback/<key>", async () => {
  const orig = globalThis.fetch;
  const urls = [];
  try {
    globalThis.fetch = async (url) => {
      urls.push(url);
      return url.endsWith("FB-999")
        ? { ok: false, status: 404 }
        : { ok: true, json: async () => ({ key: "FB-7" }) };
    };
    assert.deepEqual(await fetchFeedback("FB-7"), { key: "FB-7" });
    await assert.rejects(fetchFeedback("FB-999"), /404/);
  } finally {
    globalThis.fetch = orig;
  }
  assert.deepEqual(urls, ["/api/feedback/FB-7", "/api/feedback/FB-999"]);
});

test("the sidebar puts Feedback between Findings and Settings with key 6 and a new badge", () => {
  const html = chromeHtml({});
  assert.ok(html.indexOf('data-view="findings"') < html.indexOf('data-view="feedback"'));
  assert.ok(html.indexOf('data-view="feedback"') < html.indexOf('data-view="settings"'));
  assert.match(html, /data-view="feedback"[^>]*title="Feedback \(6\)"/);
  assert.match(html, /data-view="feedback"[^>]*>[\s\S]*?<kbd>6<\/kbd>/);
  assert.match(html, /<span class="badge" id="feedback-count"><\/span>/);
});

test("main wires key 6, the feedback address and the feedback detail route", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await readFile(new URL("../../../../scripts/omi_board/web/main.js", import.meta.url), "utf8");
  assert.match(js, /else if \(e\.key === "6"\) setState\(\{ view: "feedback" \}\)/);
  assert.match(js, /\[\["fbs", s\.fbs\], \["fbp", s\.fbp\], \["fbk", s\.fbk\], \["fb", s\.fb\]\]/);
  assert.match(js, /fetchFeedback\(key\)/);
  assert.match(js, /feedbackPanelHtml\(d\)/);
});

test("main opens a Fixed by key as an item before the feedback row opens the report", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await readFile(new URL("../../../../scripts/omi_board/web/main.js", import.meta.url), "utf8");
  const fix = 'const fix = e.target.closest(".link[data-key]"); if (fix) return openPanel(fix.dataset.key);';
  assert.ok(js.includes(fix));
  assert.ok(js.indexOf(fix) < js.indexOf('e.target.closest("[data-feedback]")'));
});

test("main opens the feedback panel only from the feedback address", async () => {
  const { readFile } = await import("node:fs/promises");
  const js = await readFile(new URL("../../../../scripts/omi_board/web/main.js", import.meta.url), "utf8");
  assert.match(js, /openPanel\(state\.fb, true\)/);
  assert.doesNotMatch(js, /isFeedbackKey/);
});
