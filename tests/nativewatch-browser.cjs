"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const { join } = require("node:path");
const fs = require("node:fs");
const root = join(__dirname, "..");
const local = join(root, "docs/nativewatch.ko.html");
const trials = JSON.parse(fs.readFileSync(join(root, "results/nativewatch.json"), "utf8"));
const python = (expr) => execFileSync("python3", ["-B", "-c", expr], { cwd: root });
const source = python("from tools.nativewatch_page import render;print(render(),end='')").toString("utf8");
const archive = python(
  "from tools.nativewatch_kit import package;import sys;sys.stdout.buffer.write(package())",
);
const checksum = createHash("sha256").update(archive).digest("hex");
assert.equal(source, fs.readFileSync(local, "utf8"));
assert.notEqual(checksum, trials.kit);
assert.equal(Object.keys(trials.cases).length, 12);
assert.equal(Object.keys(trials.totals).length, 8);

async function verify(page, width) {
  await page.setViewportSize({ width, height: 940 });
  await page.evaluate((trials) => {
    const get = (id) => document.getElementById(id);
    const entries = Object.entries;
    const all = (sel) => [...document.querySelectorAll(sel)];
    const num = (x) => x.toLocaleString("ko-KR");
    const time = (ms) => (ms / 1000).toFixed(Number.isInteger(ms) ? 3 : 4) + "초";
    function expect(ok, msg) {
      if (!ok) throw new Error([innerWidth, get("scenario").value, get("method").value, msg].join(" "));
    }
    function select(id, key) {
      get(id).value = key;
      expect(get(id).value === key, id);
      get(id).dispatchEvent(new Event("change"));
    }
    const fit = () => expect(document.documentElement.scrollWidth <= innerWidth + 1, "overflow");
    expect(get("scenario").length === 12 && get("method").length === 8, "selectors");
    for (const [key, row] of entries(trials.cases)) {
      select("scenario", key);
      for (const [mode, m] of entries(row.methods)) {
        select("method", mode);
        const cards = all("#queue li");
        expect(cards.length === row.history.length, "queue jobs");
        cards.forEach((card, i) => {
          const h = row.history[i];
          expect(card.querySelector(".ready").textContent === time(h.at) + " 웹훅 준비", "timestamp");
          expect(card.textContent.includes(num(h.bytes) + " B"), "wire bytes");
          if (h.kind === "active")
            expect(card.textContent.includes(row.eligible ? "97,500원" : "97,501원"), "price");
          const planned = card.querySelector(".future");
          expect(!!planned === (mode === "plan" && h.kind === "future"), "future disclosure");
          if (planned) expect(planned.textContent === h.start + "초 시작 예정", "booking");
        });
        expect(all("#queue .action").length === m.events.length, "actions");
        all("#queue .action").forEach((n, i) => expect(n.textContent.endsWith(time(m.events[i][1])), "wake"));
        expect(get("stat").textContent.includes(time(m.second_ms)), "last check");
        expect(
          all(".row.selected")[0].dataset.method === mode &&
            all(".metric.selected")[0].dataset.method === mode,
          "selection",
        );
        fit();
      }
      expect(all(".row").length === 8 && all(".metric").length === 8, "method count");
      for (const line of all(".row")) {
        const m = row.methods[line.dataset.method];
        expect(!!line.querySelector(".hit") === m.hit, "hit");
        expect(!!line.querySelector(".display") === m.hit, "visible");
        expect(!!line.querySelector(".band") === !!row.start, "band");
        expect(line.querySelector(".second").textContent === time(m.second_ms) + " 조회", "tick");
        expect(
          line.querySelector(".cost").textContent ===
            "카트 " + m.carts + " · HTTP " + m.http + " · " + num(m.bytes) + " B",
          "traffic",
        );
        if (m.hit)
          expect(
            line.textContent.includes(time(m.first_ms)) && line.textContent.includes(time(m.visible_ms)),
            "display time",
          );
      }
      for (const card of all(".metric")) {
        const total = trials.totals[card.dataset.method];
        expect(
          card.querySelector("strong").textContent === total.hit + " / " + trials.eligible + "건",
          "totals",
        );
        expect(
          card.querySelector(".calls").textContent === "카트 " + total.carts + " · HTTP " + total.http,
          "calls",
        );
        expect(card.querySelector(".bytes").textContent === num(total.bytes) + " B", "bytes");
        expect(card.querySelector(".left").textContent.includes(time(total.left_median)), "time left");
      }
    }
    for (const opt of [...get("shop").options]) {
      select("shop", opt.value);
      expect(
        get("method").value === opt.value &&
          get("advice").textContent.includes(trials.totals[opt.value].hit + "건"),
        "shop",
      );
      fit();
    }
    for (const button of all("[data-case]")) {
      button.click();
      expect(get("scenario").value === button.dataset.case, "shortcut");
    }
    select("scenario", "merged");
    expect(all(".joined").length === 2 && all("#queue li").length === 1, "coalescing");
    get("inspect").click();
    expect(document.activeElement === get("scenario"), "focus");
    expect(all("a").length === 1 && all("a")[0].getAttribute("href") === "shift.ko.html", "link");
  }, trials);
  const [file] = await Promise.all([page.waitForEvent("download"), page.click("#download")]);
  assert.equal(file.suggestedFilename(), "OfferWatch-Native.zip");
  assert.deepEqual(fs.readFileSync(await file.path()), archive);
  await file.delete();
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const kind of ["source", "published"]) {
      const context = await browser.newContext({
        offline: true,
        locale: "ko-KR",
        acceptDownloads: true,
        serviceWorkers: "block",
      });
      const errors = [],
        requests = [];
      context.on("request", (r) => requests.push(r.url()));
      const page = await context.newPage();
      page.setDefaultTimeout(6000);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("websocket", (s) => errors.push(s.url()));
      if (kind === "source") await page.setContent(source);
      else await page.goto(pathToFileURL(local).href);
      assert.equal(await page.inputValue("#scenario"), "detail");
      assert.equal(await page.textContent("#measured"), trials.kit);
      assert.equal(await page.textContent("#release"), checksum);
      for (const summary of await page.locator("summary").all()) await summary.click();
      for (const width of [320, 390, 768, 1280]) {
        await verify(page, width);
        console.log(kind, width, "12 scenarios × 8 modes, download ok");
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, kind === "source" ? [] : [pathToFileURL(local).href]);
      await context.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
