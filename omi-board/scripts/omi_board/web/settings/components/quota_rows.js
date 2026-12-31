// Quota rows shared by the Settings cards and the right rail.
import { esc } from "../../shared/model/html.js";
import { TONE } from "../model/settings_model.js";

export function quotaRows(bars) {
  if (!bars || !bars.length) return "";
  const rows = bars.map((b) => {
    const tip = b.resetLabel ? `${b.pct}% used, resets ${b.resetLabel}` : `${b.pct}% used`;
    return `<div class="qrow" title="${esc(tip)}"><span class="ql">${esc(b.label)}</span><span class="qt" role="img" aria-label="${esc(`${b.label}: ${b.pct}% used`)}"><i style="width:${b.pct}%;--c:${TONE[b.tone]}"></i></span><b class="${b.tone}">${b.pct}%</b><span class="qr">${esc(b.left || "")}</span></div>`;
  }).join("");
  return `<div class="qrows">${rows}</div>`;
}
