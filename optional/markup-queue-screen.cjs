"use strict";
// Validate the visible comparison and each bar against the unprojected records.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");
const docs = pathToFileURL(path.join(root, "docs") + path.sep).href;
const records = ["first", "repeat"].flatMap((run) => {
  const file = path.join(
    root,
    "results/measured/markup-queue-" + run + ".json",
  );
  const record = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(record.run, run);
  assert.equal(record.rows.length, 18);
  assert.equal(record.end, 3000000);
  const first = record.rows.find((r) => r.mode.startsWith("shared"));
  return record.rows.map((r) => {
    assert.equal(r.groups.length, 6);
    const groups = r.groups.map((g) => ({
      start: g.start,
      finish: g.finish,
      send: g.send,
      receipt: g.receipt,
      insert: g.insert,
      ack: g.ack,
      revoked: g.revokedAt !== null,
      hits:
        g.ack !== null && g.ack < record.end
          ? g.screens.filter((s) => s.visible).length
          : 0,
    }));
    return {
      run,
      mode: r.mode,
      kind: r.kind,
      groups,
      startup: r === first ? record.shared.startup_us : 0,
    };
  });
});

const orders = ["first", "repeat"].flatMap((run) => {
  const file = path.join(
    root,
    "results/measured/markup-receipt-" + run + ".json",
  );
  const record = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(record.run, run);
  assert.equal(record.end, 3000000);
  assert.equal(record.rows.length, 13);
  return record.rows.map((row) => {
    const states = row.groups.flatMap((g) =>
      g.recipients.map((p) => {
        if (p.revokedAt !== null) return "revoked";
        if (g.send === null) return "idle";
        if (p.screen?.visible && p.ack !== null && p.ack < record.end)
          return "hit";
        return p.receipt < record.end ? "held" : "late";
      }),
    );
    assert.equal(states.length, 24);
    return { run, kind: row.kind, mode: row.mode, states };
  });
});

async function check(page, width, language) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto(
    docs + "markup-flight.ko.html?lang=" + language + "#flight-queue",
  );
  assert.equal(await page.locator("html").getAttribute("lang"), language);
  assert.equal(
    await page.locator("#queue-jump").getAttribute("href"),
    "#flight-queue",
  );
  await page.locator("#queue-run").selectOption("repeat");
  await page.locator("#queue-case").selectOption("price");
  await page
    .locator('#queue-methods button[data-mode="fileOverlap"]')
    .press("Enter");
  const detail = page.locator("#queue-receipt");
  assert.equal(await detail.getAttribute("open"), null);
  await detail.locator("summary").press("Enter");
  await page.locator("#queue-inbox").selectOption("last");
  await page.locator("#queue-attempt").selectOption("repeat");
  const mode = page.locator("#queue-recipients strong").first();
  const priorMode = await mode.textContent();
  const prior = await page.locator("#queue-title").textContent();
  await page.locator("#language").click();
  assert.notEqual(await mode.textContent(), priorMode);
  assert.equal(await page.locator("#queue-inbox").inputValue(), "last");
  assert.equal(await page.locator("#queue-attempt").inputValue(), "repeat");
  assert.notEqual(await page.locator("#queue-title").textContent(), prior);
  assert.equal(await page.locator("#queue-run").inputValue(), "repeat");
  assert.equal(await page.locator("#queue-case").inputValue(), "price");
  assert.equal(
    await page
      .locator('#queue-methods [aria-pressed="true"]')
      .getAttribute("data-mode"),
    "fileOverlap",
  );
  return page.evaluate(
    ({ rows, orders }) => {
      const el = (id) => document.getElementById("queue-" + id);
      const eq = (value, target, label) => {
        if (value !== target)
          throw Error(label + " expected " + target + " saw " + value);
      };
      const choose = (id, value) => {
        el(id).value = value;
        eq(el(id).value, value, id);
        el(id).dispatchEvent(new Event("change", { bubbles: true }));
      };
      const buttons = [...el("methods").children];
      eq(buttons.length, 4, "modes");
      const sum = (groups) => groups.reduce((n, g) => n + g.hits, 0);
      const controls = ["reprice", "revoke"];
      const en = document.documentElement.lang === "en";
      for (const b of buttons) {
        const trials = rows.filter(
          (r) => r.mode === b.dataset.mode && !controls.includes(r.kind),
        );
        eq(trials.length, 8, b.dataset.mode);
        eq(
          b.querySelector("strong").textContent,
          sum(trials.flatMap((r) => r.groups)) + "/192",
          b.dataset.mode,
        );
      }
      for (const row of rows) {
        choose("run", row.run);
        choose("case", row.kind);
        const key = row.run + "/" + row.kind + "/" + row.mode;
        const control = controls.includes(row.kind);
        eq(buttons.filter((b) => !b.disabled).length, control ? 1 : 4, key);
        const option = buttons.find((b) => b.dataset.mode === row.mode);
        option.click();
        eq(option.getAttribute("aria-pressed"), "true", key);
        const result = el("result").textContent;
        if (!control) {
          eq(result.includes(sum(row.groups) + "/24"), true, key);
          eq(result.includes(row.groups.at(-1).hits + "/4"), true, key);
        } else if (row.kind === "reprice") {
          eq(result.includes("101,500"), true, key);
        } else {
          const n = row.groups.filter((g) => g.revoked).length;
          eq(result.includes(en ? n + " watches" : n + "건이 철회"), true, key);
        }
        if (row.startup)
          eq(result.includes(row.startup / 1000 + " ms"), true, key);
        const chart = el("chart");
        eq(chart.children.length, 7, key);
        const axis = chart.firstElementChild.children[1].textContent;
        const scale = Number(axis.match(/([0-9]+) ms$/)[1]) * 1000;
        for (const [i, g] of row.groups.entries()) {
          const line = chart.children[i + 1];
          eq(line.querySelector("b").textContent, String(g.hits), key);
          eq(
            line.lastElementChild.lastElementChild.textContent,
            g.ack === null ? "—" : String(g.ack / 1000),
            key,
          );
          const bars = [...line.querySelectorAll("rect")];
          eq(bars.length, g.send === null ? 3 : 4, key);
          const toUs = (bar, name) =>
            Math.round((parseFloat(bar.getAttribute(name)) * scale) / 100);
          eq(toUs(bars[1], "x"), g.start, key);
          eq(toUs(bars[1], "width"), g.finish - g.start, key);
          eq(toUs(bars.at(-1), "x"), 3000000, key);
          if (g.send !== null) {
            eq(toUs(bars[2], "x"), g.send, key);
            eq(
              toUs(bars[2], "width"),
              (g.ack ?? g.insert ?? g.receipt) - g.send,
              key,
            );
          }
        }
        eq(document.documentElement.scrollWidth, innerWidth, key);
        for (const box of document.querySelectorAll(
          "#flight-queue, #queue-methods button, #queue-chart > div, #queue-chart > div > span",
        )) {
          if (box.scrollWidth > box.clientWidth + 1)
            throw Error(key + " overflow " + box.outerHTML.slice(0, 120));
        }
      }
      const matrix = el("recipients");
      const count = (states) =>
        states.filter((s) => s === "hit").length +
        "/" +
        (states.length - states.filter((s) => s === "revoked").length);
      for (const row of orders) {
        choose("attempt", row.run);
        choose("inbox", row.kind);
        const key = row.run + "/" + row.kind + "/" + row.mode;
        const slow = row.kind === "first" ? 0 : row.kind === "last" ? 23 : -1;
        const pooled = orders
          .filter((r) => r.kind === row.kind && r.mode === row.mode)
          .flatMap((r) => r.states);
        eq(
          [...matrix.children].map((n) => n.dataset.mode).join(","),
          row.kind === "revoke" ? "each" : "wait,groups,each",
          key,
        );
        const line = matrix.querySelector('[data-mode="' + row.mode + '"]');
        const totals = [...line.querySelectorAll("h3 span")].map((n) =>
          n.textContent.split(" ").at(-1),
        );
        const expected = [count(row.states), count(pooled)];
        if (slow >= 0)
          expected.push(count(row.states.filter((_, i) => i !== slow)));
        eq(totals.join(","), expected.join(","), key);
        const strip = line.querySelector("ol");
        eq(
          getComputedStyle(strip).gridTemplateColumns.split(" ").length,
          innerWidth <= 780 ? 12 : 24,
          key,
        );
        eq(strip.children.length, 24, key);
        for (const [i, state] of row.states.entries()) {
          const marker = strip.children[i];
          eq(marker.dataset.state, state, key);
          eq(marker.classList.contains("slow"), i === slow, key);
          eq(
            marker.textContent,
            { idle: "—", late: "×", held: "!", revoked: "↩" }[state] ??
              String(i + 1),
            key,
          );
          eq(
            marker.getAttribute("aria-label").startsWith(i + 1 + " · "),
            true,
            key,
          );
          eq(marker.scrollWidth <= marker.clientWidth + 1, true, key);
        }
        eq(document.documentElement.scrollWidth, innerWidth, key);
      }
      return rows.length + orders.length;
    },
    { rows: records, orders },
  );
}

async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    page.setDefaultTimeout(6500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.route("**/*", (route) => {
      const url = route.request().url();
      if (url.startsWith(docs) && route.request().method() === "GET")
        return route.continue();
      errors.push(url);
      return route.abort();
    });
    let count = 0;
    for (const width of [1280, 820, 390, 320])
      for (const lang of ["ko", "en"]) count += await check(page, width, lang);
    await page.goto(docs + "markup-flight.ko.html#queue-receipt");
    assert.equal(await page.locator("#queue-recipients").isVisible(), true);
    assert.deepEqual(errors, []);
    console.log(
      "Verified cart intervals and individual inbox outcomes in",
      count,
      "bilingual views.",
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
