"use strict";
// Delayed on-page display in an offline Chromium tab with simulated calendar time.
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path");
const { createHash } = require("node:crypto");
const clock = require("../tools/catch-clock.js");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "results/measured/catch-clock-screen.json");
const pin = "5b9b41d4323b6f04f7fce5de63d1e2051046f34ec520a14737a78caaace9f643";
const initialScreens =
  "9c51d5d4a360fa68fa61167796887807fb61e7a70d30ec60982d75877fa37c84";
const digest = (x) => createHash("sha256").update(x).digest("hex");
function sources() {
  const out = {};
  for (const name of [
    "tools/catch-clock.js",
    "optional/catch_clock_screen.cjs",
    "research/catch-clock-screen-plan.ko.md",
  ]) {
    out[name] = digest(
      fs.readFileSync(path.join(root, name), "utf8").replace(pin, ""),
    );
  }
  return out;
}
const base = Date.UTC(2026, 0, 1),
  day = 86400000;
const iso = (time) => new Date(time).toISOString().slice(0, 10);
function* trials() {
  let n = 0;
  for (const limit of [2, 8])
    for (const wait of [1000, 1800, 2000])
      for (let shift = 0; shift < 8; shift++) {
        const midnight = base + day * (n++ * 4 + 2);
        const before = iso(midnight - 2 * day),
          today = iso(midnight - day),
          tomorrow = iso(midnight),
          later = iso(midnight + day);
        const keys = Array.from({ length: 8 }, (_, i) =>
          String.fromCharCode(65 + ((i + shift) % 8)),
        );
        const old = keys.map((s) => [s, 10000, s + "old", before, today]);
        // Stable, paused, corrected, withdrawn, equal and reused, then 3 urgent.
        const next = [9000, 8800, 8400, 8600, 10000, 8200, 10000, 8500].map(
          (price, i) => [
            keys[i],
            price,
            keys[i] + (i === 4 || i === 7 ? "old" : "new"),
            today,
            i >= 5 ? tomorrow : later,
          ],
        );
        const laterRows = next.filter(([, , , , end]) => end > tomorrow);
        clock.validate([
          [before, old],
          [today, next],
          [tomorrow, laterRows],
        ]);
        yield {
          at: midnight - 2000,
          wait,
          limit,
          shift,
          before,
          today,
          old,
          next,
          keys,
        };
      }
}

// Browser path. Parse the generated table in a real DOM, without the Node decoder.
function arm(fixture) {
  const { at, wait, limit, before, today, old, next, keys } = fixture;
  if (Date.now() !== at) throw Error("Wrong clock");
  const panels = document.querySelector("main");
  panels.replaceChildren();
  function read(rows, mode, format) {
    const pair = OfferClock.pair(rows.map((r) => OfferClock.project(r, mode)));
    if (format === "json") return JSON.parse(pair.json);
    const table = new DOMParser()
      .parseFromString(pair.html, "text/html")
      .querySelector("table");
    return Array.from(table.rows, (r) =>
      Array.from(r.cells, (c, i) =>
        i === 1 ? Number(c.textContent) : c.textContent,
      ),
    );
  }
  let live = next;
  const consent = new Set(keys);
  setTimeout(() => {
    live = next
      .filter((r) => r[0] !== keys[1])
      .map((r) => (r[0] === keys[2] ? [r[0], 7900, ...r.slice(2)] : r));
    consent.delete(keys[3]);
  }, 1500);
  setTimeout(() => {
    live = live.filter((r) => r[4] > new Date().toISOString().slice(0, 10));
  }, 2000);
  for (const mode of OfferClock.modes)
    for (const policy of ["queue", "earlier", "final", "reserve", "planned"])
      for (const fmt of ["html", "json"]) {
        const guard =
          policy === "reserve" ? 2000 : policy === "planned" ? wait : 0;
        if (guard && mode !== "end" && mode !== "lowerFirst") continue;
        const panel = document.createElement("section");
        panels.append(panel);
        const title = document.createElement("b");
        title.textContent = [mode, policy, fmt].join(" ");
        panel.append(title);
        const visit = OfferClock.agent(mode, limit);
        if (visit(before, read(old, mode, fmt)).length)
          throw Error("Registration produced a card");
        const fresh = read(next, mode, fmt);
        const picks = visit(
          today,
          guard
            ? fresh.filter((r) => Date.parse(r[3]) > Date.now() + guard)
            : fresh,
        );
        panel.dataset.picks = picks.join("");
        let snapshot;
        if (policy === "earlier")
          setTimeout(() => {
            panel.dataset.read = String(Date.now() - at);
            snapshot = read(live, mode, fmt);
          }, wait - 600);
        setTimeout(() => {
          panel.dataset.shown = String(Date.now() - at);
          if (policy === "final" || guard) {
            panel.dataset.read = String(Date.now() - at);
            snapshot = read(live, mode, fmt);
          }
          for (const sku of picks) {
            if (!consent.has(sku)) continue;
            const record = fresh.find((r) => r[0] === sku);
            if (policy !== "queue") {
              if (
                !snapshot ||
                !snapshot.some(
                  (r) => JSON.stringify(r) === JSON.stringify(record),
                )
              )
                continue;
              if (record.length === 4 && Date.now() >= Date.parse(record[3]))
                continue;
            }
            const card = document.createElement("div");
            card.textContent = sku + " · " + record[1] + "원";
            panel.append(card);
          }
        }, wait);
      }
}
function inspect() {
  if (document.visibilityState !== "visible") throw Error("Tab hidden");
  return Array.from(document.querySelectorAll("section"), (panel) => [
    panel.querySelector("b").innerText,
    panel.dataset.picks,
    Number(panel.dataset.read || 0),
    Number(panel.dataset.shown),
    Array.from(panel.querySelectorAll("div"), (el) => {
      const r = el.getBoundingClientRect();
      if (
        !el.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) ||
        r.width <= 0 ||
        r.height <= 0 ||
        r.x < 0 ||
        r.y < 0 ||
        r.bottom > innerHeight ||
        r.right > innerWidth ||
        el.scrollWidth > el.clientWidth ||
        el.scrollHeight > el.clientHeight ||
        document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) !== el
      )
        throw Error("Obscured card");
      return el.innerText;
    }),
  ]);
}
async function replay() {
  const browser = await require("playwright").chromium.launch();
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      offline: true,
      serviceWorkers: "block",
      timezoneId: "UTC",
      viewport: { width: 1512, height: 1410 },
    });
    const errors = [],
      traces = [];
    page.on("request", (r) => errors.push(r.url()));
    page.on("pageerror", (e) => errors.push(e.message));
    await page.clock.install({ time: new Date(base) });
    await page.clock.pauseAt(new Date(base + 3600000));
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><title>모의 상점</title><style>main{display:grid;grid-template-columns:repeat(6,1fr);gap:4px;font:14px/18px sans-serif}section{height:164px;background:#f8f8f8;text-align:center}div{white-space:nowrap}</style><main></main></html>',
    );
    await page.addScriptTag({ path: path.join(root, "tools/catch-clock.js") });
    for (const t of trials()) {
      await page.clock.fastForward(
        t.at - (await page.evaluate(() => Date.now())),
      );
      await page.evaluate(arm, t);
      await page.clock.runFor(t.wait - 1);
      const pre = await page.evaluate(() => [
        Date.now(),
        document.querySelectorAll("section div").length,
        document.querySelectorAll("[data-shown]").length,
      ]);
      assert.deepEqual(pre, [t.at + t.wait - 1, 0, 0]);
      await page.clock.runFor(1);
      traces.push(await page.evaluate(inspect));
      assert.deepEqual(errors, []);
    }
    return { version: browser.version(), traces };
  } finally {
    await browser.close();
  }
}
// Compute expected selections on Node using the same watch policy. Evaluate
// downstream events independently by SKU role and scheduled clock offsets.
function expected() {
  const summaries = [],
    screens = [];
  let panels = 0,
    visible = 0,
    group;
  for (const t of trials()) {
    const { limit, wait, shift, keys } = t;
    const boards = [];
    screens.push(boards);
    if (shift === 0) {
      group = { limit, wait, rows: {} };
      summaries.push(group);
    }
    for (const mode of clock.modes) {
      const deadline = mode === "end" || mode === "lowerFirst";
      const strategies = ["queue", "earlier", "final"];
      if (deadline) strategies.push("reserve", "planned");
      for (const policy of strategies) {
        const agent = clock.agent(mode, limit);
        const input = (rows) => rows.map((r) => clock.project(r, mode));
        assert.deepEqual(agent(t.before, input(t.old)), []);
        const skipUrgent =
          policy === "reserve" || (policy === "planned" && wait === 2000);
        const picked = agent(
          t.today,
          input(skipUrgent ? t.next.slice(0, 5) : t.next),
        );
        assert.ok(
          picked.length <= limit && new Set(picked).size === picked.length,
        );
        const tag = mode + " " + policy;
        const s = (group.rows[tag] ??= {
          selected: 0,
          withdrawn: 0,
          held: 0,
          valid: 0,
          stopped: 0,
          repriced: 0,
          expired: 0,
        });
        const cards = [];
        const readAt =
          policy === "queue" ? 0 : policy === "earlier" ? wait - 600 : wait;
        for (const sku of picked) {
          s.selected++;
          const i = keys.indexOf(sku);
          assert.ok(i >= 0);
          const failure =
            wait >= 1500 && i === 1
              ? "stopped"
              : wait >= 1500 && i === 2
                ? "repriced"
                : wait === 2000 && i >= 5
                  ? "expired"
                  : null;
          if (i === 3 && wait >= 1500) {
            s.withdrawn++;
            continue;
          }
          if (
            failure &&
            (readAt === wait ||
              (policy === "earlier" && deadline && failure === "expired"))
          ) {
            s.held++;
            continue;
          }
          cards.push(sku + " · " + t.next[i][1] + "원");
          s[failure || "valid"]++;
        }
        for (const fmt of ["html", "json"]) {
          boards.push([tag + " " + fmt, picked.join(""), readAt, wait, cards]);
          visible += cards.length;
          panels++;
        }
      }
    }
  }
  const initial = screens.map((boards) =>
    boards.filter(([key]) => / (queue|earlier|final) /.test(key)),
  );
  assert.equal(digest(JSON.stringify(initial)), initialScreens);
  return { screens, outcome: { panels, visible, summaries } };
}
async function main() {
  const args = process.argv.slice(2),
    action = args[0];
  assert.ok(
    !args.length ||
      (args.length === 1 && ["--measure", "--replay"].includes(action)),
  );
  const { outcome, screens } = expected();
  if (action === "--measure") {
    const { version, traces } = await replay();
    assert.deepEqual(traces, screens);
    const evidence = {
      sources: sources(),
      version,
      outcome,
      screens: digest(JSON.stringify(traces)),
    };
    // Only print the audited result. No evidence is overwritten by a run.
    console.log(JSON.stringify(evidence));
    return;
  }
  const bytes = fs.readFileSync(file);
  assert.equal(digest(bytes), pin);
  const doc = JSON.parse(bytes);
  assert.deepEqual(doc.sources, sources());
  assert.deepEqual(outcome, doc.outcome);
  assert.equal(digest(JSON.stringify(screens)), doc.screens);
  if (action === "--replay") assert.deepEqual((await replay()).traces, screens);
  console.log(
    "Delayed calendar screens verified",
    doc.outcome.panels,
    doc.outcome.visible,
  );
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
