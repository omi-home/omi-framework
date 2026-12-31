import test from "node:test";
import assert from "node:assert/strict";
import { emptyFilter, isActive, loadSaved, saveFilter, deleteFilter, isDirty } from "../../../../scripts/omi_board/web/filters/model/filters.js";

const mem = (init = {}) => ({ d: { ...init }, getItem(k) { return this.d[k] ?? null; }, setItem(k, v) { this.d[k] = v; } });
test("loadSaved tolerates junk", () => {
  assert.deepEqual(loadSaved(mem({ "omi-board.hfilters": "{oops" }), "hierarchy"), []);
  assert.deepEqual(loadSaved(mem({ "omi-board.hfilters": '{"a":1}' }), "hierarchy"), []);
});
test("save, replace, delete, dirty", () => {
  const s = mem(), f = { ...emptyFilter("kanban"), risk: ["high"] };
  saveFilter(s, "kanban", "Risky", f);
  saveFilter(s, "kanban", "P0", { ...emptyFilter("kanban"), priority: ["p0"] });
  saveFilter(s, "kanban", "Risky", { ...f, priority: ["p1"] });
  assert.deepEqual(loadSaved(s, "kanban").map((x) => x.name), ["Risky", "P0"]);
  assert.equal(isDirty(loadSaved(s, "kanban"), "Risky", f), true);
  deleteFilter(s, "kanban", "P0");
  assert.deepEqual(loadSaved(s, "kanban").map((x) => x.name), ["Risky"]);
  assert.equal(s.getItem("omi-board.hfilters"), null);
});
test("emptyFilter and isActive", () => {
  assert.deepEqual(Object.keys(emptyFilter("kanban")).sort(), ["hideDone", "kind", "milestone", "priority", "risk"]);
  assert.equal(isActive(emptyFilter("hierarchy")), false);
  assert.equal(isActive({ ...emptyFilter("hierarchy"), hideDone: true }), true);
});
test("loadSaved drops malformed entries and save still works", () => {
  const s = mem({ "omi-board.kfilters": '[null, {"x":1}, {"name":"Ok","filter":{}}]' });
  assert.deepEqual(loadSaved(s, "kanban").map((x) => x.name), ["Ok"]);
  saveFilter(s, "kanban", "New", emptyFilter("kanban"));
  assert.deepEqual(loadSaved(s, "kanban").map((x) => x.name), ["Ok", "New"]);
});

test("isDirty ignores array order", () => {
  const s = mem();
  saveFilter(s, "kanban", "R", { ...emptyFilter("kanban"), risk: ["high", "low"] });
  assert.equal(isDirty(loadSaved(s, "kanban"), "R", { ...emptyFilter("kanban"), risk: ["low", "high"] }), false);
  assert.equal(isDirty(loadSaved(s, "kanban"), "R", { ...emptyFilter("kanban"), risk: ["low"] }), true);
});

test("the risk filter offers high, medium and low", async () => {
  const { readFile } = await import("node:fs/promises");
  const src = await readFile(new URL("../../../../scripts/omi_board/web/board/components/filter_options.js", import.meta.url), "utf8");
  assert.match(src, /risk: \["high", "medium", "low"\]/);
});

test("loadSaved turns a saved todo status into ready and waiting, each once", () => {
  const s = mem({ "omi-board.hfilters": JSON.stringify([{ name: "Old", filter: { status: ["todo", "waiting", "todo"], risk: ["high"] } }]) });
  const [saved] = loadSaved(s, "hierarchy");
  assert.deepEqual(saved.filter.status, ["ready", "waiting"]);
  assert.deepEqual(saved.filter.risk, ["high"]);
});
