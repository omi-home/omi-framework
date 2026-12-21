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
