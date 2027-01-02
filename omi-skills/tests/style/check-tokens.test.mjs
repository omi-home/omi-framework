import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { after, describe, it } from "node:test";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const TEMPLATE = join(here, "..", "..", "templates", "style", "check-tokens.mjs");
const folders = [];

function temporary(prefix) {
  const folder = mkdtempSync(prefix);
  folders.push(folder);
  return folder;
}

// Node looks for the parser from the script's folder upwards, so the copy lies beside node_modules.
const script = join(temporary(join(here, ".tmp-")), "check-tokens.mjs");
copyFileSync(TEMPLATE, script);

after(() => {
  for (const folder of folders) rmSync(folder, { recursive: true, force: true });
});

function write(folder, files) {
  for (const [name, text] of Object.entries(files)) {
    const file = join(folder, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, text);
  }
}

/** Run the script in a new app that holds `files`. */
function run(files, args = [".", "styles/tokens.css"], path = script) {
  const app = temporary(join(tmpdir(), "omi-tokens-"));
  write(app, files);
  return new Promise((done) => {
    execFile(process.execPath, [path, ...args], { cwd: app, encoding: "utf8" }, (error, stdout, stderr) => {
      done({ status: error ? error.code : 0, stdout: stdout.replaceAll("\\", "/"), stderr });
    });
  });
}

const contains = (text, part) => assert.ok(text.includes(part), `no ${part} in: ${text}`);

/** One test per row; `%s` in the name is the row's first value. */
const each = (rows) => (name, check) => {
  for (const row of rows) {
    const values = [row].flat();
    it(name.replace("%s", () => values[0]), () => check(...values));
  }
};

describe("check-tokens", { concurrency: true }, () => {
  it("refuses a raw colour in a css file with its file and line", async () => {
    const result = await run({ "app.css": ".a { color: #ff0000; }\n" });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "app.css:1:");
    contains(result.stdout, "raw colour: use a token");
    contains(result.stdout, "1 style values outside the tokens");
  });

  it("refuses a Tailwind palette colour", async () => {
    const result = await run({ "view.tsx": 'const x = <div className="bg-red-500" />;\n' });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "view.tsx:1:");
    contains(result.stdout, "Tailwind palette colour: use a token");
  });

  it("refuses a one-off size", async () => {
    const result = await run({ "view.tsx": 'const x = <div className="w-[13px]" />;\n' });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "view.tsx:1:");
    contains(result.stdout, "one-off size: use the scale or name it in styles/tokens.css");
  });

  it("refuses an inline style with a property key", async () => {
    const result = await run({ "view.tsx": "const x = <div style={{ color: x }} />;\n" });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "view.tsx:1:");
    contains(result.stdout, "inline style");
  });

  it("passes a style with only CSS variable keys", async () => {
    const result = await run({ "view.tsx": 'const x = <div style={{ "--i": n }} />;\n' });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("passes a token utility class and a full width class", async () => {
    const result = await run({ "view.tsx": 'const x = <div className="bg-brand w-full" />;\n' });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("passes a raw colour marked with tokens-ok and a reason", async () => {
    const result = await run({ "view.tsx": "const x = '#ff0000'; // tokens-ok: Google brand colours\n" });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a raw colour marked tokens-ok without a reason", async () => {
    const result = await run({ "view.tsx": "const x = '#ff0000'; // tokens-ok:\n" });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "raw colour: use a token");
  });

  it("skips styles/tokens.css and test files", async () => {
    const result = await run({
      "styles/tokens.css": ":root { --bg: #ff0000; }\n",
      "view.test.tsx": 'const x = <div className="bg-red-500" style={{ color: x }} />;\n',
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a hex colour in a css rule with its file and line", async () => {
    const result = await run({ "app.css": ".a{color:#ff0000}\n" });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "app.css:1:");
    contains(result.stdout, "raw colour: use a token");
  });

  each([
    "red",
    "hwb(0 0% 0%)",
    "lab(50% 20 30)",
    "lch(50% 20 30)",
    "oklab(0.5 0.1 0.1)",
    "oklch(0.5 0.1 30)",
    "color(display-p3 1 0 0)",
  ])("refuses the raw colour %s in a css colour property", async (value) => {
    const result = await run({ "app.css": `.a { color: ${value}; }\n` });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "app.css:1:");
    contains(result.stdout, "raw colour: use a token");
  });

  each([
    '<div className="bg-[red]" />',
    '<div className="bg-[#ff0000]" />',
    '<path fill="red" />',
    '<path stroke="red" />',
    '<stop stopColor="red" />',
  ])("refuses the raw colour in %s", async (source) => {
    const result = await run({ "view.tsx": `${source}\n` });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "view.tsx:1:");
    contains(result.stdout, "raw colour: use a token");
  });

  each(["w-[37vw]", "h-[50dvh]", "w-[37%]", "h-[3svh]", "text-[1.3em]", "grid-cols-[1fr_200px]", "p-[0_13px]"])(
    "refuses the one-off size %s", async (className) => {
      const result = await run({ "view.tsx": `<div className="${className}" />\n` });
      assert.equal(result.status, 1, result.stdout);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "one-off size");
    },
  );

  it("passes the whole screen less a step of the scale, and refuses another calc size", async () => {
    const ok = await run({
      "view.tsx": '<div className="max-h-[calc(100dvh-(--spacing(6)))] w-[calc(100vw-(--spacing(6)))]" />\n',
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const bad = await run({ "view.tsx": '<div className="h-[calc(50dvh-10px)]" />\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "view.tsx:1:");
    contains(bad.stdout, "one-off size");
  });

  it("refuses a raw size in a css size property", async () => {
    const result = await run({ "app.css": ".a { width: 13px; }\n" });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "app.css:1:");
    contains(result.stdout, "one-off size");
  });

  it("leaves 0, percentages, fr, env(...) and keyframes free in css", async () => {
    const result = await run({
      "app.css": ".a { width: 40%; padding: 0; margin: 0px; grid-template-columns: 5fr 7fr; height: env(safe-area-inset-bottom, 13px); }\n@keyframes rise { from { width: 14px; } }\n",
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a named inline style and passes variable keys with a cast", async () => {
    const bad = await run({ "view.tsx": "const x = <div style={S} />;\n" });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "view.tsx:1:");
    contains(bad.stdout, "inline style");
    for (const source of [
      'const x = <div style={{ "--i": n }} />;\n',
      'const x = <div style={{ "--i": n } as CSSProperties} />;\n',
    ]) {
      const ok = await run({ "view.tsx": source });
      assert.equal(ok.status, 0, ok.stdout);
      contains(ok.stdout, "tokens: ok");
    }
  });

  it("passes a raw colour in a mask with a reason", async () => {
    const result = await run({
      "app.css": ".a { background: linear-gradient(#000 0 0); } /* tokens-ok: a mask */\n",
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("passes colour words in text, comments, names and in a mask", async () => {
    const result = await run({
      "view.tsx": "const red = 'red'; // red\nconst x = <p>red</p>;\nconst y = <mask><rect fill=\"black\" stroke=\"none\" /></mask>;\nconst z = <path fill=\"transparent\" stroke=\"currentColor\" />;\n",
      "app.css": ".a { background: inherit; mask-image: linear-gradient(black, transparent); }\n",
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a raw size after a css comment and passes commented-out values", async () => {
    const bad = await run({ "app.css": ".a { /* note: wide */ width: 13px; }\n" });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "app.css:1:");
    contains(bad.stdout, "one-off size");
    const ok = await run({ "app.css": "/* width: 13px */\n/* color: red; */\n" });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
  });

  it("refuses a block tokens-ok mark without a reason", async () => {
    const css = await run({ "app.css": ".a { color: #ff0000; } /* tokens-ok: */\n" });
    assert.equal(css.status, 1, css.stdout);
    contains(css.stdout, "app.css:1:");
    const jsx = await run({ "view.tsx": "const x = '#ff0000'; {/* tokens-ok: */}\n" });
    assert.equal(jsx.status, 1, jsx.stdout);
    contains(jsx.stdout, "view.tsx:1:");
    const good = await run({ "view.tsx": "const x = '#ff0000'; {/* tokens-ok: Google brand colours */}\n" });
    assert.equal(good.status, 0, good.stdout);
    contains(good.stdout, "tokens: ok");
  });

  it("blanks the whole prelude of media, supports and container rules", async () => {
    const result = await run({
      "app.css": "@media screen and (max-width: 600px) { .a { color: var(--ink) } }\n@container side (min-width: 400px) { .a { padding: 0 } }\n@supports (display: grid) and (width: 13px) { .a { color: var(--ink) } }\n",
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("applies the mask exemption only to colours inside <mask>", async () => {
    const css = await run({ "app.css": ".a { background: white; mask-image: none; }\n" });
    assert.equal(css.status, 1, css.stdout);
    contains(css.stdout, "raw colour: use a token");
    const cls = await run({ "view.tsx": '<div className="mask-none bg-[white]" />\n' });
    assert.equal(cls.status, 1, cls.stdout);
    contains(cls.stdout, "raw colour: use a token");
    const svg = await run({ "view.tsx": '<mask>\n  <rect fill="white" />\n</mask>\n' });
    assert.equal(svg.status, 0, svg.stdout);
    contains(svg.stdout, "tokens: ok");
  });

  it("passes a multi-line cast after a trailing comma in an inline style", async () => {
    const ok = await run({ "view.tsx": 'const x = <div style={{\n  "--i": n,\n} as CSSProperties} />;\n' });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const bad = await run({ "view.tsx": 'const x = <div style={{ "--i": n } notAType} />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "inline style");
  });

  it("finds the mask by its element, also below a marked line", async () => {
    const mark = "const a = '#ff0000'; // tokens-ok: a brand colour with a long reason\n";
    const ok = await run({ "view.tsx": `${mark}const x = <mask>\n  <rect fill="white" />\n</mask>;\n` });
    assert.equal(ok.status, 0, ok.stdout);
    const bad = await run({ "view.tsx": `${mark}const x = <svg><mask>\n<rect fill="white" />\n</mask>\n<path fill="white" /></svg>;\n` });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, 'view.tsx:5: fill="white": raw colour: use a token');
    contains(bad.stdout, "1 style values outside the tokens");
  });

  it("frees only black and white inside a mask", async () => {
    const bad = await run({ "view.tsx": 'const x = <mask><rect fill="red" stroke="#ff0000" /></mask>;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, 'view.tsx:1: fill="red": raw colour: use a token');
    contains(bad.stdout, "view.tsx:1: #ff0000: raw colour: use a token");
    const ok = await run({ "view.tsx": 'const x = <mask><rect fill="white" stroke="black" /></mask>;\n' });
    assert.equal(ok.status, 0, ok.stdout);
  });

  it("reads a colour name a fill can result in, not one it is compared with", async () => {
    for (const value of ['tone === "red" ? "none" : "currentColor"', 'tone === "red" && "none"']) {
      const ok = await run({ "view.tsx": `const x = <path fill={${value}} />;\n` });
      assert.equal(ok.status, 0, ok.stdout);
    }
    const bad = await run({ "view.tsx": 'const x = <path fill={on && "red"} />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, 'view.tsx:1: fill="red": raw colour: use a token');
  });

  each(['S || { "--i": n }', 'on ? S : { "--i": n }', '{ ...S, "--i": n }', '{ "color": x }'])("refuses the inline style %s", async (style) => {
    const result = await run({ "view.tsx": `const x = <div style={${style}} />;\n` });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, "view.tsx:1: style={: inline style: use a CSS variable key");
  });

  it("excuses only the node a mark stands on", async () => {
    const style = "const x = <div style={{ color: x } as CSSProperties}>";
    const bad = await run({ "view.tsx": `${style}\n  <Logo /> {/* tokens-ok: logo */}\n</div>;\n` });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "view.tsx:1: style={: inline style");
    const ok = await run({ "view.tsx": `${style} {/* tokens-ok: logo */}\n</div>;\n` });
    assert.equal(ok.status, 0, ok.stdout);
    const fill = await run({ "view.tsx": 'const x = <path fill="red" />; // tokens-ok: logo\n' });
    assert.equal(fill.status, 0, fill.stdout);
    const part = await run({ "view.tsx": "const x = `w-[13px] ${\n  n\n}`; // tokens-ok: a count\n" });
    assert.equal(part.status, 1, part.stdout);
    contains(part.stdout, "view.tsx:1: -[13px]: one-off size");
  });

  it("passes a cast to a type with a union, also in parentheses", async () => {
    for (const style of ['{ "--i": n } as Record<string, string | number>', '({ "--i": n } as CSSProperties)']) {
      const result = await run({ "view.tsx": `const x = <div style={${style}} />;\n` });
      assert.equal(result.status, 0, result.stdout);
    }
  });

  each([
    [".a { color: red !important; }", "color: red !important"],
    [`.a { background-image: url('data:image/svg+xml,<svg><path fill="red"/></svg>'); }`, 'fill="red"'],
  ])("refuses the colour name in the css rule %s", async (rule, matched) => {
    const result = await run({ "app.css": `${rule}\n` });
    assert.equal(result.status, 1, result.stdout);
    contains(result.stdout, `app.css:1: ${matched}: raw colour: use a token`);
  });

  it("reads template parts, and colour names a fill can result in", async () => {
    const template = await run({ "view.tsx": "const x = `p-2\n  w-[calc(${n}*13px)] ${on} bg-red-500`;\n" });
    contains(template.stdout, "view.tsx:2: -[calc(");
    contains(template.stdout, "view.tsx:2: bg-red-500: Tailwind palette colour");
    for (const value of ['on ? "red" : "none"', 'colour ?? "red"']) {
      const fill = await run({ "view.tsx": `const x = <path fill={${value}} />;\n` });
      assert.equal(fill.status, 1, fill.stdout);
      contains(fill.stdout, 'view.tsx:1: fill="red": raw colour: use a token');
    }
  });

  it("passes raw values in text between tags and in comments", async () => {
    const result = await run({ "view.tsx": "// #ff0000 w-[13px]\nconst x = <p>#ff0000 bg-red-500 style=&#123;</p>;\n" });
    assert.equal(result.status, 0, result.stdout);
  });

  each(["[width:13px]", "md:[margin-top:13px]", "[padding:0_13px]"])(
    "refuses the arbitrary property size %s", async (className) => {
      const result = await run({ "view.tsx": `const x = <div className="${className}" />;\n` });
      assert.equal(result.status, 1, result.stdout);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "one-off size: use the scale or name it in styles/tokens.css");
    },
  );

  each(["[color:red]", "hover:[background:#ff0000]"])(
    "refuses the arbitrary property colour %s", async (className) => {
      const result = await run({ "view.tsx": `const x = <div className="${className}" />;\n` });
      assert.equal(result.status, 1, result.stdout);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "raw colour: use a token");
    },
  );

  each(["[--i:1]", "[mask-type:luminance]", "[&:hover]:underline"])(
    "passes the arbitrary property %s", async (className) => {
      const result = await run({ "view.tsx": `const x = <div className="${className}" />;\n` });
      assert.equal(result.status, 0, result.stdout);
      contains(result.stdout, "tokens: ok");
    },
  );

  each(['<Plus color="red" />', '<feFlood floodColor="red" />'])(
    "refuses the raw colour in %s", async (source) => {
      const result = await run({ "view.tsx": `const x = ${source};\n` });
      assert.equal(result.status, 1, result.stdout);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "raw colour: use a token");
    },
  );

  it("passes the colour attribute currentColor", async () => {
    const result = await run({ "view.tsx": 'const x = <Plus color="currentColor" />;\n' });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a colour word anywhere in a css value, once per line", async () => {
    for (const rule of [
      "border: thin solid red",
      "box-shadow: 0 0 red",
      "background: linear-gradient(red, blue)",
      "background-image: linear-gradient(red, blue)",
      "text-shadow: 0 0 red",
      "filter: drop-shadow(0 0 red)",
      "outline: thin solid red",
    ]) {
      const result = await run({ "app.css": `.a { ${rule}; }\n` });
      assert.equal(result.status, 1, `${rule}: ${result.stdout}`);
      contains(result.stdout, "app.css:1:");
      contains(result.stdout, "raw colour: use a token");
      contains(result.stdout, "1 style values outside the tokens");
    }
  });

  it("refuses a colour word in an arbitrary property and a gradient class", async () => {
    for (const className of ["[border:thin_solid_red]", "bg-[linear-gradient(red,blue)]"]) {
      const result = await run({ "view.tsx": `const x = <div className="${className}" />;\n` });
      assert.equal(result.status, 1, `${className}: ${result.stdout}`);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "raw colour: use a token");
      contains(result.stdout, "1 style values outside the tokens");
    }
  });

  it("refuses a colour word in scrollbar, text-decoration, column-rule and custom properties", async () => {
    for (const rule of [
      "scrollbar-color: red blue",
      "text-decoration: underline red",
      "column-rule: thin solid red",
      "--shade: red",
      "--shade2: red",
    ]) {
      const result = await run({ "app.css": `.a { ${rule}; }\n` });
      assert.equal(result.status, 1, `${rule}: ${result.stdout}`);
      contains(result.stdout, `app.css:1: ${rule}: raw colour: use a token`);
    }
  });

  it("refuses a colour word in a custom property class and a variable inline style", async () => {
    const cls = await run({ "view.tsx": 'const x = <div className="[--shade2:red]" />;\n' });
    assert.equal(cls.status, 1, cls.stdout);
    contains(cls.stdout, "view.tsx:1: [--shade2:red]: raw colour: use a token");
    const style = await run({ "view.tsx": 'const x = <div style={{ "--shade": "red" }} />;\n' });
    assert.equal(style.status, 1, style.stdout);
    contains(style.stdout, "view.tsx:1:");
    contains(style.stdout, "raw colour: use a token");
  });

  it("passes variable inline styles with a number or a variable value", async () => {
    for (const source of [
      'const x = <div style={{ "--i": n }} />;\n',
      'const x = <div style={{ "--shade": "var(--line2)" }} />;\n',
    ]) {
      const result = await run({ "view.tsx": source });
      assert.equal(result.status, 0, `${source.trim()}: ${result.stdout}`);
      contains(result.stdout, "tokens: ok");
    }
  });

  it("passes free keywords and non-colour custom property values", async () => {
    const result = await run({
      "app.css": ".a { scrollbar-color: var(--line) transparent; --turn: 0deg; --label: 'red'; }\n",
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("refuses a one-off size in the wider unit list and the box size properties", async () => {
    for (const rule of [
      "width: 50vmin",
      "width: 13in",
      "flex-basis: 13px",
      "inline-size: 13px",
      "min-block-size: 13px",
      "max-inline-size: 13px",
    ]) {
      const result = await run({ "app.css": `.a { ${rule}; }\n` });
      assert.equal(result.status, 1, `${rule}: ${result.stdout}`);
      contains(result.stdout, `app.css:1: ${rule}: one-off size`);
    }
  });

  it("refuses a one-off size in the wider unit list in a class", async () => {
    for (const className of ["w-[50vmin]", "w-[13cqw]", "w-[1lh]"]) {
      const result = await run({ "view.tsx": `const x = <div className="${className}" />;\n` });
      assert.equal(result.status, 1, `${className}: ${result.stdout}`);
      contains(result.stdout, "view.tsx:1:");
      contains(result.stdout, "one-off size");
    }
  });

  it("passes token variables, transition property lists and url() colours", async () => {
    const result = await run({
      "app.css": ".a { border: thin solid var(--red); box-shadow: 0 0 var(--shade); }\n",
      "view.tsx": 'const x = <div className="transition-[color,transform] bg-[url(/red.png)]" />;\n',
    });
    assert.equal(result.status, 0, result.stdout);
    contains(result.stdout, "tokens: ok");
  });

  it("keeps only black and white in mask properties and mask classes", async () => {
    const ok = await run({
      "app.css": ".a { mask-image: linear-gradient(black, transparent); }\n",
      "view.tsx": 'const x = <div className="mask-[linear-gradient(black,transparent)]" />;\n',
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const badCss = await run({ "app.css": ".a { mask-image: linear-gradient(red, transparent); }\n" });
    assert.equal(badCss.status, 1, badCss.stdout);
    contains(badCss.stdout, "raw colour: use a token");
    const badClass = await run({ "view.tsx": 'const x = <div className="mask-[linear-gradient(red,transparent)]" />;\n' });
    assert.equal(badClass.status, 1, badClass.stdout);
    contains(badClass.stdout, "raw colour: use a token");
  });

  it("reads template parts in the value of a variable inline style", async () => {
    const bad = await run({ "view.tsx": 'const x = <div style={{ "--shade": `linear-gradient(red, ${end})` }} />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "view.tsx:1:");
    contains(bad.stdout, "raw colour: use a token");
    for (const source of [
      'const x = <div style={{ "--shade": `var(--${name})` }} />;\n',
      'const x = <div style={{ "--w": `${n}%` }} />;\n',
    ]) {
      const ok = await run({ "view.tsx": source });
      assert.equal(ok.status, 0, `${source.trim()}: ${ok.stdout}`);
      contains(ok.stdout, "tokens: ok");
    }
  });

  it("does not read a selector as a declaration", async () => {
    const ok = await run({
      "app.css": ".border-glow:hover .gold { top: 0; }\n.a { .border-glow:hover .gold { padding: 0; } }\n",
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
  });

  it("keeps black and white in a mask class with an important marker", async () => {
    const ok = await run({
      "view.tsx": 'const x = <div className="!mask-[linear-gradient(black,transparent)] hover:!mask-[linear-gradient(black,transparent)]" />;\n',
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const bad = await run({ "view.tsx": 'const x = <div className="!bg-[red]" />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "view.tsx:1:");
    contains(bad.stdout, "raw colour: use a token");
  });

  it("reports one wrong colour once in @apply and in an arbitrary property class", async () => {
    const css = await run({ "app.css": "@apply text-[color:red];\n" });
    assert.equal(css.status, 1, css.stdout);
    assert.equal(css.stdout, `app.css:1: [color:red]: raw colour: use a token\n1 style values outside the tokens\n`);
    const cls = await run({ "view.tsx": 'const x = <div className="[border:thin_solid_red]" />;\n' });
    assert.equal(cls.status, 1, cls.stdout);
    assert.equal(cls.stdout, `view.tsx:1: [border:thin_solid_red]: raw colour: use a token\n1 style values outside the tokens\n`);
  });

  it("counts a tokens-ok mark anywhere in a multi-line declaration", async () => {
    const ok = await run({ "app.css": ".a { box-shadow:\n 0 0 5px red; /* tokens-ok: a drawing */\n}\n" });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const bad = await run({ "app.css": ".a { box-shadow:\n 0 0 red; /* tokens-ok: */\n}\n" });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "app.css:1: box-shadow: 0 0 red: raw colour: use a token");
    contains(bad.stdout, "1 style values outside the tokens");
  });

  it("refuses a colour word with !important in a colour property", async () => {
    for (const rule of ["color: red !important", "border: thin solid red !important"]) {
      const result = await run({ "app.css": `.a { ${rule}; }\n` });
      assert.equal(result.status, 1, `${rule}: ${result.stdout}`);
      contains(result.stdout, `app.css:1: ${rule}: raw colour: use a token`);
      contains(result.stdout, "1 style values outside the tokens");
    }
  });

  it("skips the arbitrary colour check only for a colour property name", async () => {
    const bad = await run({ "view.tsx": 'const x = <div className="bg-[image:linear-gradient(red,blue)]" />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    assert.equal(bad.stdout, `view.tsx:1: -[image:linear-gradient(red,blue)]: raw colour: use a token\n1 style values outside the tokens\n`);
    const ok = await run({
      "view.tsx": 'const x = <div className="mask-[image:linear-gradient(black,transparent)] bg-[image:var(--shade)]" />;\n',
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
  });

  it("reads a template value as one string with a stand-in for each expression", async () => {
    const ok = await run({
      "view.tsx": 'const x = <div style={{ "--img": `url(/${dir}/red.png)` }} />;\nconst y = <path fill={`red${x}`} />;\n',
    });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
    const bad = await run({ "view.tsx": 'const x = <div style={{ "--shade": `linear-gradient(red, ${end})` }} />;\n' });
    assert.equal(bad.status, 1, bad.stdout);
    contains(bad.stdout, "raw colour: use a token");
  });

  it("blanks an @apply without a semicolon before the closing brace", async () => {
    const result = await run({ "app.css": ".a { @apply text-[color:red] }\n" });
    assert.equal(result.status, 1, result.stdout);
    assert.equal(result.stdout, `app.css:1: [color:red]: raw colour: use a token\n1 style values outside the tokens\n`);
  });

  it("does not count a mark after the closing brace for the declaration above", async () => {
    const bad = await run({ "app.css": ".a { color: red\n} /* tokens-ok: a reason */\n" });
    assert.equal(bad.status, 1, bad.stdout);
    assert.equal(bad.stdout, `app.css:1: color: red: raw colour: use a token\n1 style values outside the tokens\n`);
    const ok = await run({ "app.css": ".a { color: red; /* tokens-ok: a reason */ }\n" });
    assert.equal(ok.status, 0, ok.stdout);
    contains(ok.stdout, "tokens: ok");
  });

  /** The whole output for one file: each expected line once, and nothing else. */
  const only = (name, lines) =>
    [...lines.map((line) => `${name}:1: ${line}`), `${lines.length} style values outside the tokens`, ""].join("\n");
  const SIZE = "one-off size: use the scale or name it in styles/tokens.css";
  const COLOUR = "raw colour: use a token";
  const PALETTE = "Tailwind palette colour: use a token";

  each([
    "font: 400 13px/1.5 var(--font-sans)", "line-height: 13px", "letter-spacing: 1px", "border-width: 13px",
    "flex: 0 0 130px", "grid-template-rows: 13px", "--w: 13px", "--lineW: 13px", "--w: var(--x, 13px)",
  ])("refuses the length in the css rule %s once", async (rule) => {
    const result = await run({ "app.css": `.a { ${rule}; }\n` });
    assert.equal(result.stdout, only("app.css", [`${rule}: ${SIZE}`]));
    assert.equal(result.status, 1, result.stdout);
  });

  it("gives a length and a colour word of one declaration a line each", async () => {
    const result = await run({ "app.css": ".a { border: 1px solid red; }\n" });
    assert.equal(result.stdout, only("app.css", [`border: 1px solid red: ${COLOUR}`, `border: 1px solid red: ${SIZE}`]));
  });

  each([
    ['<div className="[letter-spacing:13px]" />', `[letter-spacing:13px]: ${SIZE}`],
    ['<div style={{ "--w": "13px" }} />', `--w: "13px": ${SIZE}`],
    ['<div className="text-[length:13px]" />', `-[length:13px]: ${SIZE}`],
    ['<div className="text-[width:13px]" />', `[width:13px]: ${SIZE}`],
    ['<div className="border-t-red-500" />', `border-t-red-500: ${PALETTE}`],
    ['<div className="outline-red-500" />', `outline-red-500: ${PALETTE}`],
    ['<div className="shadow-red-500/50" />', `shadow-red-500: ${PALETTE}`],
    ['<div className="hover:divide-slate-200" />', `divide-slate-200: ${PALETTE}`],
    ['<div className="ring-offset-sky-950" />', `ring-offset-sky-950: ${PALETTE}`],
    ['<div className="bg-[var(--color-red-500)]" />', `--color-red-500: ${PALETTE}`],
    ['<div className="bg-(--color-red-50)" />', `--color-red-50: ${PALETTE}`],
    ['<div className="bg-mauve-500" />', `bg-mauve-500: ${PALETTE}`],
    ['<div className="bg-[var(--color-taupe-200)]" />', `--color-taupe-200: ${PALETTE}`],
    ['<motion.i animate={{ color: "red" }} />', `color: "red": ${COLOUR}`],
    ['<motion.i initial={{ color: on ? "red" : "inherit" }} />', `color: "red": ${COLOUR}`],
    ['<motion.i exit={{ color: ["inherit", "red"] }} />', `color: "red": ${COLOUR}`],
    ['<motion.i variants={{ on: { color: "red" } }} />', `color: "red": ${COLOUR}`],
    ['<motion.i variants={{ on: (n) => ({ color: "red" }) }} />', `color: "red": ${COLOUR}`],
    ['<motion.i whileHover={{ backgroundColor: "#f00" }} />', `#f00: ${COLOUR}`],
    ['<motion.i whileTap={{ backgroundColor: "red" }} />', `backgroundColor: "red": ${COLOUR}`],
  ])("refuses %s once", async (source, line) => {
    const result = await run({ "view.tsx": `const x = ${source};\n` });
    assert.equal(result.stdout, only("view.tsx", [line]));
    assert.equal(result.status, 1, result.stdout);
  });

  it("refuses every colour family of Tailwind's default theme", async () => {
    const families = ("slate gray zinc neutral stone red orange amber yellow lime green emerald teal cyan sky blue indigo "
      + "violet purple fuchsia pink rose mauve olive mist taupe").split(" ");
    const result = await run({ "view.tsx": `${families.map((family) => `<div className="bg-${family}-500" />`).join("\n")}\n` });
    assert.equal(result.status, 1, result.stdout);
    for (const family of families) {
      contains(result.stdout, `bg-${family}-500: Tailwind palette colour: use a token`);
    }
    contains(result.stdout, `${families.length} style values outside the tokens`);
  });

  each([
    '<motion.i animate={{ x: "100%" }} />',
    '<motion.i animate={{ x: "13px" }} />',
    '<motion.i initial={{ y: -50 }} />',
    '<motion.i animate="red" variants={{ red: { opacity: 1 } }} />',
    '<motion.i animate={{ gridArea: "tan", maskImage: "linear-gradient(black, transparent)" }} />',
    '<motion.i animate={{ color: "red" }} /> // tokens-ok: a brand colour',
    '<div style={{ "--w": `${n}px` }} />',
    '<div style={{ "--d": "1.5s" }} />',
    '<div className="mask-[image:linear-gradient(black,transparent)]" />',
    '<div className="border-white text-black shadow-black/50 bg-[var(--color-white)]" />',
    '<div className="bg-[url(/icons/dot-red-500.png)]" />',
  ])("passes %s", async (source) => {
    const result = await run({ "view.tsx": `const x = ${source};\n` });
    assert.equal(result.stdout, "tokens: ok\n");
  });

  each([
    "animation: gold 1s", "-webkit-animation: gold 1s", "transition-property: color", "transition: tan 1s",
    "view-transition-name: tan", "grid-area: tan", "container: tan / inline-size", "counter-reset: tan",
    "font-family: tan", "list-style: tan", "will-change: tan", 'content: "red"', 'content: "a; b: 13px red"',
    "font: 400 var(--text-base)/1.5 var(--font-sans)", "-webkit-text-stroke: var(--line)",
    "-webkit-mask-image: linear-gradient(black, transparent)", "background: url(/13px/red.png)",
    "scroll-margin: env(safe-area-inset-top, 13px)",
  ])("passes the css rule %s", async (rule) => {
    const result = await run({ "app.css": `.a { ${rule}; }\n` });
    assert.equal(result.stdout, "tokens: ok\n");
  });

  it("refuses a colour word in a property no list names", async () => {
    const result = await run({ "app.css": ".a { -webkit-text-stroke: 0 red; }\n" });
    assert.equal(result.stdout, only("app.css", [`-webkit-text-stroke: 0 red: ${COLOUR}`]));
  });

  const RAW = ".a { color: #ff0000; }\n";

  it("reads no folder without source of the app", async () => {
    const result = await run({
      ".next/app.css": RAW, "dist/app.css": RAW, "e2e/app.css": RAW, "public/sw.js": 'const x = "#ff0000";\n',
      "scripts/x.js": 'const x = "#ff0000";\n', "a/node_modules/x.css": RAW, "a/build/x.css": RAW, "a/out/x.css": RAW,
      "a/coverage/x.css": RAW, "a/tests/x.css": RAW, "a/test/x.css": RAW, "a/__tests__/x.css": RAW, "a/.cache/x.css": RAW,
    });
    assert.equal(result.stdout, "tokens: ok\n");
  });

  it("reads scripts and public below the app's root, and names that only start like a folder left out", async () => {
    const names = ["a/public/x.css", "a/scripts/x.css", "a/testing/x.css", "distance/x.css"];
    const result = await run(Object.fromEntries(names.map((name) => [name, RAW])));
    for (const name of names) contains(result.stdout, `${name}:1: #ff0000`);
    const source = await run({ "src/public/x.css": RAW }, ["src", "src/styles/tokens.css"]);
    contains(source.stdout, "src/public/x.css:1: #ff0000");
  });

  each(["OrderList.jsx", "OrderList.js", "OrderList.tsx"])("refuses a raw colour in the JSX of %s", async (name) => {
    const result = await run({ [name]: '<div className="bg-[#ff0000]" />\n' });
    assert.equal(result.stdout, only(name, [`#ff0000: ${COLOUR}`]));
    assert.equal(result.status, 1);
  });

  it("reads a type assertion in a .ts file as no JSX", async () => {
    const result = await run({ "view.ts": 'const x = <string>"#ff0000";\n' });
    assert.equal(result.stdout, only("view.ts", [`#ff0000: ${COLOUR}`]));
  });

  each(["test.js", "test.jsx", "test.ts", "test.tsx", "spec.js", "spec.jsx", "spec.ts", "spec.tsx"])(
    "leaves out OrderList.%s", async (ending) => {
      const result = await run({ [`OrderList.${ending}`]: 'const x = "#ff0000";\n' });
      assert.equal(result.stdout, "tokens: ok\n");
    },
  );

  it("leaves out an inline style in OrderList.test.jsx", async () => {
    const result = await run({ "OrderList.test.jsx": 'const x = <div style={{ color: "red" }} />;\n' });
    assert.equal(result.stdout, "tokens: ok\n");
  });

  it("leaves out only the given tokens file, and names it", async () => {
    const files = { "shared/theme.css": RAW, "styles/tokens.css": RAW, "features/a.tsx": '<a className="w-[13px]" />\n' };
    const result = await run(files, [".", "./shared/theme.css"]);
    assert.equal(result.stdout, [
      "features/a.tsx:1: -[13px]: one-off size: use the scale or name it in ./shared/theme.css",
      `styles/tokens.css:1: #ff0000: ${COLOUR}`, "2 style values outside the tokens", "",
    ].join("\n"));
  });

  it("refuses a raw colour in features/ of an app without src/", async () => {
    const result = await run({ "features/orders/a.tsx": '<a className="bg-[#ff0000]" />\n' }, [".", "shared/styles/tokens.css"]);
    assert.equal(result.stdout, only("features/orders/a.tsx", [`#ff0000: ${COLOUR}`]));
  });

  it("reads only the source folder when the tokens file lies beside it", async () => {
    const files = { "styles/tokens.css": RAW, "other/x.css": RAW, "src/app.css": ".a { color: var(--ink); }\n" };
    assert.equal((await run(files, ["src", "styles/tokens.css"])).stdout, "tokens: ok\n");
  });

  each([[[]], [["src"]]])("stops without its two arguments: %s", async (args) => {
    const result = await run({}, args);
    assert.equal(result.stderr, "usage: check-tokens.mjs <source folder> <tokens file>\n");
    assert.equal(result.status, 2);
  });

  it("says how to install the parser when it is missing", async () => {
    const alone = join(temporary(join(tmpdir(), "omi-tokens-")), "check-tokens.mjs");
    copyFileSync(TEMPLATE, alone);
    const result = await run({ "app.css": RAW }, undefined, alone);
    assert.equal(result.stderr, "check-tokens: install the parser: npm install --save-dev typescript@6\n");
    assert.deepEqual([result.status, result.stdout], [2, ""]);
  });

  it("names the version to install when typescript has no parser to import", async () => {
    const folder = temporary(join(tmpdir(), "omi-tokens-"));
    write(folder, {
      "node_modules/typescript/package.json": '{ "main": "version.cjs" }',
      "node_modules/typescript/version.cjs": 'module.exports = { version: "7.1.2" };\n',
    });
    copyFileSync(TEMPLATE, join(folder, "check-tokens.mjs"));
    const result = await run({ "app.css": RAW }, undefined, join(folder, "check-tokens.mjs"));
    assert.equal(result.stderr, "check-tokens: typescript 7.1.2 has no parser to import: npm install --save-dev typescript@6\n");
    assert.equal(result.status, 2);
  });

  it("shows the error of a typescript that is there and does not load", async () => {
    const folder = temporary(join(tmpdir(), "omi-tokens-"));
    write(folder, {
      "node_modules/typescript/package.json": '{ "main": "broken.cjs" }',
      "node_modules/typescript/broken.cjs": 'throw new Error("a broken parser");\n',
    });
    copyFileSync(TEMPLATE, join(folder, "check-tokens.mjs"));
    const result = await run({ "app.css": RAW }, undefined, join(folder, "check-tokens.mjs"));
    contains(result.stderr, "Error: a broken parser");
    assert.ok(!result.stderr.includes("npm install"), result.stderr);
    assert.notEqual(result.status, 0);
  });

  it("says in its first line who writes it", () => {
    assert.equal(readFileSync(TEMPLATE, "utf8").split("\n")[0],
      "// Written by omi-skills (omi_setup.py lint --tokens): do not edit, it is replaced by the next run.");
  });
});
