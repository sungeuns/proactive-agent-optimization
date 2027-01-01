"use strict";

// Rebuild the page's data from the source log, without importing its generator.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-sentry.ko.html");
const raw = fs.readFileSync(
  path.join(root, "results/measured/catch-renew-sentry.json"),
);
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
assert.equal(
  sha(raw),
  "da0a834d929c70c956ae2ba14264c9f91669ebc3d4590d7e65961b45cc9b8975",
);
const scenes = [
  "steady",
  "fee",
  "edge",
  "unit",
  "lost",
  "silent",
  "held",
  "restored",
  "visible",
  "dropped",
  "slow",
  "final",
];
const modes = ["once", "cart", "site", "zone", "read", "mixed"];
const zones = ["63122", "04524"];
const fields = [
  "expected",
  "hit",
  "queued_bad",
  "blocked",
  "during",
  "pre_full",
  "wrong",
  "wrong_ack",
  "ack",
  "count",
];
const trials = JSON.parse(raw).main.flatMap((part) => part.cases);
assert.deepEqual(
  trials.map((c) => c.scene),
  scenes,
);

function fullRun(stamps) {
  return (
    stamps.length > 1 &&
    stamps.at(-1) - stamps[0] >= 1000 &&
    stamps.every(
      (t, i) => !i || (stamps[i - 1] < t && t - stamps[i - 1] <= 150),
    )
  );
}

function score(c, lane) {
  const { mode, zone, frames } = lane;
  const samples = frames.map(([label, stamps]) => [
    label,
    stamps.map((t) => t - c.open),
  ]);
  const shown = samples
    .filter(([name]) => name === "expected")
    .flatMap(([, xs]) => xs);
  const count = samples.reduce((n, [, xs]) => n + xs.length, 0);
  assert.equal(count, c.scans);
  const cart = c.truth[zone].cart;
  const ok = cart[0] === 201 && cart[1] + cart[2] === 100000;
  // References differ: samples are relative to opening the queue, residuals
  // to the seller edit, regardless of when a notification was delivered.
  const change = ok ? null : c.edits.at(-1)[1] - c.open;
  const during = !ok && change >= 0;
  const stale = shown.filter((t) => !ok && t >= change);
  const ack = lane.ack === "confirmed";
  if (ack) assert.ok(fullRun(shown));
  const blank = stale.length
    ? samples
        .flatMap(([name, xs]) => (name === "blank" ? xs : []))
        .find((t) => t > stale.at(-1))
    : null;
  assert.notEqual(blank, undefined);
  return {
    scene: c.scene,
    mode,
    zone,
    expected: +ok,
    hit: +(ok && ack && fullRun(shown)),
    count,
    ack: +ack,
    queued_bad: +(!ok && !during),
    blocked: +(!ok && !during && shown.length === 0),
    during: +during,
    pre_full: +(during && fullRun(shown.filter((t) => t < change))),
    wrong: +!!stale.length,
    wrong_ack: +(ack && !!stale.length),
    first: shown[0] ?? null,
    close: lane.close - c.open,
    last: stale.length ? stale.at(-1) - change : null,
    blank: blank === null ? null : blank - change,
    first_change: change,
    stop: lane.stopped ?? null,
    samples,
  };
}

const key = ({ scene, zone, mode }) => [scene, zone, mode].join("/");
const rows = trials.flatMap((c) => c.lanes.map((l) => score(c, l)));
const byKey = new Map(rows.map((r) => [key(r), r]));
assert.equal(byKey.size, 144);
const totals = Object.fromEntries(
  modes.map((mode) => {
    const group = rows.filter((r) => r.mode === mode);
    assert.equal(group.length, 24);
    return [
      mode,
      Object.fromEntries(
        fields.map((f) => [f, group.reduce((sum, r) => sum + r[f], 0)]),
      ),
    ];
  }),
);
const sum = (f) => rows.reduce((n, r) => n + r[f], 0);
assert.deepEqual(
  ["count", "hit", "blocked", "wrong", "wrong_ack"].map(sum),
  [14352, 64, 34, 38, 20],
);
assert.equal(totals.mixed.wrong, 4);
assert.equal(totals.mixed.wrong_ack, 0);

function verify(html) {
  assert.match(html, /Content-Security-Policy[^>]*default-src 'none'/i);
  assert.doesNotMatch(
    html,
    /<(?:script|link|iframe|img)\b[^>]*\b(?:src|href)\s*=/i,
  );
  function script(id) {
    const found = Array.from(
      html.matchAll(
        new RegExp(
          "<script\\b[^>]*\\bid=[\"']" +
            id +
            "[\"'][^>]*>([\\s\\S]*?)</script>",
          "gi",
        ),
      ),
    );
    assert.equal(found.length, 1, "script#" + id);
    return found[0][1].trim();
  }
  const data = JSON.parse(script("records"));
  assert.deepEqual(data.totals, totals);
  assert.equal(data.rows.length, 144);
  const pending = new Map(byKey);
  for (const row of data.rows) {
    const name = key(row);
    assert.ok(pending.has(name), "unexpected or duplicated " + name);
    assert.deepEqual(row, pending.get(name), name);
    pending.delete(name);
  }
  assert.equal(pending.size, 0);
  const encoded = script("binary").replace(/\s/g, "");
  const blob = Buffer.from(encoded, "base64");
  assert.equal(blob.toString("base64"), encoded);
  assert.equal(blob.readUInt32LE(), 0x04034b50);
  assert.equal(blob.readUInt32LE(blob.length - 22), 0x06054b50);
  assert.equal(sha(blob), data.sha);
  // Check the archive's own directory without depending on build artifacts.
  const count = blob.readUInt16LE(blob.length - 12);
  let cursor = blob.readUInt32LE(blob.length - 6);
  const names = new Set();
  for (let i = 0; i < count; i++) {
    assert.equal(blob.readUInt32LE(cursor), 0x02014b50);
    const length = blob.readUInt16LE(cursor + 28);
    const extra = blob.readUInt16LE(cursor + 30);
    const comment = blob.readUInt16LE(cursor + 32);
    names.add(blob.toString("utf8", cursor + 46, cursor + 46 + length));
    assert.ok(blob.readUInt32LE(cursor + 24) > 0);
    cursor += 46 + length + extra + comment;
  }
  assert.equal(cursor, blob.length - 22);
  assert.equal(names.size, count);
  for (const name of [
    "OfferWatch-Sentry.pyz",
    "host.py",
    "63122.csv",
    "04524.csv",
  ])
    assert.ok(names.has(name), "missing ZIP entry " + name);
  return blob;
}

const bundle = verify(fs.readFileSync(file, "utf8"));
if (process.argv.includes("--data-only")) {
  console.log(
    "Sentry · 144 decisions, 14,352 samples, six totals and embedded ZIP verified",
  );
  process.exit(0);
}

async function inspect(page, width) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("request", (r) => {
    if (!/^(file:|blob:|data:)/.test(r.url()))
      errors.push("network request " + r.url());
  });
  await page.goto(pathToFileURL(file).href);
  await page
    .locator("#lines button[data-mode]")
    .first()
    .waitFor({ state: "visible", timeout: 5000 });
  const current = () =>
    page.evaluate(() => {
      const $ = (id) => document.getElementById(id);
      const detail = $("detail").dataset;
      return [
        $("scene").value,
        $("zone").value,
        document.querySelector('#lines button[aria-pressed="true"]')?.dataset
          .mode,
        detail.scene,
        detail.zone,
        detail.mode,
        detail.wrong,
      ];
    });
  assert.deepEqual(await current(), [
    "edge",
    "04524",
    "mixed",
    "edge",
    "04524",
    "mixed",
    "0",
  ]);
  // Exercise real controls and hit targets before iterating all states.
  await page.selectOption("#scene", "visible");
  await page.selectOption("#zone", "63122");
  await page.locator('#lines button[data-mode="once"]').click();
  assert.deepEqual(await current(), [
    "visible",
    "63122",
    "once",
    "visible",
    "63122",
    "once",
    "1",
  ]);
  const answers = await page.evaluate(
    ({ scenes, zones, modes }) => {
      const $ = (id) => document.getElementById(id);
      function test(condition, message) {
        if (!condition) throw new Error(message);
      }
      function change(id, value) {
        $(id).value = value;
        $(id).dispatchEvent(new Event("change", { bubbles: true }));
        test($(id).value === value, id + " " + value);
        test(
          $("detail").dataset[id] === value,
          "selector did not update " + id,
        );
      }
      const answers = [];
      const labels = new Set();
      for (const section of document.querySelectorAll("details"))
        section.open = true;
      for (const scene of scenes) {
        change("scene", scene);
        for (const zone of zones) {
          change("zone", zone);
          for (const mode of modes) {
            const name = [scene, zone, mode].join("/");
            const choices = () => [
              ...$("lines").querySelectorAll("button[data-mode]"),
            ];
            const button = choices().find((b) => b.dataset.mode === mode);
            test(button && !button.disabled, "missing mode " + name);
            button.click();
            const buttons = choices();
            const active = buttons.filter(
              (b) => b.getAttribute("aria-pressed") === "true",
            );
            test(
              buttons.length === 6 &&
                active.length === 1 &&
                active[0].dataset.mode === mode,
              "selection " + name,
            );
            const detail = $("detail"),
              timeline = $("timeline");
            test(
              detail.textContent.trim() && timeline.innerHTML.trim(),
              "empty content " + name,
            );
            labels.add(detail.textContent.trim());
            test(
              detail.dataset.scene === scene &&
                detail.dataset.zone === zone &&
                detail.dataset.mode === mode,
              "stale detail " + name,
            );
            test(
              $("verdict").textContent ===
                active[0].querySelector("span").textContent &&
                timeline
                  .getAttribute("aria-label")
                  ?.includes($("verdict").textContent),
              "inconsistent verdict " + name,
            );
            test(
              document.documentElement.scrollWidth <= innerWidth &&
                document.body.scrollWidth <= innerWidth,
              "page overflow " + name,
            );
            for (const node of [
              $("scene"),
              $("zone"),
              ...buttons,
              detail,
              timeline,
              $("download"),
            ]) {
              const box = node.getBoundingClientRect();
              test(
                box.width > 0 &&
                  box.height > 0 &&
                  box.left >= -1 &&
                  box.right <= innerWidth + 1,
                "layout " + name + " " + (node.id || node.dataset.mode),
              );
            }
            answers.push([
              name,
              detail.dataset.wrong,
              timeline.querySelectorAll(".point").length,
              timeline.querySelectorAll(".point.bad").length,
              timeline.querySelectorAll(".line.bad").length,
              $("receipt").textContent,
              [...$("totals").querySelectorAll("tr.focus td")]
                .slice(1)
                .map((cell) => cell.textContent),
            ]);
          }
        }
      }
      test(labels.size > 1, "unchanging detail");
      return answers;
    },
    { scenes, zones, modes },
  );
  assert.equal(answers.length, 144);
  for (const [
    name,
    wrong,
    visible,
    stale,
    changes,
    receipt,
    summary,
  ] of answers) {
    const row = byKey.get(name);
    const stats = totals[row.mode];
    assert.deepEqual(
      summary,
      [stats.hit + "/12", stats.blocked + "/8", stats.wrong_ack + "건"],
      name + " totals",
    );
    assert.equal(receipt, row.ack ? "남음" : "없음", name + " receipt");
    assert.equal(
      changes,
      Number(row.first_change !== null),
      name + " price change",
    );
    const points = row.samples.flatMap(([kind, points]) =>
      kind === "expected" ? points : [],
    );
    const invalid =
      row.first_change === null
        ? []
        : points.filter((t) => t >= row.first_change);
    assert.deepEqual(
      [wrong, visible, stale],
      [String(row.wrong), points.length, invalid.length],
      name + " @" + width,
    );
  }
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.locator("#download").click(),
  ]);
  assert.equal(download.suggestedFilename(), "OfferWatch-Sentry.zip");
  assert.deepEqual(fs.readFileSync(await download.path()), bundle);
  await page.close();
  assert.deepEqual(errors, [], "browser errors at " + width);
}

async function run() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 375, 650, 768, 1100]) {
      const page = await browser.newPage({
        offline: true,
        viewport: { width, height: 900 },
        acceptDownloads: true,
      });
      page.setDefaultTimeout(6000);
      await inspect(page, width);
    }
  } finally {
    await browser.close();
  }
  console.log(
    "Sentry · 720 offline decisions at five widths and five ZIP downloads verified",
  );
}

run().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
