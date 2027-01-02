// Written by omi-skills (omi_setup.py lint --tokens): do not edit, it is replaced by the next run.
// On purpose not seen: a value built in a variable outside of the attribute or the class,
// and a number without a unit.
import { readdirSync, readFileSync } from "node:fs";
import { extname, join, relative, resolve } from "node:path";
import process from "node:process";

const [root, tokens] = process.argv.slice(2);
if (!root || !tokens) stop("usage: check-tokens.mjs <source folder> <tokens file>");
const ts = await parser();

function stop(line) {
  process.stderr.write(`${line}\n`);
  process.exit(2);
}

/** The app's own package `typescript`; from version 7 on it has no parser to import. */
async function parser() {
  try {
    const { default: found } = await import("typescript");
    if (found.createSourceFile) return found;
    stop(`check-tokens: typescript ${found.version} has no parser to import: npm install --save-dev typescript@6`);
  } catch (error) {
    if (error.code !== "ERR_MODULE_NOT_FOUND") throw error;
    stop("check-tokens: install the parser: npm install --save-dev typescript@6");
  }
}

const COLOURS = new Set(`
  aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet
  brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan
  darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen
  darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey
  darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite
  forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew
  hotpink indianred indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue
  lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon
  lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen
  linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
  mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
  mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
  palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
  powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen
  seashell sienna silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal
  thistle tomato turquoise violet wheat white whitesmoke yellow yellowgreen
`.trim().split(/\s+/));

const HEX = /#[0-9a-f]{3,8}\b/gi;
const COLOUR_FUNCTION = /\b(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)a?\(/gi;
const PALETTE = /(?:(?<=[(:]\s*)--color|(?<![\w/-])[a-z][a-z0-9]*(?:-[a-z0-9]+)*)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|mauve|olive|mist|taupe)-(?:50|[1-9]00|950)(?![\w-])/g;
const ARBITRARY = /-\[([^\]]*)\]/g;
const ARBITRARY_PROPERTY = /\[([\w-]+)\s*:\s*([^\]]+)\]/g;
const SVG_ATTRIBUTES = new Set(["fill", "stroke", "stopColor", "color", "floodColor"]);
const SVG_COLOUR = /\b(?:fill|stroke|stopColor)="([a-z]+)"/gi;
const MASK_COLOURS = new Set(["black", "white"]);
const NO_MASK_COLOURS = new Set();
const COLOUR_WORD = new RegExp(`(?<![\\w-])(?:${[...COLOURS].join("|")})(?![\\w-(])`, "gi");
const RESULT_OPERATORS = new Set([
  ts.SyntaxKind.BarBarToken, ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.QuestionQuestionToken,
]);
/** The value of these is a name the author chose, so a colour word there is no colour. */
const NAMING_PROPERTY = /^(?:animation|transition|view-transition|grid|container|counter|font|list-style|will-change|content$)/;
const VENDOR_PREFIX = /^-(?:webkit|moz|ms|o)-/;
/** Tailwind's type hints: `text-[length:...]` names the type of a value, not a property. */
const TYPE_HINTS = new Set(["length", "image", "url", "position", "size", "percentage", "number", "angle", "shadow", "family-name"]);
const MOTION_ATTRIBUTE = /^(?:initial|animate|exit|variants|while.*)$/;
const UNITS = `px rem em vh dvh svh lvh vw dvw svw lvw vmin vmax dvmin dvmax svmin svmax lvmin lvmax vi vb cqw cqh cqi cqb cqmin cqmax ch ex cap ic lh rlh pt pc in cm mm q`
  .trim().split(/\s+/).join("|");
const CSS_SIZE = new RegExp(String.raw`(?<![\w-])-?(?!0(?:\.0+)?(?![\d]))\d+(?:\.\d+)?(?:${UNITS})(?![a-z])`, "i");
const BRACKET_SIZE = new RegExp(String.raw`(?<![\w-])-?\d+(?:\.\d+)?(?:${UNITS}|%)(?![a-z])`, "i");
const WHOLE_SCREEN = /^calc\(100(?:dvh|vh|svh|lvh|vw|dvw|svw|lvw)\s*-\s*\(?--spacing\([^)]*\)?\)?\)$/;
const DECLARATION = /([\w-]+)\s*:\s*([^;{}]+)(?=[;}]|$)/g;
const ARBITRARY_DECLARATION = /^([\w-]+)\s*:\s*\S/;
const QUOTED_OR_URL = /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|url\([^)]*\)/gi;
const RAW_COLOUR = "raw colour: use a token";
const ONE_OFF_SIZE = `one-off size: use the scale or name it in ${tokens}`;

/** Folders that hold no source of the app, at any depth; the second list only at the app's root. */
const LEFT_OUT = /^(?:\..*|node_modules|dist|build|out|coverage|tests?|__tests__|e2e)$/;
const LEFT_OUT_AT_ROOT = new Set(["scripts", "public"]);
const files = [];

function walk(folder) {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    const path = join(folder, entry.name);
    if (entry.isDirectory()) {
      if (LEFT_OUT.test(entry.name) || LEFT_OUT_AT_ROOT.has(relative("", path))) continue;
      walk(path);
      continue;
    }
    if (!/\.(?:[jt]sx?|css)$/.test(entry.name) || /\.(?:test|spec)\.[jt]sx?$/.test(entry.name)) continue;
    const name = relative(root, path).split("\\").join("/");
    if (resolve(path) === resolve(tokens)) continue;
    files.push({ path, name });
  }
}

walk(root);
files.sort((a, b) => a.name.localeCompare(b.name));

let bad = 0;
const said = (line) => process.stdout.write(`${line}\n`);
const allowed = (line) => /tokens-ok:\s*(?!\*\/)\S/.test(line);

function blank(text) {
  return text.replace(/[^\n]/g, " ");
}

function withoutKeyframes(text) {
  const pattern = /@keyframes\s+[^\s{]+\s*\{/g;
  let out = text;
  let match;
  while ((match = pattern.exec(out))) {
    let depth = 1;
    let i = pattern.lastIndex;
    while (i < out.length && depth) {
      if (out[i] === "{") depth++;
      else if (out[i] === "}") depth--;
      i++;
    }
    out = out.slice(0, match.index) + blank(out.slice(match.index, i)) + out.slice(i);
    pattern.lastIndex = i;
  }
  return out;
}

const isRawColourName = (name) => COLOURS.has(name.trim().toLowerCase());

function hasColourWord(value, keep = NO_MASK_COLOURS) {
  for (const m of value.replace(QUOTED_OR_URL, " ").matchAll(COLOUR_WORD)) {
    if (!keep.has(m[0].toLowerCase())) return true;
  }
  return false;
}

function hasRawColour(property, value) {
  const name = property.toLowerCase().replace(VENDOR_PREFIX, "");
  return !NAMING_PROPERTY.test(name) && hasColourWord(value, name.startsWith("mask") ? MASK_COLOURS : NO_MASK_COLOURS);
}

function* declarationProblems(property, value) {
  if (hasRawColour(property, value)) yield RAW_COLOUR;
  if (CSS_SIZE.test(value.replace(QUOTED_OR_URL, " ").replace(/env\([^)]*\)/gi, ""))) yield ONE_OFF_SIZE;
}

const isTypeHint = (text, bracket, word) => text[bracket - 1] === "-" && TYPE_HINTS.has(word);

/** The rules for class names and raw colours, the same for a line of CSS and for a string of TSX. */
function* rawValues(text) {
  for (const pattern of [HEX, COLOUR_FUNCTION]) {
    for (const m of text.matchAll(pattern)) yield { at: m.index, matched: m[0], why: RAW_COLOUR };
  }
  for (const m of text.matchAll(PALETTE)) {
    yield { at: m.index, matched: m[0], why: "Tailwind palette colour: use a token" };
  }
  for (const m of text.matchAll(ARBITRARY_PROPERTY)) {
    if (isTypeHint(text, m.index, m[1])) continue;
    for (const why of declarationProblems(m[1], m[2].replaceAll("_", " ").trim())) {
      yield { at: m.index, matched: m[0], why };
    }
  }
  for (const m of text.matchAll(ARBITRARY)) {
    const content = m[1].replaceAll("_", " ");
    const word = ARBITRARY_DECLARATION.exec(content)?.[1];
    if (word && !isTypeHint(text, m.index + 1, word)) continue; // a declaration, checked above
    const prefix = /([^\s:"'`{!]+)$/.exec(text.slice(0, m.index))?.[1] ?? "";
    const keep = prefix === "mask" || prefix.startsWith("mask-") ? MASK_COLOURS : NO_MASK_COLOURS;
    if (hasColourWord(content, keep)) yield { at: m.index, matched: m[0], why: RAW_COLOUR };
    if (!WHOLE_SCREEN.test(m[1]) && BRACKET_SIZE.test(content)) {
      yield { at: m.index, matched: m[0], why: ONE_OFF_SIZE };
    }
  }
}

function checkCss(text, report) {
  const lines = text.split("\n");
  const scan = text.replace(/\/\*[\s\S]*?\*\//g, blank);
  scan.split("\n").forEach((line, n) => {
    if (allowed(lines[n])) return;
    for (const { matched, why } of rawValues(line)) report(n + 1, matched, why);
    for (const m of line.matchAll(SVG_COLOUR)) {
      if (isRawColourName(m[1])) report(n + 1, m[0], RAW_COLOUR);
    }
  });

  // Strings are filled up, so that a `;`, `:` or brace in one is no syntax; the value is read from `scan`.
  const css = withoutKeyframes(scan.replace(QUOTED_OR_URL, (one) => '"'.repeat(one.length)))
    .replace(/@(?:media|supports|container)[^{;]*/g, blank)
    .replace(/@apply[^;{}]*/g, blank);
  for (const m of css.matchAll(DECLARATION)) {
    const prop = m[1];
    const end = m.index + m[0].length;
    const value = scan.slice(end - m[2].length, end).trim();
    const lineNo = css.slice(0, m.index).split("\n").length;
    const endLine = css.slice(0, m.index + m[0].trimEnd().length).split("\n").length;
    if (lines.slice(lineNo - 1, endLine).some(allowed)) continue;
    for (const why of declarationProblems(prop, value)) report(lineNo, `${prop}: ${value}`, why);
  }
}

function unwrapped(node) {
  while (node && (ts.isParenthesizedExpression(node) || ts.isAsExpression(node))) node = node.expression;
  return node;
}

/** The expression in `name={...}`; none when text that is no code follows it before the brace. */
function attributeExpression({ initializer }) {
  if (!initializer || !ts.isJsxExpression(initializer)) return initializer;
  return initializer.end > (initializer.expression?.end ?? 0) ? unwrapped(initializer.expression) : undefined;
}

function hasOnlyVariableKeys(node) {
  return !!node && ts.isObjectLiteralExpression(node) && node.properties.every((property) =>
    ts.isPropertyAssignment(property) && ts.isStringLiteral(property.name) && property.name.text.startsWith("--"));
}

/** The strings an expression can result in: itself, or the branches of `a ? b : c`, `a || b`, `a && b`, `a ?? b`, or the items of a list. */
function resultStrings(expression) {
  const node = unwrapped(expression);
  if (!node) return [];
  if (ts.isStringLiteralLike(node)) return [node.text];
  if (ts.isTemplateExpression(node)) return [node.head.text + node.templateSpans.map((span) => "x" + span.literal.text).join("")];
  if (ts.isConditionalExpression(node)) return [node.whenTrue, node.whenFalse].flatMap(resultStrings);
  if (ts.isBinaryExpression(node) && RESULT_OPERATORS.has(node.operatorToken.kind)) return [node.left, node.right].flatMap(resultStrings);
  if (ts.isArrayLiteralExpression(node)) return node.elements.flatMap(resultStrings);
  return [];
}

/** The properties at any depth of the object a motion attribute takes. */
function motionProperties(node) {
  const own = ts.isPropertyAssignment(node) ? [node] : [];
  ts.forEachChild(node, (child) => { own.push(...motionProperties(child)); });
  return own;
}

const cssName = (key) => key.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`);

function checkScript(path, text, report) {
  const kind = ts.ScriptKind[extname(path).slice(1).toUpperCase()];
  const source = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, kind);
  const lines = text.split("\n");
  const lineOf = (position) => source.getLineAndCharacterOfPosition(position).line;
  const marked = (node) => lines.slice(lineOf(node.getStart()), lineOf(node.end) + 1).some(allowed);

  // The parts of one template are read together, so a bracket around `${...}` is still seen whole.
  function checkStrings(parts) {
    const start = parts[0].getStart();
    let whole = "";
    for (const part of parts) whole = whole.padEnd(part.getStart() - start) + part.getText();
    for (const { at, matched, why } of rawValues(whole)) {
      const part = parts.findLast((one) => one.getStart() <= start + at);
      if (!marked(part)) report(lineOf(start + at) + 1, matched, why);
    }
  }

  function visit(node, inMask) {
    if (ts.isStringLiteralLike(node)) checkStrings([node]);
    else if (ts.isTemplateExpression(node)) checkStrings([node.head, ...node.templateSpans.map((span) => span.literal)]);
    else if (ts.isJsxElement(node) && node.openingElement.tagName.getText() === "mask") inMask = true;
    else if (ts.isJsxAttribute(node)) {
      const name = node.name.getText();
      const expression = attributeExpression(node);
      const line = lineOf(node.getStart()) + 1;
      if (name === "style" && !marked(node)) {
        if (!hasOnlyVariableKeys(expression)) {
          report(line, "style={", "inline style: use a CSS variable key");
        } else {
          for (const property of expression.properties) {
            for (const value of resultStrings(property.initializer)) {
              for (const why of declarationProblems(property.name.text, value)) report(line, `${property.name.text}: "${value}"`, why);
            }
          }
        }
      }
      if (MOTION_ATTRIBUTE.test(name)) {
        for (const property of motionProperties(node)) {
          const key = ts.isStringLiteralLike(property.name) ? property.name.text : property.name.getText();
          for (const value of resultStrings(property.initializer)) {
            if (hasRawColour(cssName(key), value) && !marked(property)) report(lineOf(property.getStart()) + 1, `${key}: "${value}"`, RAW_COLOUR);
          }
        }
      }
      if (SVG_ATTRIBUTES.has(name)) {
        for (const value of resultStrings(expression)) {
          if (inMask && MASK_COLOURS.has(value.trim().toLowerCase())) continue;
          if (isRawColourName(value) && !marked(node)) report(line, `${name}="${value}"`, RAW_COLOUR);
        }
      }
    }
    ts.forEachChild(node, (child) => visit(child, inMask));
  }
  visit(source, false);
}

for (const { path, name } of files) {
  const text = readFileSync(path, "utf8");
  const report = (lineNo, matched, why) => {
    bad++;
    said(`${path}:${lineNo}: ${matched}: ${why}`);
  };
  if (name.endsWith(".css")) checkCss(text, report);
  else checkScript(path, text, report);
}

said(bad ? `${bad} style values outside the tokens` : "tokens: ok");
process.exit(bad ? 1 : 0);
