"use strict";
// Fixed, local fixtures only. No external content, merchant credentials or network.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const base = "catch-renew-shelfstart-";
const file = (s) => path.join(root, "results/measured", base + s + ".json");
const hash = (buf) => createHash("sha256").update(buf).digest("hex");
const input = fs.readFileSync(file("woo"));
const meta = {
  source: hash(input),
  plan: hash(
    fs.readFileSync(path.join(root, "research", base + "paired-plan.ko.md")),
  ),
  code: hash(fs.readFileSync(__filename)),
};
const methods = ["current", "stock", "held", "cart"].flatMap((x) => [
  x + "-html",
  x + "-json",
]);
function* trials() {
  let n = 0;
  for (const [i, run] of JSON.parse(input).runs.entries()) {
    const ids = Object.keys(run.ids).sort();
    assert.deepEqual(
      ids,
      [..."ABCDEFGH"].map((c) => "OW-" + c),
    );
    for (const [condition, frames] of Object.entries(run.worlds)) {
      for (const zone of ["04524", "63122"]) {
        const bills = (p) =>
          Object.fromEntries(
            ids.map((k) => [k, frames[p].carts[zone][k].total ?? null]),
          );
        const start = bills("before"),
          prior = bills("inside"),
          now = bills("current");
        const quote = (p, k, useHold) => {
          const { items, held, rates } = frames[p].public;
          return items[k][2] && (!useHold || !held[k])
            ? items[k][1] + rates[zone]
            : null;
        };
        const rank = n++;
        for (let j = 0; j < methods.length; j++) {
          const method = methods[(j + rank) % methods.length];
          const [level, format] = method.split("-");
          const rows = ids.map((k) => {
            const middle =
              level === "cart"
                ? prior[k]
                : quote("inside", k, level === "held");
            // The present-day hint is identical across variants.
            const last = quote("current", k, false);
            return level === "current" ? [k, last] : [k, middle, last];
          });
          const data =
            format === "json"
              ? JSON.stringify(rows)
              : "<table>" +
                rows
                  .map(
                    (r) =>
                      "<tr>" +
                      r.map((x) => "<td>" + (x ?? "") + "</td>").join("") +
                      "</tr>",
                  )
                  .join("") +
                "</table>";
          yield {
            id: [i, condition, zone, method].join("/"),
            method,
            rows,
            prior,
            packet: { format, data, start, now },
            bytes: Buffer.byteLength(data),
          };
        }
      }
    }
  }
}
async function device({ format, data, start, now }) {
  const cap = 100000,
    begin = performance.now(),
    end = begin + 1000;
  const checked = [],
    sent = new Set();
  function ingest(payload, deadline) {
    if (performance.now() >= deadline) return;
    const rows =
      format === "json"
        ? JSON.parse(payload)
        : [
            ...new DOMParser()
              .parseFromString(payload, "text/html")
              .querySelectorAll("tr"),
          ].map((row) =>
            [...row.cells].map((cell, i) =>
              i
                ? cell.textContent === ""
                  ? null
                  : Number(cell.textContent)
                : cell.textContent,
            ),
          );
    for (const row of rows) {
      const k = row[0],
        last = row.at(-1);
      if (sent.has(k) || last === null || last > cap) continue;
      if (!(start[k] > cap || row.slice(1, -1).some((x) => x > cap))) continue;
      checked.push(k);
      const total = now[k];
      if (total === null || total > cap || performance.now() >= deadline)
        continue;
      const entry = document.createElement("p");
      entry.textContent = k + " " + total + "원";
      document.body.append(entry);
      sent.add(k);
    }
  }
  ingest(data, end);
  const tick = () => new Promise((resolve) => requestAnimationFrame(resolve));
  await tick();
  await tick();
  const entries = () =>
    [...document.querySelectorAll("p")].map((p) => {
      const r = p.getBoundingClientRect();
      const visible =
        document.visibilityState === "visible" &&
        p.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) &&
        r.width > 0 &&
        r.height > 0 &&
        r.top >= 0 &&
        r.left >= 0 &&
        r.bottom <= innerHeight &&
        r.right <= innerWidth &&
        document.elementFromPoint(r.left + 5, r.top + r.height / 2) === p;
      return [p.innerText, visible];
    });
  const first = entries(),
    ms = performance.now() - begin;
  ingest(data, end);
  const second = entries();
  document.body.replaceChildren();
  sent.clear();
  const calls = checked.length;
  ingest(data, begin);
  return {
    first,
    ms,
    checked,
    same: JSON.stringify(first) === JSON.stringify(second),
    expired: entries().length === 0 && checked.length === calls,
  };
}
function audit(record) {
  assert.deepEqual(record.meta, meta);
  const stats = Object.fromEntries(
    methods.map((m) => [
      m,
      { eligible: 0, correct: 0, wrong: 0, late: 0, reads: 0, bytes: 0 },
    ]),
  );
  let i = 0;
  for (const {
    id,
    method,
    rows,
    packet: { start, now },
    prior,
    bytes,
  } of trials()) {
    const r = record.frames[i++];
    assert.equal(r.id, id);
    assert.equal(r.bytes, bytes);
    assert(r.same && r.expired && Number.isFinite(r.ms) && r.ms > 0);
    const statsLine = stats[method];
    statsLine.bytes += bytes;
    statsLine.reads += r.checked.length;
    const expect = [],
      visible = [];
    for (const row of rows) {
      const k = row[0],
        present = row.at(-1);
      const trueCondition =
        (start[k] > 100000 || prior[k] > 100000) &&
        now[k] !== null &&
        now[k] <= 100000;
      statsLine.eligible += Number(trueCondition);
      if (
        (start[k] > 100000 || (row.length === 3 && row[1] > 100000)) &&
        present !== null &&
        present <= 100000
      ) {
        expect.push(k);
        if (now[k] !== null && now[k] <= 100000)
          visible.push(k + " " + now[k] + "원");
      }
      const shown = r.first.some(
        ([txt, v]) => txt === k + " " + now[k] + "원" && v,
      );
      statsLine.correct += Number(shown && trueCondition && r.ms < 1000);
      statsLine.late += Number(shown && r.ms >= 1000);
      statsLine.wrong += Number(shown && !trueCondition);
    }
    assert.deepEqual(
      r.first.map((x) => x[0]),
      visible,
    );
    assert(r.first.every((x) => typeof x[1] === "boolean"));
    assert(
      expect.every((x) => r.checked.includes(x)) &&
        r.checked.every((x) => expect.includes(x)),
    );
  }
  assert.equal(i, 96);
  assert.equal(record.frames.length, i);
  for (const m of methods) assert.equal(stats[m].eligible, 44);
  return stats;
}
async function run() {
  if (!process.argv.includes("--measure")) {
    const record = JSON.parse(fs.readFileSync(file("paired")));
    assert.deepEqual(record.summary, audit(record));
    console.log(record.browser, record.summary);
    return;
  }
  const browser = await require("playwright").chromium.launch();
  const frames = [];
  try {
    for (const { id, packet, bytes } of trials()) {
      const page = await browser.newPage({
        viewport: { width: 390, height: 844 },
        offline: true,
      });
      const requests = [];
      page.on("request", (r) => requests.push(r.url()));
      await page.setContent(
        '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'"><body></body>',
      );
      const measured = await page.evaluate(device, packet);
      assert.deepEqual(requests, []);
      frames.push({ id, bytes, ...measured });
      await page.close();
    }
    const record = { meta, browser: browser.version(), frames };
    record.summary = audit(record);
    console.log(record.summary);
    fs.writeFileSync(
      process.argv[process.argv.indexOf("--measure") + 1],
      JSON.stringify(record) + "\n",
      { flag: "wx" },
    );
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
