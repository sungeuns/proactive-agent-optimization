"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const { chromium } = require("playwright");
const root = join(__dirname, "..");
const local = join(root, "docs/wire.ko.html");
const data = JSON.parse(readFileSync(join(root, "results/wire.json"), "utf8"));
const py = (expr) => execFileSync("python3", ["-B", "-c", expr], { cwd: root });
const source = py("from tools.wire_page import render; print(render(),end='')").toString("utf8");
const zip = py("from tools.nativewatch_kit import package; import sys;sys.stdout.buffer.write(package())");
const diagnostic = py("from tools.wire_kit import package; import sys;sys.stdout.buffer.write(package())");
assert.equal(source, readFileSync(local, "utf8"));
assert.equal(createHash("sha256").update(zip).digest("hex"), data.kit);

async function verify(page, width) {
  await page.setViewportSize({ width, height: 940 });
  await page.evaluate((data) => {
    const el = (id) => document.getElementById(id);
    const all = (selector) => [...document.querySelectorAll(selector)];
    const cases = Object.entries(data.cases);
    const eligible = cases.filter(([, r]) => r.eligible);
    const num = (x) => x.toLocaleString("ko-KR");
    const time = (x) => (x / 1000).toFixed(Number.isInteger(x) ? 3 : 4) + "초";
    function expect(condition, label) {
      if (!condition) throw Error([label, innerWidth, el("scenario").value, el("method").value].join(" "));
    }
    function change(id, value) {
      el(id).value = value;
      expect(el(id).value === String(value), id);
      el(id).dispatchEvent(new Event(id === "threshold" ? "input" : "change"));
    }
    function fit() {
      expect(document.documentElement.scrollWidth <= innerWidth + 1, "overflow");
      for (const section of all("section")) expect(section.scrollWidth <= section.clientWidth + 1, "section");
    }
    expect(el("scenario").length === cases.length, "case count");
    expect(el("method").length === 6, "methods");
    expect(
      all("a").every((link) => link.getAttribute("href").startsWith("#")),
      "offline",
    );
    for (const [key, row] of cases) {
      change("scenario", key);
      for (const [id, m] of Object.entries(row.methods)) {
        change("method", id);
        const money = (x) => (x == null ? "—" : num(x) + "원");
        expect(el("before").textContent === "저장 중 " + money(row.during_save), "before price");
        expect(el("after").textContent === "요청 종료 시 " + money(row.confirmed_price), "final price");
        const points = [
          row.saved_ms,
          m.due_ms,
          m.dispatch_ms,
          m.second_ms,
          m.checked_ms,
          m.sent_ms,
          m.first_ms,
        ];
        const marks = all(".step");
        expect(marks.length === points.length, "step count");
        marks.forEach((node, i) => {
          expect(
            node.querySelector("strong").textContent === (points[i] === null ? "—" : time(points[i])),
            "stage " + i,
          );
          if (i && points[i] != null && points[i - 1] != null) {
            const delta = points[i] - points[i - 1];
            expect(
              node.querySelector("small").textContent === (delta > 0 ? "+" : "") + num(delta) + "ms",
              "signed delta",
            );
          }
        });
        if (m.hit && row.saved_ms !== null)
          expect(el("answer").textContent === time(m.first_ms - row.saved_ms), "latency");
        expect(all("#history li").length === row.history.length, "queue");
        all("#history li").forEach((card, index) => {
          const h = row.history[index];
          expect(card.textContent.startsWith(time(h.at) + " · " + h.status), "webhook");
          const visible = h.kind === "future" && h.status === 200 && id === "plan";
          expect(card.textContent.includes("시작 예정") === visible, "disclosure");
          if (visible) expect(card.textContent.includes(h.start + "초 시작 예정"), "date");
          expect(card.classList.contains("error") === (h.status === 503), "retry");
          const action = new Map(m.events).get(h.index);
          if (action !== undefined) expect(card.textContent.includes(time(action) + " 조회 예정"), "notice");
        });
        expect(el("chosen").value === id && el("baseline").value !== id, "selection");
        expect(
          all(".line.selected")[0].dataset.method === id && all(".metric.selected")[0].dataset.method === id,
          "highlight",
        );
        fit();
      }
      expect(all(".line").length === 6, "line count");
      for (const line of all(".line")) {
        const m = row.methods[line.dataset.method];
        expect(!!line.querySelector(".hit") === m.hit && !!line.querySelector(".screen") === m.hit, "hit");
        expect(!!line.querySelector(".period") === (row.start !== null), "period");
        expect(line.querySelector(".second").textContent === time(m.second_ms) + " 조회", "timer");
        expect(
          line.querySelector(".cost").textContent ===
            "카트 " + m.carts + " · HTTP " + m.http + " · " + num(m.bytes) + " B",
          "traffic",
        );
        if (m.hit)
          expect(
            line.textContent.includes(time(m.first_ms)) && line.textContent.includes(time(m.visible_ms)),
            "screen",
          );
      }
    }
    for (const id of Object.keys(data.totals)) {
      change("chosen", id);
      expect(el("method").value === id, "sync");
      const misses = eligible.filter(([, r]) => !r.methods[id].hit);
      if (misses.length) {
        change("scenario", cases.find(([, r]) => !r.eligible || r.methods[id].hit)[0]);
        const seen = new Set();
        for (const [k] of misses) {
          el("miss").click();
          expect(!data.cases[el("scenario").value].methods[id].hit, "miss");
          seen.add(el("scenario").value);
        }
        expect(seen.size === misses.length, "cycle");
      } else expect(el("miss").disabled, "no miss");
      for (const other of Object.keys(data.totals)) {
        if (other === id) continue;
        change("baseline", other);
        const cells = [0, 0, 0, 0],
          deltas = [];
        for (const [, r] of eligible) {
          const a = r.methods[id],
            b = r.methods[other];
          cells[a.hit ? (b.hit ? 0 : 1) : b.hit ? 2 : 3]++;
          if (a.hit && b.hit) deltas.push(b.first_ms - a.first_ms);
        }
        const text = el("difference").textContent;
        const counts = [...text.matchAll(/(\d+)건/g)].map((m) => Number(m[1])).slice(0, 4);
        expect(JSON.stringify(counts) === JSON.stringify(cells), "pairs");
        if (deltas.length) {
          deltas.sort((a, b) => a - b);
          const k = Math.floor(deltas.length / 2);
          const median = deltas.length % 2 ? deltas[k] : (deltas[k - 1] + deltas[k]) / 2;
          expect(text.includes(num(Math.abs(median)) + "ms"), "median");
        }
        fit();
      }
    }
    expect(all(".metric").length === 6, "totals");
    for (const ms of [250, 1000, 2000, 8000]) {
      change("threshold", ms);
      expect(el("thresholdText").textContent === (ms / 1000).toFixed(2) + "초", "target");
      for (const card of all(".metric")) {
        const id = card.dataset.method,
          t = data.totals[id];
        const hits = eligible.filter(
          ([, r]) => r.methods[id].hit && r.saved_ms !== null && r.methods[id].first_ms <= r.saved_ms + ms,
        );
        expect(card.querySelector(".inTime").textContent === "목표 이내 " + hits.length + "건", "timely");
        expect(card.querySelector("strong").textContent === String(t.hit), "aggregate");
        expect(
          card.querySelector(".calls").textContent === "카트 " + t.carts + " · HTTP " + t.http,
          "requests",
        );
        expect(card.querySelector(".bytes").textContent === num(t.bytes) + " B", "bytes");
        if (t.left_median !== null)
          expect(
            card.querySelector(".left").textContent.includes(num(t.left_median) + "ms"),
            "remaining time",
          );
      }
    }
    for (const b of all("#shortcuts button")) {
      b.click();
      expect(el("scenario").value === b.dataset.key && b.getAttribute("aria-pressed") === "true", "quick");
    }
    fit();
  }, data);
  for (const [id, filename, bytes] of [
    ["download", "OfferWatch-Native.zip", zip],
    ["diagnostic", "OfferWatch-Wire.zip", diagnostic],
  ]) {
    const [file] = await Promise.all([page.waitForEvent("download"), page.click("#" + id)]);
    assert.equal(file.suggestedFilename(), filename);
    assert.deepEqual(readFileSync(await file.path()), bytes);
    await file.delete();
  }
}
(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const variant of ["source", "published"]) {
      const context = await browser.newContext({
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const requests = [],
        errors = [];
      context.on("request", (r) => requests.push(r.url()));
      const page = await context.newPage();
      page.setDefaultTimeout(6000);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("websocket", (s) => errors.push(s.url()));
      if (variant === "source") await page.setContent(source);
      else await page.goto(pathToFileURL(local).href);
      assert.equal(await page.textContent("#sha"), data.kit);
      assert.equal(
        await page.textContent("#diagnosticSha"),
        createHash("sha256").update(diagnostic).digest("hex"),
      );
      for (const summary of await page.locator("summary").all()) await summary.click();
      for (const width of [320, 390, 768, 1280]) {
        await verify(page, width);
        console.log(
          variant,
          width,
          Object.keys(data.cases).length,
          "cases, 6 methods, all pairs and ZIP verified",
        );
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, variant === "source" ? [] : [pathToFileURL(local).href]);
      await context.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
