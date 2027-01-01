"use strict";
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const { join } = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const { chromium } = require("playwright");
const root = join(__dirname, "..");
const html = join(root, "docs/swift.ko.html");
const data = JSON.parse(fs.readFileSync(join(root, "results/swift.json"), "utf8"));
const followup = JSON.parse(fs.readFileSync(join(root, "results/beacon.json"), "utf8"));
const review = JSON.parse(fs.readFileSync(join(root, "results/beacon-follow.json"), "utf8"));
const python = (expr) => execFileSync("python3", ["-B", "-c", expr], { cwd: root });
const source = python("from tools.swift_page import render;print(render(),end='')").toString("utf8");
const zip = python("from tools.swift_kit import package;import sys;sys.stdout.buffer.write(package())");
assert.equal(source, fs.readFileSync(html, "utf8"));
assert.equal(createHash("sha256").update(zip).digest("hex"), data.kit);

function verifyFollowup({ cases, round }) {
  const el = (id) => document.getElementById(id);
  const all = (q) => [...document.querySelectorAll(q)];
  const rows = Object.values(cases),
    modes =
      round === "first"
        ? ["push", "html", "product", "text", "both"]
        : ["push", "both", "direct", "select", "combined"];
  const num = (n) => n.toLocaleString("ko-KR");
  const format = (key, n) => num(n) + (key === "http" ? "회" : key === "bytes" ? " B" : "ms");
  const fields = ["valid_ms", "stale_ms", "http", "bytes", "gap_ms"];
  const valid = rows.filter((r) => r.valid),
    invalid = rows.filter((r) => !r.valid);
  const sum = (mode, k) => rows.reduce((v, row) => v + row.methods[mode][k], 0);
  const primary = () =>
    ["scenario", "group", "factor"].map((id) => el(id).value).join() +
    el("times").textContent +
    el("costs").textContent;
  const saved = primary();
  function expect(ok, label) {
    if (!ok) throw Error([innerWidth, el("beaconCase").value, el("beaconMetric").value, label].join(" "));
  }
  function select(id, value) {
    el(id).value = value;
    expect(el(id).value === value, id);
    el(id).dispatchEvent(new Event("change"));
  }
  const chosen = el("beaconCase").value,
    metric = el("beaconMetric").value;
  const button = document.querySelector('[data-round="' + round + '"]');
  button.click();
  expect(
    button.getAttribute("aria-pressed") === "true" && all("[data-round][aria-pressed=true]").length === 1,
    "round",
  );
  expect(chosen === el("beaconCase").value && metric === el("beaconMetric").value, "change lost selection");
  expect(el("beaconScope").textContent.startsWith(round === "first" ? "1차" : "후속 확인"), "scope");
  expect(el("beaconCase").length === rows.length, "followup count");
  const summary = all("#beaconTotals tr");
  expect(summary.length === modes.length, "summary count");
  for (const [i, mode] of modes.entries()) {
    const tr = summary[i];
    expect(tr.dataset.check === mode, "summary order");
    const missed = valid.filter((r) => !r.methods[mode].hit).length;
    const stale = invalid.filter((r) => r.methods[mode].stale_seen).length;
    expect(tr.cells[1].textContent === missed + " / " + valid.length, "missed opportunity");
    expect(
      tr.cells[2].querySelector("span").textContent === stale + " / " + invalid.length,
      "stale display count",
    );
    expect(
      tr.cells[2].querySelector("small").textContent === format("stale_ms", sum(mode, "stale_ms")),
      "stale duration",
    );
    expect(tr.cells[3].textContent === format("http", sum(mode, "http")), "extra requests");
    if (round === "first" ? mode === "text" || mode === "both" : i >= 2)
      expect(el("beaconCompare").textContent.includes(format("bytes", sum(mode, "bytes"))), "response bytes");
    if (round === "review" && i >= 2)
      expect(
        el("beaconCompare").textContent.includes(format("http", sum(mode, "probes"))),
        "condition request count",
      );
  }
  for (const key of fields.slice(0, 4)) {
    select("beaconMetric", key);
    const scale = Math.max(1, ...rows.flatMap((r) => modes.map((m) => r.methods[m][key])));
    for (const [id, row] of Object.entries(cases)) {
      select("beaconCase", id);
      const note = el("beaconNote").textContent;
      expect(note.includes(row.phase === "before" ? "표시 전" : "표시 중"), "change phase");
      expect(note.includes("알림 유효") === row.valid, "validity");
      expect(note.includes("오류") === row.outage, "outage");
      expect(note.includes("신호가 도착") === row.push, "signal delivery");
      const lines = all(".beaconRow");
      expect(lines.length === modes.length, "measurement count");
      for (const [i, mode] of modes.entries()) {
        const line = lines[i],
          m = row.methods[mode];
        expect(line.dataset.check === mode, "measurement order");
        expect((line.querySelector(".tag").textContent === "미표시") === !m.shown, "display observed");
        expect(!!line.querySelector(".tag.hit") === m.hit, "valid opportunity");
        expect(!!line.querySelector(".tag.miss") === m.stale_seen, "stale display");
        const probes = line.querySelector(".probes");
        if (round === "first") expect(!probes, "condition reads in first report");
        else expect(probes.textContent.endsWith(format("http", m.probes)), "condition reads");
        for (const t of m.unknown_ms) expect(note.includes(format("unknown_ms", t)), "unreadable frame");
        for (const field of fields) {
          expect(
            line.querySelector("." + field).textContent.endsWith(format(field, m[field])),
            "value " + field,
          );
        }
        expect(line.querySelector("strong").textContent === format(key, m[key]), "plotted value");
        const width = parseFloat(line.querySelector(".beaconTrack div").style.width);
        expect(Math.abs(width - (m[key] / scale) * 100) < 0.001, "shared scale");
      }
      for (const el of all("#beacon,#beacon select,.beaconRow,#beaconSummary th,#beaconSummary td"))
        expect(el.scrollWidth <= el.clientWidth + 2, "followup overflow " + el.className);
    }
  }
  expect(primary() === saved, "original comparison changed");
}

async function verify(page, width) {
  await page.setViewportSize({ width, height: 920 });
  await page.evaluate((data) => {
    const el = (id) => document.getElementById(id);
    const all = (q) => [...document.querySelectorAll(q)];
    const entries = Object.entries(data.cases);
    const num = (n) => n.toLocaleString("ko-KR", { maximumFractionDigits: 3 });
    const ms = (n) => num(n) + "ms";
    const time = (n) => (n / 1000).toFixed(3) + "초";
    function expect(ok, msg) {
      if (!ok) throw Error([innerWidth, el("scenario").value, msg].join(" "));
    }
    function choose(id, value) {
      el(id).value = value;
      expect(el(id).value === value, id);
      el(id).dispatchEvent(new Event("change"));
    }
    function fit() {
      expect(document.documentElement.scrollWidth <= innerWidth + 1, "page overflow");
      for (const item of all("section,button,.cost,select,.matrix,.clock")) {
        expect(item.scrollWidth <= item.clientWidth + 2, "overflow " + item.className);
      }
    }
    const buttons = all("[data-mode]");
    expect(buttons.length === 4 && el("scenario").length === entries.length, "matrix size");
    function costs(rows) {
      expect(all(".cost").length === 4, "cost count");
      for (const card of all(".cost")) {
        const id = card.dataset.arm;
        const sum = (k) => rows.reduce((n, [, v]) => n + Number(v.methods[id][k]), 0);
        for (const k of ["http", "callbacks", "sql", "cpu_us", "bytes"]) {
          const expected = k === "cpu_us" ? ms(sum(k) / 1000) : num(sum(k)) + (k === "bytes" ? " B" : "회");
          expect(card.querySelector("." + k).textContent === expected, "cost " + id + " " + k);
        }
        const expected =
          el("group").value === "all"
            ? "카트 " + sum("carts") + "회"
            : "표시 " + sum("hit") + " / " + rows.length + "건";
        expect(card.querySelector("strong").textContent === expected, "scope");
      }
    }
    for (const [key, row] of entries) {
      choose("scenario", key);
      expect(el("group").value === "single", "single case");
      if (row.eligible)
        expect(el("budget").textContent.includes(ms(row.deadline_ms - row.release_ms)), "allowance");
      costs([[key, row]]);
      for (const b of buttons) {
        b.click();
        const mode = b.dataset.mode;
        const m = row.methods[mode];
        expect(
          b.getAttribute("aria-pressed") === "true" && all(".matrix [aria-pressed=true]").length === 1,
          "selected",
        );
        expect(all(".cost.selected")[0].dataset.arm === mode, "selected costs");
        expect(!!b.querySelector(".hit") === m.hit, "actual display");
        expect(!!b.querySelector(".skip") === !row.eligible, "negative control");
        const margin = row.deadline_ms - m.checked_ms;
        const title =
          m.checked_ms === null ? "카트 확인 없음" : ms(Math.abs(margin)) + (margin < 0 ? " 초과" : " 여유");
        expect(b.querySelector(".margin").textContent === title, "margin");
        const marks = [
          row.saved_ms,
          row.release_ms,
          m.due_ms,
          m.dispatch_ms,
          m.second_ms,
          m.checked_ms,
          m.sent_ms,
          m.first_ms,
        ];
        const lines = all("#times li");
        expect(lines.length === marks.length, "stages");
        lines.forEach((li, i) => {
          const a = marks[i - 1],
            z = marks[i];
          expect(li.querySelector("span").textContent === (z == null ? "—" : time(z)), "clock " + i);
          const delta = z == null || a == null ? "—" : (z > a ? "+" : "") + ms(z - a);
          expect(li.querySelector("small").textContent === delta, "delta " + i);
        });
        if (m.hit)
          expect(
            el("conclusion").textContent.includes(time(m.visible_ms)) &&
              el("conclusion").textContent.includes(time(m.left_ms)),
            "duration",
          );
        if (row.eligible) expect(el("conclusion").textContent.includes(time(row.deadline_ms)), "deadline");
        fit();
      }
    }
    const stress = entries.filter(([k]) => /^r\d+$/.test(k));
    expect(all("#stress button").length === stress.length, "stress matrix");
    for (const b of all("#stress button")) {
      b.click();
      const key = b.dataset.case;
      const hits = Object.values(data.cases[key].methods).filter((m) => m.hit).length;
      expect(b.textContent.includes(hits + " / 4") && el("scenario").value === key, "stress selection");
      expect(el("condition").classList.contains("stress"), "stress warning");
    }
    for (const group of ["base", "slow", "stress", "negative", "all"]) {
      const rows = entries.filter(
        ([k, r]) =>
          group === "all" ||
          (group === "negative"
            ? !r.eligible
            : group === "stress"
              ? /^r\d+$/.test(k)
              : r.eligible && !/^r\d+$/.test(k) && !!r.delay_ms === (group === "slow")),
      );
      choose("group", group);
      costs(rows);
      for (const f of ["product", "cart"]) {
        choose("factor", f);
        for (const b of buttons) {
          b.click();
          const id = b.dataset.mode;
          const [x, y] =
            f === "cart"
              ? id.startsWith("html")
                ? ["html", "htmlbatch"]
                : ["api", "batch"]
              : id.endsWith("batch")
                ? ["htmlbatch", "batch"]
                : ["html", "api"];
          const metric = (arm) => rows.reduce((n, [, v]) => n + v.methods[arm].http, 0);
          const diff = metric(y) - metric(x);
          expect(
            el("trade").textContent.includes(
              diff === 0 ? "HTTP 같음" : "HTTP " + num(Math.abs(diff)) + "회 " + (diff < 0 ? "감소" : "증가"),
            ),
            "changed metric",
          );
          if (group === "all" || group === "negative") expect(el("paired").hidden, "pooled success suppressed");
          else {
            const matches = rows.map(([, v]) => [v.methods[x], v.methods[y]]);
            const gain = matches.filter(([a, b]) => !a.hit && b.hit).length;
            const loss = matches.filter(([a, b]) => a.hit && !b.hit).length;
            const common = matches
              .filter(([a, b]) => a.hit && b.hit)
              .map(([a, b]) => a.first_ms - b.first_ms)
              .sort((a, b) => a - b);
            const text = el("paired").textContent;
            expect(
              text.includes("추가로 표시 " + gain + "건") && text.includes("놓침 " + loss + "건"),
              "paired count",
            );
            if (common.length) {
              const k = Math.floor(common.length / 2);
              const delta = common.length % 2 ? common[k] : (common[k] + common[k - 1]) / 2;
              expect(
                text.includes(
                  delta === 0 ? "시간 차이 없음" : ms(Math.abs(delta)) + (delta > 0 ? " 빠름" : " 늦음"),
                ),
                "paired median",
              );
            } else expect(!text.includes("중앙값"), "no paired denominator");
          }
          fit();
        }
      }
    }
  }, data);
  await page.evaluate(verifyFollowup, { cases: followup.cases, round: "first" });
  await page.evaluate(verifyFollowup, { cases: review.cases, round: "review" });
  const [file] = await Promise.all([page.waitForEvent("download"), page.click("#download")]);
  assert.equal(file.suggestedFilename(), "OfferWatch-Swift.zip");
  assert.deepEqual(fs.readFileSync(await file.path()), zip);
  await file.delete();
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
      const errors = [],
        requests = [];
      context.on("request", (r) => requests.push(r.url()));
      const page = await context.newPage();
      page.setDefaultTimeout(7000);
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("websocket", (s) => errors.push(s.url()));
      if (variant === "source") await page.setContent(source);
      else await page.goto(pathToFileURL(html).href);
      assert.equal(await page.textContent("#sha"), data.kit);
      for (const summary of await page.locator("summary").all()) await summary.click();
      for (const width of [320, 390, 768, 1280]) {
        await verify(page, width);
        console.log(
          variant,
          width,
          Object.keys(data.cases).length,
          "timing cases,",
          Object.keys(followup.cases).length,
          "cases per round with five screens, costs and ZIP ok",
        );
      }
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, variant === "source" ? [] : [pathToFileURL(html).href]);
      await context.close();
    }
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
