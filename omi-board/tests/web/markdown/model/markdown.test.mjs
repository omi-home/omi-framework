import test from "node:test";
import assert from "node:assert/strict";
import { render } from "../../../../scripts/omi_board/web/markdown/model/markdown.js";

test("headings and paragraphs", () => {
  assert.equal(render("# Title\n\ntext **bold** and `code`"), "<h1>Title</h1><p>text <strong>bold</strong> and <code>code</code></p>");
  assert.match(render("#### Four"), /<h4>Four<\/h4>/);
});

test("lists and checkboxes", () => {
  assert.equal(render("- a\n- b"), "<ul><li>a</li><li>b</li></ul>");
  assert.equal(render("1. a\n2. b"), "<ol><li>a</li><li>b</li></ol>");
  const html = render("- [ ] todo\n- [x] done");
  assert.match(html, /<input type="checkbox" disabled> todo/);
  assert.match(html, /<input type="checkbox" disabled checked> done/);
});

test("table", () => {
  const html = render("| A | B |\n|---|---|\n| 1 | 2 |");
  assert.equal(html, "<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody></table>");
});

test("code fence keeps content literal", () => {
  assert.equal(render("```js\nlet a = 1 < 2;\n# not heading\n```"), "<pre><code>let a = 1 &lt; 2;\n# not heading</code></pre>");
});

test("links allow only http(s), relative and anchors", () => {
  assert.match(render("[x](https://a.b/c)"), /<a href="https:\/\/a.b\/c"[^>]*>x<\/a>/);
  assert.doesNotMatch(render("[x](javascript:alert(1))"), /<a /);
  assert.doesNotMatch(render("[x](\u0002javascript:alert(1))"), /href/);
  assert.doesNotMatch(render("[x](java\tscript:alert(1))"), /href/);
  for (const url of ["#top", "/a", "./b.md", "?q=1", "docs/a.md", "http://a.b"]) {
    assert.match(render(`[x](${url})`), /<a href=/, url);
  }
});

test("raw HTML is escaped", () => {
  const html = render("<script>alert(1)</script>\n\n# <img src=x onerror=1>\n\n- <b>x</b>\n\n`<i>`");
  assert.doesNotMatch(html, /<script|<img|<b>|<i>/);
  assert.match(html, /&lt;script&gt;/);
});
