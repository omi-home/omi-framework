import test from "node:test";
import assert from "node:assert/strict";
import { eventsHtml, filterOptionsHtml, repoOptionsHtml, stripShellHtml, shortList, eventText } from "../../../../scripts/omi_board/web/board/components/events.js";

const NOW = Date.parse("2026-12-07T10:30:00Z");

test("eventsHtml renders fresh rows and the empty state", () => {
  assert.equal(eventsHtml([], 0, NOW), '<li class="faint">No activity yet</li>');
  const ev = [{ key: "OMI-1", field: "status", old: "todo", new: "done", actor: "main", at: "2026-12-07T10:00:00Z" }];
  const html = eventsHtml(ev, 1, NOW);
  assert.match(html, /class="fresh"/);
  assert.match(html, /OMI-1/);
  assert.match(html, /status: todo/);
  assert.match(html, /data-ago="2026-12-07T10:00:00Z"/);
  assert.match(html, />30m</);
});

test("eventsHtml escapes values and shortens long path lists", () => {
  const ev = [{ key: "OMI<1>", field: "files", old: "", new: "a.py b.py c.py", actor: "x&y", at: null }];
  const html = eventsHtml(ev, 0, NOW);
  assert.match(html, /OMI&lt;1&gt;/);
  assert.match(html, /x&amp;y/);
  assert.match(html, /\+1 more/);
});

test("shortList and eventText keep today's wording", () => {
  assert.equal(shortList("a.py,b.py,c.py"), "a.py, b.py +1 more");
  assert.equal(shortList("hello world"), "hello world");
  assert.equal(eventText({ field: "stage", old: "ready", new: "running" }), "ready → running");
  assert.equal(eventText({ field: "finding", new: "F-1" }), "finding F-1");
});

test("filterOptionsHtml builds hierarchy and kanban options", () => {
  const snap = { milestones: [{ name: "M1" }, { name: "M2" }] };
  const h = filterOptionsHtml("hierarchy", snap);
  assert.deepEqual(h.milestone, ["M1", "M2"]);
  assert.deepEqual(h.kind.map((k) => k[0]), ["epic", "feature", "nfr", "change", "task", "bug", "chore"]);
  assert.deepEqual(h.risk, ["high", "medium", "low"]);
  const k = filterOptionsHtml("kanban", snap);
  assert.deepEqual(k.kind.map((x) => x[0]), ["task", "bug", "chore"]);
});

test("repoOptionsHtml lists sorted unique repos with the current one selected", () => {
  const items = [{ repo: "b" }, { repo: "a" }, { repo: "b" }, { repo: null }];
  const html = repoOptionsHtml(items, "a");
  assert.match(html, /<option value="">All repos<\/option>/);
  assert.match(html, /<option  value="a">a<\/option>|<option selected value="a">a<\/option>/);
  assert.ok(html.indexOf('value="a"') < html.indexOf('value="b"'));
});

test("stripShellHtml is the squad bar shell with the chevron toggle", () => {
  const html = stripShellHtml();
  assert.match(html, /id="squad-tog"/);
  assert.match(html, /id="squad-body"/);
  assert.match(html, /class="hinfo"/);
});
