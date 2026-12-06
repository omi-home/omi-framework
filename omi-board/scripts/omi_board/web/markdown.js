// Tiny markdown → HTML for the Docs tab. Everything is escaped first; only the tags built here are emitted.
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// A relative first char ([A-Za-z0-9_-]) may still open a scheme (javascript:), so a colon before any / ? # is refused.
const SAFE_URL = /^(https?:\/\/|[#\/.?]|[A-Za-z0-9_-][^:\/?#]*($|[\/?#]))/i;

function inline(text) {
  const codes = [];
  // Code spans are lifted out first so their content is not formatted; placeholders use a control char.
  let s = esc(text).replace(/`([^`]+)`/g, (_, c) => `\u0001${codes.push(`<code>${c}</code>`) - 1}\u0001`);
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, label, url) =>
    SAFE_URL.test(url) && !/[\x00-\x1f]/.test(url)   // http(s), anchor, query or relative; never javascript: and the like
      ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>` : m);
  return s.replace(/\u0001(\d+)\u0001/g, (_, i) => codes[i]);
}

const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
const isRule = (line) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line);
const BLOCK = /^(#{1,4}\s|```|\s*[-*]\s|\s*\d+\.\s|\s*\|)/;

export function render(md) {
  const lines = String(md ?? "").replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    let m;
    if (!line.trim()) { i++; continue; }
    if (/^```/.test(line)) {
      const body = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) body.push(lines[i]);
      i++;
      out.push(`<pre><code>${esc(body.join("\n"))}</code></pre>`);
    } else if ((m = /^(#{1,4})\s+(.*)$/.exec(line))) {
      out.push(`<h${m[1].length}>${inline(m[2].trim())}</h${m[1].length}>`);
      i++;
    } else if (/^\s*[-*]\s/.test(line) || /^\s*\d+\.\s/.test(line)) {
      const ordered = /^\s*\d+\./.test(line), items = [];
      const re = ordered ? /^\s*\d+\.\s+(.*)$/ : /^\s*[-*]\s+(.*)$/;
      for (; i < lines.length && (m = re.exec(lines[i])); i++) {
        const task = /^\[([ xX])\]\s+(.*)$/.exec(m[1]);
        items.push(task
          ? `<li><input type="checkbox" disabled${task[1] === " " ? "" : " checked"}> ${inline(task[2])}</li>`
          : `<li>${inline(m[1])}</li>`);
      }
      out.push(`<${ordered ? "ol" : "ul"}>${items.join("")}</${ordered ? "ol" : "ul"}>`);
    } else if (line.includes("|") && i + 1 < lines.length && isRule(lines[i + 1])) {
      const head = cells(line).map((c) => `<th>${inline(c)}</th>`).join("");
      const rows = [];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) {
        rows.push(`<tr>${cells(lines[i]).map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`);
      }
      out.push(`<table><thead><tr>${head}</tr></thead><tbody>${rows.join("")}</tbody></table>`);
    } else {
      const para = [line.trim()];
      for (i++; i < lines.length && lines[i].trim() && !BLOCK.test(lines[i]); i++) para.push(lines[i].trim());
      out.push(`<p>${inline(para.join(" "))}</p>`);
    }
  }
  return out.join("");
}
