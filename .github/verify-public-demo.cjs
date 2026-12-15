const assert = require("node:assert/strict");
const { chromium } = require(process.env.DEMO_BROWSER || "playwright");
const root = process.env.DEMO_ORIGIN || "http://127.0.0.1:8163";
(async () => {
  const b = await chromium.launch(process.env.DEMO_CHROMIUM ? {executablePath:process.env.DEMO_CHROMIUM,args:["--no-sandbox","--disable-gpu"]} : {});
  try {
    for (const width of [375, 1440]) {
      const t = await b.newContext({ viewport: { width, height: 900 }, serviceWorkers: "block" });
      const p = await t.newPage();
      const errors = [], forbidden = [], bad = [];
      p.on("pageerror", e => errors.push(e.message));
      p.on("response", r => { if (r.status() >= 400 && !r.url().endsWith("/favicon.ico")) bad.push(r.status() + " " + r.url()); });
      await p.route("**/*", route => {
        if (new URL(route.request().url()).origin === root) return route.continue();
        forbidden.push(route.request().url()); return route.abort();
      });
      await p.addInitScript(() => {
        window.portfolioCspIssues = [];
        document.addEventListener("securitypolicyviolation", e => window.portfolioCspIssues.push(e.effectiveDirective));
      });
      const res = await p.goto(root + "/", {waitUntil:"load"});
      assert.equal(res.status(), 200);
      assert.equal(await p.locator("h1").count(), 1);
      const buttons = p.locator("button:visible");
      const size = await buttons.count();
      assert.ok(size >= 2 && size <= 30, "bounded visitor controls: " + size);
      const initial = await p.locator("main, [role=main]").first().innerText();
      const paths = new Set();
      for (let k=0; k<size; k++) {
        const btn = buttons.nth(k);
        if (!await btn.count() || !await btn.isEnabled()) continue;
        await btn.click();
        await p.waitForTimeout(70);
        if (new URL(p.url()).origin === root) paths.add(await p.locator("body").innerText());
      }
      assert.ok(paths.size > 0, "controls respond");
      await p.goto(root + "/", {waitUntil:"load"});
      assert.equal(await p.locator("main, [role=main]").first().innerText(), initial, "reload resets deterministic state");
      assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1), "layout fits");
      assert.deepEqual(await p.evaluate(() => window.portfolioCspIssues), [], "CSP violations");
      assert.deepEqual(forbidden, [], "blocked cross-origin requests");
      assert.deepEqual(errors, [], "page exceptions");
      assert.deepEqual(bad, [], "missing assets");
      await t.close();
      console.log(width + " px: bounded controls, reset, no runtime or network errors");
    }
  } finally { await b.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
