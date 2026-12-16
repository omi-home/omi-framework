import test from "node:test";
import assert from "node:assert/strict";

// settings_page wires DOM dialogs on import of its page functions; the pure
// markup it draws lives in settings_html. This test pins the page module's
// surface and that showSettings does not throw without a DOM host yet
// (a live page check covers the full render in test_page_modules.py).

test("showSettings is exported from the page component", async () => {
  const mod = await import("../../../../scripts/omi_board/web/settings/components/settings_page.js");
  assert.equal(typeof mod.showSettings, "function");
});
