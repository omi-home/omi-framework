import test from "node:test";
import assert from "node:assert/strict";
import { quotaRows } from "../../../../scripts/omi_board/web/settings/components/quota_rows.js";

test("quotaRows draws aligned rows with the time left, tooltip and image role", () => {
  const html = quotaRows([
    { label: "5h", pct: 50, tone: "ok", resetLabel: "01:30", left: "2h 28m" },
    { label: "Week", pct: 85, tone: "warn", resetLabel: "Sun 19:00", left: "3d 20h" },
  ]);
  assert.match(html, /^<div class="qrows">/);
  assert.match(html, /<div class="qrow" title="50% used, resets 01:30"><span class="ql">5h<\/span><span class="qt" role="img" aria-label="5h: 50% used"><i style="width:50%;--c:var\(--st-done\)"><\/i><\/span><b class="ok">50%<\/b><span class="qr">2h 28m<\/span><\/div>/);
  assert.match(html, /title="85% used, resets Sun 19:00"/);
  assert.match(html, /class="warn">85%/);
  assert.match(html, /<span class="qr">3d 20h<\/span>/);
});

test("quotaRows without a reset has no reset in the tooltip and no time", () => {
  const html = quotaRows([{ label: "Used", pct: 41, tone: "bad" }]);
  assert.match(html, /title="41% used"/);
  assert.doesNotMatch(html, /resets/);
  assert.match(html, /<span class="qr"><\/span>/);
  assert.match(html, /aria-label="Used: 41% used"/);
  assert.match(html, /--c:var\(--st-blocked\)/);
});

test("quotaRows escapes labels and times, and draws nothing without bars", () => {
  assert.equal(quotaRows([]), "");
  assert.equal(quotaRows(null), "");
  const html = quotaRows([{ label: "<b>", pct: 1, tone: "ok", resetLabel: "<i>", left: "<u>" }]);
  assert.doesNotMatch(html, /<b>/);
  assert.match(html, /<span class="ql">&lt;b&gt;<\/span>/);
  assert.match(html, /title="1% used, resets &lt;i&gt;"/);
  assert.match(html, /<span class="qr">&lt;u&gt;<\/span>/);
});
