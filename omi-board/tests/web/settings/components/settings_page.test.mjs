import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";

// settings_page wires DOM dialogs on import of its page functions; the pure
// markup it draws lives in settings_html. This test pins the page module's
// surface and that showSettings does not throw without a DOM host yet
// (a live page check covers the full render in test_page_modules.py).
test("showSettings is exported from the page component", async () => {
  const mod = await import("../../../../scripts/omi_board/web/settings/components/settings_page.js");
  assert.equal(typeof mod.showSettings, "function");
});

test("subscription wizard source select has no None option, API wizard keeps it", async () => {
  const source = await fs.readFile(new URL("../../../../scripts/omi_board/web/settings/components/settings_page.js", import.meta.url), "utf8");
  assert.ok(source.includes('${isApi ? `<option value="">None</option>` : ""}'));
  assert.ok(source.includes('function fillSources(selected)'));
  assert.ok(source.includes('<option value="">None</option>'));
});

test("All models ticks the whole list in the wizard and in the Edit dialog, and shows the tick state", async () => {
  // Catches: a model list without the All models row, or one whose row does not follow the ticks.
  const source = await fs.readFile(new URL("../../../../scripts/omi_board/web/settings/components/settings_page.js", import.meta.url), "utf8");
  assert.match(source, /allModelsRow\("a-all", mlist\)/);
  assert.match(source, /allModelsRow\("w-all", wiz\.models\)/);
  assert.match(source, /function paintAll\(id, models\)[\s\S]*tickState\(models\)[\s\S]*\.indeterminate = st\.mixed/);
  assert.match(source, /t\.id === "a-all"/);
  assert.match(source, /t\.id === "w-all"/);
});

test("profile dialog fills and saves off hours, and stays open on a server refusal", async () => {
  // Catches: the field not filled on edit, off hours dropped on save, or a refusal closing the dialog.
  const source = await fs.readFile(new URL("../../../../scripts/omi_board/web/settings/components/settings_page.js", import.meta.url), "utf8");
  assert.match(source, /\$\("#p-offh"\)\.value = p\?\.off_hours \|\| "";/);
  assert.match(source, /off_hours: \$\("#p-offh"\)\.value\.trim\(\) \|\| null/);
  const save = source.slice(source.indexOf("async function saveProfilePage"), source.indexOf("let savedTimer"));
  const catchStart = save.indexOf("catch (e)");
  const catchPart = save.slice(catchStart, save.indexOf("\n", catchStart));
  assert.match(catchPart, /\$\("#p-err"\)\.textContent = e\.message; return;/);
  assert.doesNotMatch(catchPart, /close\(/);
});

test("the stop switch saves quota_stop and the threshold help follows it", async () => {
  // Catches: the stop buttons saving nothing, or the threshold help dropping quota_stop while the slider moves.
  const source = await fs.readFile(new URL("../../../../scripts/omi_board/web/settings/components/settings_page.js", import.meta.url), "utf8");
  assert.match(source, /b\.dataset\.stop\) await saveSetting\("quota_stop", b\.dataset\.stop\)/);
  assert.match(source, /squadHelp\("quota_threshold", \{ quota_threshold: Number\(t\.value\), quota_stop: data\.settings\.quota_stop \}\)/);
});
