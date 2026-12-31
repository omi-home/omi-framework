// Browser smoke test of the board page (OMI-361): starts `omi_board.py web --port 0 --no-open`
// on a temp board and drives the real page in Chromium. Any console error or pageerror fails.
// Run: OMI_GATE_BROWSER=1 node --test omi-board/tests/e2e/web/page_smoke.browser.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url)); // .../omi-board/tests/e2e/web
const BOARD_ROOT = join(HERE, "..", "..", ".."); // .../omi-board
const CLI = join(BOARD_ROOT, "scripts", "omi_board.py");
const GATE = process.env.OMI_GATE_BROWSER === "1";

let chromium = null;
let importError = null;
try {
  const pw = await import("playwright");
  chromium = pw.chromium;
} catch (e) {
  importError = e;
}
if (!chromium) {
  // Global installs (the squad browser image) are not on this folder's resolution path.
  try {
    const { execSync } = await import("node:child_process");
    const { createRequire } = await import("node:module");
    const globalRoot = execSync("npm root -g", { encoding: "utf8" }).trim();
    ({ chromium } = createRequire(join(globalRoot, "x.js"))("playwright"));
    importError = null;
  } catch { /* stays null: skip or fail below */ }
}

function cli(root, args, input = "") {
  return execFileSync("python3", [CLI, "--root", root, ...args, "--json"],
    { input, encoding: "utf8" });
}

function seedStoppedBoard(root) {
  const { task } = seedBoard(root);
  cli(root, ["move", "--stage", "running", task]);
  cli(root, ["live", "beat", `${task}=working`]);
  return { task };
}

function seedBoard(root) {
  const epic = JSON.parse(cli(root, ["add", "epic", "Smoke epic"])).key;
  const feat = JSON.parse(cli(root, ["add", "feature", "Smoke feature", "--parent", epic])).key;
  const task = JSON.parse(cli(root, ["add", "task", "Smoke task", "--parent", feat, "--priority", "p1"])).key;
  cli(root, ["squad-config", "account", "add", "smoke-sub", "--kind", "subscription", "--secret", "-"], "tok-smoke-12345\n");
  cli(root, ["squad-config", "account", "models", "smoke-sub", "--add", "sonnet"]);
  cli(root, ["squad-config", "profile", "add", "smoke-eng", "--role", "engineer", "--model", "sonnet",
    "--effort", "low", "--harness", "claudecode", "--level", "medium", "--account", "smoke-sub"]);
  return { epic, feat, task };
}

async function startServer(root) {
  const child = spawn("python3", [CLI, "--root", root, "web", "--port", "0", "--no-open"],
    { stdio: ["ignore", "pipe", "pipe"] });
  const url = await new Promise((resolve, reject) => {
    let buf = "";
    const timer = setTimeout(() => reject(new Error(`server did not print its URL; got: ${buf}`)), 20000);
    child.stdout.on("data", (d) => {
      buf += d;
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+\//);
      if (m) { clearTimeout(timer); resolve(m[0]); }
    });
    child.stderr.on("data", (d) => { buf += d; });
    child.on("error", (e) => { clearTimeout(timer); reject(e); });
    child.on("exit", (code) => { clearTimeout(timer); reject(new Error(`server exited ${code}: ${buf}`)); });
  });
  return { child, url };
}

const noPlaywright = !chromium;

test("board page smoke",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
    assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);

    const root = mkdtempSync(join(tmpdir(), "omi-board-smoke-"));
    let server, browser, page;
    const errors = [];
    try {
      const { task } = seedBoard(root);
      server = await startServer(root);
      browser = await chromium.launch();
      page = await browser.newPage();
      page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

      // Opens `/`: Kanban by default, the seeded task visible; then switches to Hierarchy and back.
      // waitUntil "load", not "networkidle": the page holds an SSE stream open by design.
      await page.goto(server.url, { waitUntil: "load" });
      await page.waitForSelector(`[data-key="${task}"]`);
      assert.equal(await page.locator("#content").innerText().then((t) => t.includes("Smoke task")), true);
      await page.click('a[data-view="hierarchy"]');
      await page.waitForSelector(`[data-key="${task}"]`);
      assert.ok((await page.locator("#content").innerText()).includes("Smoke epic"));
      await page.click('a[data-view="kanban"]');
      await page.waitForSelector(`[data-key="${task}"]`);

      // Opens the task's panel.
      await page.click(`[data-key="${task}"]`);
      await page.waitForSelector("#panel header");
      assert.ok((await page.locator("#panel").innerText()).includes("Smoke task"));
      await page.click("#panel #close");
      await page.waitForFunction(() => !document.body.classList.contains("open"));

      // Applies a filter: Kind = Task, so only the task stays; the chip shows.
      await page.click('[data-open="kind"]');
      await page.waitForSelector('[data-f="kind"][value="task"]');
      await page.check('[data-f="kind"][value="task"]');
      await page.waitForSelector(".fchip");
      await page.click("#clear");
      await page.waitForFunction(() => !document.querySelector(".fchip"));

      // Settings: opens the account wizard, then moves the quota slider (Squad tab).
      await page.click('a[data-view="settings"]');
      await page.waitForSelector(".set-wrap");
      await page.waitForSelector('[data-tab="squad"]');
      // Providers tab is default: Add connection opens the wizard.
      // The Providers card and the Accounts section both carry this button; use the first enabled one.
      const addBtn = page.locator('[data-add="claude-subscription"]:visible').first();
      await addBtn.waitFor();
      await addBtn.click();
      await page.waitForSelector("#dlg-add[open]");
      assert.ok((await page.locator("#add-b").innerText()).includes("Which provider"));
      // OpenCode Go: step 2 asks for the name and the key only; an empty name stops before any request.
      const posts = [];
      page.on("request", (r) => { if (r.method() === "POST") posts.push(r.url()); });
      await page.check('input[name="w-prov"][value="opencode-go"]');
      await page.click("#add-next");
      await page.waitForSelector("#w-name");
      assert.equal(await page.locator("#w-tok").count(), 1);
      for (const id of ["w-pre", "w-url", "w-qsrc"]) assert.equal(await page.locator(`#${id}`).count(), 0);
      await page.click("#add-next");
      await page.waitForFunction(() => document.querySelector("#w-err")?.textContent === "Name is required.");
      assert.deepEqual(posts, []);
      await page.click("#dlg-add [data-close]");
      await page.waitForFunction(() => !document.querySelector("#dlg-add")?.open);

      // Quota slider lives on the Squad tab.
      await page.click('[data-tab="squad"]');
      await page.waitForSelector('[data-range="quota_threshold"]');
      const slider = page.locator('[data-range="quota_threshold"]');
      const before = await slider.inputValue();
      const moved = before === "90" ? "80" : "90";
      await slider.fill(moved);
      await slider.dispatchEvent("change");
      await page.waitForFunction((v) => document.querySelector("#o-quota_threshold")?.textContent === v + "%", moved);
       await page.waitForFunction(async (v) => {
         const r = await fetch("/api/settings");
         return (await r.json()).settings.quota_threshold === Number(v);
       }, moved);


      assert.deepEqual(errors, []);
    } finally {
      if (page) await page.close().catch(() => {});
      if (browser) await browser.close().catch(() => {});
      if (server) { server.child.kill("SIGTERM"); }
      rmSync(root, { recursive: true, force: true });
    }
  });

test("a new sign alone does not re-render the page, a real change does",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
  assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);
  // Catches: a 30s sign beat re-rendering the board (scroll jumps) although nothing visible
  // changed, and the inverse: the no-render shortcut swallowing a real change, leaving a
  // stale page. The node identity proves no render happened; the title change proves the
  // stream was alive and the shortcut did not stick.
  const root = mkdtempSync(join(tmpdir(), "omi-board-signs-"));
  let server, browser, page;
  const errors = [];
  try {
    const { task } = seedStoppedBoard(root);
    server = await startServer(root);
    browser = await chromium.launch();
    page = await browser.newPage();
    page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    await page.goto(server.url, { waitUntil: "load" });
    await page.waitForSelector(`#content .card[data-key="${task}"]`);
    const node = await page.evaluateHandle((k) => document.querySelector(`#content .card[data-key="${k}"]`), task);
    cli(root, ["live", "beat", `${task}=working`]);
    await page.waitForTimeout(3000);
    assert.equal(await node.evaluate((n) => n.isConnected), true);   // the same node: no render
    // A new account: the rail shows it, the card node is kept (a signs-only beat skips the board).
    cli(root, ["squad-config", "account", "add", "second-sub", "--kind", "subscription", "--secret", "-"], "tok-second-12345\n");
    await page.waitForFunction(() => document.querySelector("#quota")?.textContent.includes("second-sub"));
    assert.equal(await node.evaluate((n) => n.isConnected), true);
    cli(root, ["edit", task, "--title", "Smoke task renamed"]);
    await page.waitForFunction((k) => document.querySelector(`#content .card[data-key="${k}"]`)?.textContent.includes("renamed"), task);
    assert.equal(await node.evaluate((n) => n.isConnected), false);   // replaced: the stream was alive
    assert.deepEqual(errors, []);
  } finally {
    if (page) await page.close().catch(() => {});
    if (browser) await browser.close().catch(() => {});
    if (server) { server.child.kill("SIGTERM"); }
    rmSync(root, { recursive: true, force: true });
  }
});

test("settings refresh keeps its nodes until the data changes, and a failed save redraws",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
    assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);
    // The draw/skip logic needs a real DOM, which settings_page.test.mjs cannot give it
    // (no jsdom in this repo), so these checks live here (fix-2 #3).
    // Catches: a beat refresh (every 30s) redrawing Settings with unchanged data (scroll
    // and focus lost), staying stale when the data does change, and a failed save leaving
    // the control showing the value that was not saved.
    const root = mkdtempSync(join(tmpdir(), "omi-board-settings-"));
    let server, browser, page;
    const errors = [];
    try {
      const { task } = seedStoppedBoard(root);
      server = await startServer(root);
      browser = await chromium.launch();
      page = await browser.newPage();
      page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
      await page.goto(server.url, { waitUntil: "load" });
      await page.waitForSelector(`[data-key="${task}"]`);
      await page.click('a[data-view="settings"]');
      await page.waitForSelector(".set-wrap");
      await page.click('[data-tab="squad"]');   // the slider's panel is hidden until its tab opens
      await page.waitForSelector('[data-range="quota_threshold"]');
      const slider = page.locator('[data-range="quota_threshold"]');
      const node = await slider.evaluateHandle((n) => n);
      // A sign beat pushes an unchanged snapshot: the refresh must leave Settings alone.
      cli(root, ["live", "beat", `${task}=working`]);
      await page.waitForTimeout(3000);
      assert.equal(await node.evaluate((n) => n.isConnected), true);
      // Changed setting: the next beat redraws with the new value.
      cli(root, ["squad-config", "set", "quota_threshold", "70"]);
      await page.waitForFunction(() => document.querySelector('[data-range="quota_threshold"]')?.value === "70");
      assert.equal(await node.evaluate((n) => n.isConnected), false);
      // Failed save: the control goes back to the saved value.
      await page.route("**/api/settings/setting/quota_threshold", async (route) => {
        if (route.request().method() === "PUT") await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "boom" }) });
        else await route.continue();
      });
      const slider2 = page.locator('[data-range="quota_threshold"]');
      await slider2.fill("55");
      await slider2.dispatchEvent("change");
      await page.waitForFunction(() => document.querySelector('[data-range="quota_threshold"]')?.value === "70");
      assert.deepEqual(errors.filter((e) => !e.includes("Failed to load resource")), []);   // the forced 500 logs one
    } finally {
      if (page) await page.close().catch(() => {});
      if (browser) await browser.close().catch(() => {});
      if (server) { server.child.kill("SIGTERM"); }
      rmSync(root, { recursive: true, force: true });
    }
  });

test("a stale sign turns the strip and the open panel stopped with no new data",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
    assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);

    const root = mkdtempSync(join(tmpdir(), "omi-board-stale-"));
    let server, browser, page;
    const errors = [];
    try {
      const { task } = seedStoppedBoard(root);
      server = await startServer(root);
      browser = await chromium.launch();
      page = await browser.newPage();
      page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));

      // Fix the page's clock at the sign's age, then move it past 90 s with no new snapshot:
      // tickClocks must re-render the strip and the open panel to stopped on its own.
      await page.clock.install({ time: new Date(Date.now() - 1000) });
      await page.goto(server.url, { waitUntil: "load" });
      await page.waitForSelector(`[data-key="${task}"]`);
      // A real change flashes its card once; the stopped redraw below must not flash it again.
      cli(root, ["edit", task, "--title", "Smoke task flashed"]);
      await page.waitForSelector(`#content .card.flash[data-key="${task}"]`);
      await page.click(`[data-key="${task}"]`);
      await page.waitForSelector("#panel header");
      await page.clock.fastForward(95000);
      await page.waitForFunction((k) => document.querySelector(`.pipe[data-key="${k}"] .step.stopped`), task);
      await page.waitForFunction(() => document.querySelector("#panel .pill")?.textContent.includes("· stopped"));
      assert.equal(await page.locator("#content .card.flash").count(), 0);
      assert.deepEqual(errors, []);
    } finally {
      if (page) await page.close().catch(() => {});
      if (browser) await browser.close().catch(() => {});
      if (server) { server.child.kill("SIGTERM"); }
      rmSync(root, { recursive: true, force: true });
    }
  });

test("feedback page: key 6, Enter opens a report, reload keeps it, filters, fix links and closing",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
    assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);

    const root = mkdtempSync(join(tmpdir(), "omi-board-feedback-"));
    let server, browser, page;
    const errors = [];
    try {
      seedBoard(root);
      const fix = JSON.parse(cli(root, ["add", "task", "Smoke fix task"])).key;
      const bug = JSON.parse(cli(root, ["field-feedback", "add", "--kind", "bug",
        "--title", "omi-squad: smoke bug", "--body-file", "-", "--project", "smoke-workspace"],
        "## What happened\nIt broke.\n\n## Expected\nIt works.\n\n## Framework\nomi-board 0.1\n\n## Reproduce\n1. Run.\n")).key;
      cli(root, ["feedback", "plan", bug, "--item", fix]);
      const fb = JSON.parse(cli(root, ["field-feedback", "add", "--kind", "idea",
        "--title", "omi-board: smoke feedback", "--body-file", "-", "--project", "smoke-workspace"], "A smoke idea\n")).key;
      server = await startServer(root);
      browser = await chromium.launch();
      page = await browser.newPage();
      page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
      await page.goto(server.url, { waitUntil: "load" });
      await page.keyboard.press("6");
      await page.waitForSelector(`[data-feedback="${fb}"]`);
      assert.ok((await page.locator("#content").innerText()).includes("smoke feedback"));
      await page.focus(`[data-feedback="${fb}"]`);
      await page.keyboard.press("Enter");
      await page.waitForSelector("#panel header");
      assert.ok((await page.locator("#panel").innerText()).includes("smoke feedback"));
      assert.ok(page.url().includes(`fb=${fb}`));
      await page.reload({ waitUntil: "load" });
      await page.waitForSelector("#panel header");
      assert.ok((await page.locator("#panel").innerText()).includes("smoke feedback"));
      await page.keyboard.press("Escape");
      await page.waitForFunction(() => !document.body.classList.contains("open"));
      assert.ok(!page.url().includes("fb="));

      await page.click('[data-t="planned"]');
      await page.waitForFunction(() => location.hash.includes("fbs=planned"));
      assert.equal(await page.locator('[data-t="planned"]').getAttribute("aria-pressed"), "true");
      await page.waitForSelector(`[data-feedback="${bug}"]`);
      assert.equal(await page.locator(`[data-feedback="${fb}"]`).count(), 0);
      await page.click('[data-t="open"]');
      await page.waitForFunction(() => location.hash.includes("view=feedback") && !location.hash.includes("fbs="));
      await page.selectOption("#f-plugin", "omi-squad");
      await page.waitForFunction(() => location.hash.includes("fbp=omi-squad"));
      await page.waitForSelector(`[data-feedback="${bug}"]`);
      assert.equal(await page.locator(`[data-feedback="${fb}"]`).count(), 0);
      await page.selectOption("#f-plugin", "");
      await page.selectOption("#f-kind", "bug");
      await page.waitForFunction(() => location.hash.includes("fbk=bug"));
      await page.waitForSelector(`[data-feedback="${bug}"]`);
      assert.equal(await page.locator(`[data-feedback="${fb}"]`).count(), 0);
      await page.selectOption("#f-kind", "");

      await page.click(`[data-feedback="${bug}"] .link[data-key="${fix}"]`);
      await page.waitForFunction((k) => document.querySelector("#panel")?.innerText.includes("Smoke fix task"), fix);
      assert.equal(await page.locator("#panel .md").count(), 0);
      assert.ok(!page.url().includes(`fb=${bug}`));
      await page.click("#panel #close");
      await page.waitForFunction(() => !document.body.classList.contains("open"));

      await page.click(`[data-feedback="${bug}"]`);
      await page.waitForSelector("#panel .md");
      await page.click(`#panel .link[data-key="${fix}"]`);
      await page.waitForFunction((k) => document.querySelector("#panel")?.innerText.includes("Smoke fix task"), fix);
      assert.equal(await page.locator("#panel .md").count(), 0);
      assert.ok(!page.url().includes(`fb=${bug}`));
      await page.click("#panel #close");
      await page.waitForFunction(() => !document.body.classList.contains("open"));

      for (const close of ["escape", "scrim", "button"]) {
        await page.click(`[data-feedback="${fb}"]`);
        await page.waitForSelector("#panel header");
        assert.ok(page.url().includes(`fb=${fb}`));
        if (close === "escape") await page.keyboard.press("Escape");
        else if (close === "scrim") await page.click("#scrim", { position: { x: 5, y: 5 } });
        else await page.click("#panel #close");
        await page.waitForFunction(() => !document.body.classList.contains("open"));
        assert.ok(!page.url().includes("fb="));
      }

      await page.click(`[data-feedback="${fb}"]`);
      await page.waitForSelector("#panel header");
      await page.keyboard.press("1");
      await page.waitForFunction(() => {
        const p = document.querySelector("#panel");
        return !document.body.classList.contains("open") && !location.hash.includes("fb=")
          && p.getBoundingClientRect().left >= innerWidth - 1;
      });
      await page.waitForSelector("#content .card");
      assert.deepEqual(errors, []);
    } finally {
      if (page) await page.close().catch(() => {});
      if (browser) await browser.close().catch(() => {});
      if (server) { server.child.kill("SIGTERM"); }
      rmSync(root, { recursive: true, force: true });
    }
  });

test("in the browser a dependency that becomes done moves its card from Waiting to Ready with no reload",
  { skip: noPlaywright && !GATE ? `playwright not available: ${importError?.message}` : false },
  async () => {
    assert.ok(chromium, `OMI_GATE_BROWSER=1 but playwright cannot be imported (${importError?.message}); install playwright or run in the browser image`);
    const root = mkdtempSync(join(tmpdir(), "omi-board-waiting-"));
    let server, browser, page;
    const errors = [];
    try {
      const { feat } = seedBoard(root);
      const dep = JSON.parse(cli(root, ["add", "task", "Smoke dependency", "--parent", feat])).key;
      const waiting = JSON.parse(cli(root, ["add", "task", "Smoke waiting", "--parent", feat])).key;
      cli(root, ["depend", waiting, dep]);
      server = await startServer(root);
      browser = await chromium.launch();
      page = await browser.newPage();
      page.on("console", (msg) => { if (msg.type() === "error") errors.push(`console: ${msg.text()}`); });
      page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
      await page.goto(server.url, { waitUntil: "load" });
      await page.waitForSelector(`.col.dep [data-key="${waiting}"]`);
      const cardText = (await page.locator(`.col.dep [data-key="${waiting}"]`).innerText()).replace(/\s+/g, " ");
      assert.ok(cardText.includes(`waits for ${dep}`));
      await page.evaluate(() => { window.__noReload = true; });
      cli(root, ["move", dep, "--status", "done"]);
      await page.waitForSelector(`.col.ready [data-key="${waiting}"]`);
      assert.equal(await page.locator(`.col.dep [data-key="${waiting}"]`).count(), 0);
      assert.equal(await page.evaluate(() => window.__noReload), true);
      assert.deepEqual(errors, []);
    } finally {
      if (page) await page.close().catch(() => {});
      if (browser) await browser.close().catch(() => {});
      if (server) { server.child.kill("SIGTERM"); }
      rmSync(root, { recursive: true, force: true });
    }
  });
