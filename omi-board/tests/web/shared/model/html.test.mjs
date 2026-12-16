import test from "node:test";
import assert from "node:assert/strict";
import { esc } from "../../../../scripts/omi_board/web/shared/model/html.js";

test("esc escapes &, <, > and quotes", () => {
  assert.equal(esc('<a href="x">'), '&lt;a href=&quot;x&quot;&gt;');
  assert.equal(esc("a & b"), "a &amp; b");
  assert.equal(esc(null), "");
  assert.equal(esc(undefined), "");
});
