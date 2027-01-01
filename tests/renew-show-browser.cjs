"use strict";
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os");
const { pathToFileURL } = require("node:url");
const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-show.ko.html");
const source = fs.readFileSync(file, "utf8");
const blob = Buffer.from(
  source.match(/id="binary"[^>]*>([^]*?)<\/script>/)[1].trim(),
  "base64",
);
const db = JSON.parse(source.match(/id="records"[^>]*>([^]*?)<\/script>/)[1]);
const inspect = require("../examples/renew-show/profile.js");
assert.equal(createHash("sha256").update(blob).digest("hex"), db.sha);
assert.equal(db.cases.length, 36);
for (const [mode, expected] of Object.entries(db.totals)) {
  for (const [k, n] of Object.entries(expected))
    assert.equal(
      db.cases.reduce((a, row) => a + row.by[mode][k], 0),
      n,
    );
}
assert.equal(db.totals.seen.success, 24);
assert.equal(db.totals.seen.lost, 0);
assert.equal(db.totals.reply.lost, 8);
assert.equal(db.totals.seen.duplicate, 4);
const raw = db.csv["63122"];
assert.equal(inspect(raw).maximum, 100000);
assert.equal(inspect(db.csv["04524"]).status, "none_observed");
for (const s of [
  raw.replace("63122", "12345"),
  raw.replace("95000", "95e3"),
  raw.replace("95000", "095000"),
  raw.replace("4000,1", "4000,2"),
  raw.replace("PocketLab", "=env"),
  raw.replace("CL-101", "안녕"),
  raw + "\n",
  raw.replace(",2,", ",1,"),
])
  assert.throws(() => inspect(s));
const rows = raw.trimEnd().split("\n");
for (let mask = 0; mask < 1296; mask++) {
  let num = mask;
  const candidates = rows.slice(1).map((row) => {
    const col = row.split(","),
      r = num % 6;
    num = Math.floor(num / 6);
    col[5] = 1 + Math.floor(r / 2);
    col[6] = 0;
    col[7] = r % 2;
    return col;
  });
  const result = inspect(
    [rows[0], ...candidates.map((x) => x.join(","))].join("\n"),
  );
  for (const b of [1, 2, 3]) {
    const [a, m, n, z] = candidates;
    assert.equal(
      result.minimum <= b && result.maximum >= b,
      !!(
        a[7] &&
        z[7] &&
        a[5] <= b &&
        z[5] <= b &&
        [m, n].some((x) => x[7] && x[5] > b)
      ),
    );
  }
}
if (process.argv[2] === "--data-only") {
  console.log("Show · 144 lanes, 1296 price histories");
  process.exit(0);
}

async function integration(page, zip) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-show-"));
  try {
    const run = (...argv) =>
      JSON.parse(
        execFileSync(
          process.env.RENEW_PYTHON || "python3",
          ["-B", "-S", "-I", "Show.pyz", ...argv],
          { cwd: folder, encoding: "utf8", timeout: 5000 },
        ),
      );
    const write = (name, obj) =>
      fs.writeFileSync(
        path.join(folder, name),
        typeof obj === "object" ? JSON.stringify(obj) : obj,
        { mode: 0o600 },
      );
    fs.writeFileSync(path.join(folder, "Show.pyz"), zip);
    const base = Date.now() - 5000,
      until = base + 30000;
    const live = rows.map((row, i) => {
      if (!i) return row;
      const cols = row.split(",");
      cols[4] = base + 1000 * i;
      cols[8] = until;
      return cols.join(",");
    });
    write("first.csv", live.slice(0, 2).join("\n"));
    write("live.csv", live.join("\n"));
    assert.equal(run("inspect", "live.csv").revision, 3);
    assert.equal(
      run("start", "db", "first.csv", "100000", "--consent").status,
      "watching",
    );
    const req = run("sync", "db", "live.csv");
    write("quote.json", {
      ticket: req.ticket,
      scope: ["PocketLab", "CL-101", "63122"],
      checked: Date.now(),
      unit: 96000,
      fee: 4000,
      available: true,
      revision: 4,
      until,
    });
    assert.equal(run("confirm", "db", "quote.json").status, "ready");
    const old = run("claim", "db", "8000");
    write("old.json", old);
    assert.equal(run("release", "db", "old.json").status, "released");
    const handle = run("claim", "db", "12000");
    assert.equal(handle.event, old.event);
    assert.notEqual(handle.owner, old.owner);
    write("handle.json", handle);
    assert.equal(run("check", "db", "handle.json").status, "live");
    assert.equal(run("claim", "db").status, "busy");
    const [samples, reset] = await page.evaluate(async (h) => {
      const el = document.querySelector("#card");
      const pause = (ms) => new Promise((r) => setTimeout(r, ms));
      el.textContent = OfferDisplay.text(h);
      el.scrollIntoView({ block: "center" });
      const p = OfferDisplay.observe(el, h);
      await pause(220);
      el.textContent = "CL-101 · 3판 · 배송 포함 100,000원";
      await pause(260);
      el.textContent = OfferDisplay.text(h);
      await pause(130);
      el.style.opacity = "0";
      await pause(200);
      el.style.opacity = "1";
      await pause(120);
      const cover = document.createElement("div");
      cover.style.cssText = "position:fixed;inset:0;z-index:9;background:white";
      document.body.append(cover);
      await pause(210);
      const reset = Date.now();
      cover.remove();
      return [await p, reset];
    }, handle);
    assert.ok(samples.length >= 8 && samples[0] >= reset);
    write("samples.json", samples);
    write("cut.json", [samples[0], samples.at(-1)]);
    assert.equal(
      run("finish", "db", "old.json", "samples.json").status,
      "stale",
    );
    assert.equal(
      run("finish", "db", "handle.json", "cut.json").status,
      "insufficient",
    );
    const receipt = run("finish", "db", "handle.json", "samples.json");
    assert.equal(receipt.status, "confirmed");
    assert.equal(receipt.first, samples[0]);
    assert.ok(receipt.last - receipt.first >= 1000);
    assert.deepEqual(run("receipt", "db", "handle.json"), receipt);
    assert.equal(
      run("finish", "db", "handle.json", "samples.json").status,
      "stale",
    );
    assert.equal(run("claim", "db").status, "empty");
    assert.equal(run("revoke", "db").status, "revoked");
    assert.equal(run("receipt", "db", "handle.json").status, "empty");
  } finally {
    fs.rmSync(folder, { recursive: true, force: true });
  }
}
async function test() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 650, 768, 1290]) {
      const page = await browser.newPage({
        viewport: { width, height: 900 },
        offline: true,
      });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!r.url().startsWith("file:") && !r.url().startsWith("blob:"))
          errors.push("network attempt");
      });
      await page.goto(pathToFileURL(file).href);
      await page.locator("#frame").waitFor({ state: "visible", timeout: 4000 });
      const check = await page.evaluate(() => {
        const all = JSON.parse(document.getElementById("records").textContent);
        for (const { scene, turn, by } of all.cases) {
          const display = document.querySelector("#scene");
          display.value = scene;
          document.querySelector("#turn").value = String(turn);
          display.onchange();
          if (document.documentElement.scrollWidth > innerWidth)
            return "overflow at " + scene;
          if (
            document.querySelectorAll(".mark").length !==
            Object.values(by).reduce((n, x) => n + x.runs.length, 0)
          )
            return "runs";
          if (document.querySelectorAll(".lane").length !== 4) return "rows";
        }
        return "ok";
      });
      assert.equal(check, "ok");
      assert.equal(await page.locator("#pairs tr").count(), 4);
      assert.match(await page.locator("#pairs").innerText(), /0 \/ 3/);
      await page.selectOption("#kind", "first");
      assert.equal(
        (await page.locator("#pairs").innerText()).match(/2 \/ 2/g).length,
        4,
      );
      await page.locator("#city").click();
      assert.match(await page.locator("#range").innerText(), /없습니다/);
      await page.locator("#gap").click();
      assert.match(await page.locator("#range").innerText(), /누락된 판 1/);
      await page.locator("#island").click();
      assert.match(await page.locator("#range").innerText(), /100,001원/);
      await page.locator("#editor summary").click();
      await page.locator("#input").fill("invalid,0");
      await page.locator("#inspect").click();
      assert.match(await page.locator("#range").innerText(), /CSV/);
      await page.locator("#erase").click();
      assert.equal(await page.locator("#input").inputValue(), "");
      if (width === 320 || width === 1290) {
        await page.locator("#probe").click();
        await page.locator("#hide").click();
        await page.waitForFunction(
          () => !document.querySelector("#probe").disabled,
          undefined,
          { timeout: 8000 },
        );
        assert.match(
          await page.locator("#reading").innerText(),
          /연속 1\d{3}ms/,
        );
      }
      const wait = page.waitForEvent("download");
      await page.locator("#download").click();
      const download = await wait;
      assert.equal(download.suggestedFilename(), "OfferWatch-Show.pyz");
      const bytes = fs.readFileSync(await download.path());
      assert.deepEqual(bytes, blob);
      if (width === 1290) await integration(page, bytes);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
  console.log(
    "Show · 180 condition views, 5 offline downloads, browser to local receipt and withdrawal OK",
  );
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
