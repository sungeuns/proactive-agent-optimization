"use strict";

// Independently reduce the two source logs, without importing a Python generator.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { inflateRawSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-reopen.ko.html");
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
function load(suffix, pin) {
  const raw = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-reopen" + suffix + ".json"),
  );
  assert.equal(sha(raw), pin);
  const { main } = JSON.parse(raw);
  assert.deepEqual(
    main.map((d) => d.rep),
    [0, 1],
  );
  assert.equal(main[0].app, main[1].app);
  return main;
}
const clockLog = load(
  "-watch",
  "53269ae8bb2e71b9555f60d6ea320a20b2b54d7e9f9e33adf67decbae0c192e2",
);
const storeLog = load(
  "",
  "0702202f69bd8fb91041201985169d7f7a44b29d45d40e66b3baf53a9a6b647f",
);
const modes = ["front", "mid", "back", "two", "poll", "listen"];
const storeModes = [
  "stop",
  "html",
  "offers",
  "last",
  "text",
  "marked",
  "carry",
  "once",
  "wait",
  "scout",
];
const scenes = [
  "short",
  "middle",
  "tail",
  "long",
  "missing",
  "higher",
  "revoked",
];
const clock = new Map();
function readFrames(lane, until, earliest, expected, watch) {
  const labels = lane.frames.map(([label]) => label);
  const times = lane.frames.flatMap(([, samples]) => samples);
  assert.ok(
    times.every((t, i) => Number.isSafeInteger(t) && (!i || times[i - 1] < t)),
  );
  const shown = lane.frames.flatMap(([label, samples]) =>
    label === "expected" ? samples : [],
  );
  const ack = lane.ack === "confirmed";
  assert.deepEqual(
    labels,
    shown.length ? ["blank", "expected", "blank"] : ["blank"],
  );
  assert.equal(ack, shown.length > 0);
  let hit = false,
    wrong = false;
  if (shown.length) {
    const first = shown[0],
      last = shown.at(-1),
      gap = Math.max(...shown.slice(1).map((t, i) => t - shown[i]));
    const rev = lane.card.revision;
    assert.equal(lane.card.total, 100000);
    assert.equal(lane.card.sku, "CL-101");
    assert.deepEqual(
      watch ? lane.proof : lane.evidence,
      watch
        ? [4, first, last, shown.length, gap]
        : [first, last, shown.length, gap, rev],
    );
    assert.ok(
      lane.send <= first && last <= lane.close && lane.close <= lane.done,
    );
    wrong = !expected || first < earliest || last >= until;
    hit =
      ack && !wrong && last - first >= 1000 && gap <= 150 && lane.done < until;
  }
  return { shown, ack, hit, wrong, samples: times.length };
}
function add(totals, mode, fields) {
  const into = (totals[mode] ??= {});
  for (const [key, value] of Object.entries(fields))
    into[key] = (into[key] ?? 0) + Number(value);
}
const totals = {},
  store = {};
for (const { rep, cases } of clockLog) {
  assert.deepEqual(
    cases.map((c) => c.scene),
    rep ? [...scenes].reverse() : scenes,
  );
  for (const c of cases) {
    const since = Math.max(c.cut, c.at ?? c.cut),
      end = Math.min(c.cut + 5000, c.new?.[5] ?? c.cut);
    const expected = !!(
      c.new &&
      !c.revoked &&
      c.new[4] &&
      c.new[2] + c.new[3] <= 100000 &&
      since + 1000 < end
    );
    const rows = {};
    for (const x of c.lanes) {
      const { shown, hit, wrong, samples } = readFrames(
        x,
        end,
        since,
        expected,
        true,
      );
      const reads = x.reads.map(([start, revision, finish]) => {
        assert.ok(c.cut <= start && start <= finish && finish <= c.cut + 5000);
        assert.equal(revision, c.at && c.at <= start ? 4 : 3);
        return start - c.cut;
      });
      add(totals, x.mode, {
        expected,
        hit,
        wrong,
        reads: reads.length,
        samples,
      });
      rows[x.mode] = {
        mode: x.mode,
        reads,
        first: shown.length ? shown[0] - c.cut : null,
        last: shown.length ? shown.at(-1) - c.cut : null,
        hit,
        expected,
      };
    }
    assert.deepEqual(new Set(Object.keys(rows)), new Set(modes));
    clock.set(rep + "/" + c.scene, {
      rows,
      begin: expected ? since - c.cut : null,
      until: expected ? end - c.cut : null,
    });
  }
}
for (const { cases } of storeLog) {
  assert.equal(cases.length, 14);
  for (const c of cases) {
    const observed = c.steps.map(([, row]) => row);
    const earlierHigh = observed
      .slice(0, -1)
      .some((r) => r[4] && r[2] + r[3] > 100000);
    const expected =
      c.scene !== "revoked" &&
      observed.length === 4 &&
      earlierHigh &&
      c.truth.cart[0] === 201 &&
      c.truth.cart[3] === 100000;
    assert.deepEqual(new Set(c.lanes.map((l) => l.mode)), new Set(storeModes));
    for (const x of c.lanes) {
      const { ack, hit, wrong, samples } = readFrames(
        x,
        c.cut + 5000,
        c.cut,
        expected,
        false,
      );
      const bytes = x.calls.reduce(
        (total, [, , page]) => total + Buffer.byteLength(c.pages[page].body),
        0,
      );
      const cart = x.calls.some((call) => call[3] === "ask");
      assert.equal(cart, "cart" in x);
      add(store, x.mode, {
        expected,
        hit,
        wrong,
        reads: x.calls.length,
        bytes,
        cart,
        samples,
        ack,
        ms: ack ? x.done - c.cut : 0,
      });
    }
  }
}
assert.equal(clock.size, 14);
assert.deepEqual(
  modes.map((m) => [totals[m].hit, totals[m].reads]),
  [
    [4, 24],
    [6, 22],
    [6, 22],
    [6, 16],
    [8, 250],
    [8, 20],
  ],
);
assert.deepEqual(
  storeModes.map((m) => store[m].hit),
  [0, 2, 2, 2, 12, 12, 12, 10, 12, 12],
);

function verifyZip(blob) {
  assert.equal(blob.readUInt32LE(), 0x04034b50);
  assert.equal(blob.readUInt32LE(blob.length - 22), 0x06054b50);
  const names = new Map();
  const count = blob.readUInt16LE(blob.length - 12);
  let p = blob.readUInt32LE(blob.length - 6);
  for (let i = 0; i < count; i++) {
    assert.equal(blob.readUInt32LE(p), 0x02014b50);
    const n = blob.readUInt16LE(p + 28),
      name = blob.toString("utf8", p + 46, p + 46 + n);
    assert.ok(!names.has(name) && !/[\\/]/.test(name));
    const off = blob.readUInt32LE(p + 42);
    assert.equal(blob.readUInt32LE(off), 0x04034b50);
    assert.equal(blob.toString("utf8", off + 30, off + 30 + n), name);
    const start =
      off + 30 + blob.readUInt16LE(off + 26) + blob.readUInt16LE(off + 28);
    assert.equal(blob.readUInt16LE(p + 10), 8);
    const body = inflateRawSync(
      blob.subarray(start, start + blob.readUInt32LE(p + 20)),
    );
    assert.equal(body.length, blob.readUInt32LE(p + 24));
    names.set(name, body);
    p += 46 + n + blob.readUInt16LE(p + 30) + blob.readUInt16LE(p + 32);
  }
  assert.equal(p, blob.length - 22);
  const plus = fs.readFileSync(
    path.join(root, "results/measured/catch-renew-reopen-plus.json"),
  );
  assert.equal(
    sha(plus),
    "ad3445e4d82ab6d128f9a579aeb73147f90e59b078f512e64fe3c8a9e5ec333a",
  );
  assert.equal(
    sha(names.get("OfferWatch-ReopenPlus.pyz")),
    JSON.parse(plus).trial.app,
  );
  assert.equal(sha(names.get("OfferWatch-Sentry.pyz")), clockLog[0].app);
  assert.equal(names.get("63122.csv").toString("utf8"), data.csv);
  for (const source of [
    "examples/renew-reopen/try.py",
    "examples/renew-reopen/recheck.py",
    "tools/offerwatch_renew_reopen_watch.py",
  ]) {
    assert.deepEqual(
      names.get(path.basename(source)),
      fs.readFileSync(path.join(root, source)),
    );
  }
}

const html = fs.readFileSync(file, "utf8");
const csp = html.match(
  /<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"/i,
)?.[1];
assert.ok(csp);
for (const rule of [
  "default-src 'none'",
  "connect-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
])
  assert.ok(
    csp
      .split(";")
      .map((s) => s.trim())
      .includes(rule),
    rule,
  );
assert.doesNotMatch(
  html,
  /<(?:script|link|iframe|img)\b[^>]*\b(?:src|href)\s*=/i,
);
function content(id) {
  const matches = [
    ...html.matchAll(
      new RegExp(
        '<script\\b[^>]*\\bid="' + id + '"[^>]*>([\\s\\S]*?)</script>',
        "gi",
      ),
    ),
  ];
  assert.equal(matches.length, 1, id);
  return matches[0][1].trim();
}
const data = JSON.parse(content("payload"));
assert.deepEqual(data.totals, totals);
assert.deepEqual(data.store, store);
assert.equal(data.clock.length, 14);
const seen = new Set();
for (const c of data.clock) {
  const key = c.rep + "/" + c.scene;
  assert.ok(clock.has(key) && !seen.has(key), key);
  seen.add(key);
  const actual = clock.get(key);
  assert.equal(c.rows.length, 6);
  assert.deepEqual(
    Object.fromEntries(c.rows.map((r) => [r.mode, r])),
    actual.rows,
    key,
  );
  assert.deepEqual([c.begin, c.until], [actual.begin, actual.until], key);
}
const csv = data.csv.trim().split(/\r?\n/);
assert.equal(csv.length, 5);
const late = storeLog[0].cases.find((c) => c.scene === "late");
assert.equal(csv[0], late.final.split("\n")[0]);
assert.deepEqual(
  csv.slice(1),
  late.steps.map(([, [revision, at, unit, fee, available, until]], i) =>
    [
      "PocketLab",
      "CL-101",
      "63122",
      revision,
      at,
      unit,
      fee,
      +available,
      i < 2 ? until : late.cut + (i === 2 ? 0 : 5000),
    ].join(","),
  ),
);
assert.deepEqual(
  csv.slice(1).map((row) => {
    const cells = row.split(",");
    return +cells[5] + +cells[6];
  }),
  [99000, 104000, 100000, 100000],
);
const encoded = content("bundle").replace(/\s/g, "");
const blob = Buffer.from(encoded, "base64");
assert.equal(blob.toString("base64"), encoded);
assert.equal(sha(blob), data.sha);
verifyZip(blob);
if (process.argv.includes("--data-only")) {
  console.log("Reopen · 84 timed lanes, 280 store lanes, CSV and ZIP verified");
  process.exit(0);
}

const ratio = (x) => x.hit + "/" + x.expected;
function rewrite(index, field, change) {
  const lines = csv.slice();
  const cells = lines[index].split(",");
  cells[field] = String(change(cells[field]));
  lines[index] = cells.join(",");
  return lines.join("\n");
}

async function inspect(page, width) {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("request", (r) => {
    if (!/^(file:|blob:|data:)/.test(r.url())) errors.push(r.url());
  });
  await page.goto(pathToFileURL(file).href);
  await page
    .locator("#lanes [data-mode]")
    .first()
    .waitFor({ state: "visible" });
  const txt = (id) => page.locator("#" + id).textContent();
  async function layout(id) {
    const issues = await page.evaluate((id) => {
      const root = document.getElementById(id);
      const fail = [];
      if (
        document.documentElement.scrollWidth > innerWidth ||
        document.body.scrollWidth > innerWidth
      )
        fail.push("page overflow");
      if (root.hidden) fail.push("section hidden");
      for (const node of document.querySelectorAll(
        "header button,nav button,#" +
          id +
          " :is(.track,table,textarea,select,input,button)",
      )) {
        const r = node.getBoundingClientRect();
        if (
          r.width <= 0 ||
          r.height <= 0 ||
          r.left < -1 ||
          r.right > innerWidth + 1
        )
          fail.push(node.id || node.className || node.tagName);
      }
      return fail;
    }, id);
    assert.deepEqual(issues, [], id + " layout at " + width);
  }
  async function section(id) {
    const tab = page.locator('nav [data-section="' + id + '"]');
    await tab.click();
    assert.equal(await tab.getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator('nav [aria-pressed="true"]').count(), 1);
    assert.deepEqual(
      await page
        .locator("section:not([hidden])")
        .evaluateAll((nodes) => nodes.map((n) => n.id)),
      [id],
    );
    await layout(id);
  }
  const table = (id) =>
    page
      .locator("#" + id + " tr")
      .evaluateAll((rows) =>
        rows.map((r) => [...r.cells].slice(1).map((cell) => cell.textContent)),
      );
  assert.equal(await page.inputValue("#scene"), "tail");
  assert.equal(await page.inputValue("#rep"), "0");
  assert.equal(await txt("sha"), data.sha);
  assert.deepEqual(
    await table("summary"),
    modes.map((m) => [ratio(totals[m]), totals[m].reads + "회"]),
  );
  await page.selectOption("#scene", "short");
  await page.selectOption("#rep", "1");
  for (const [key, expected] of clock) {
    const [rep, scene] = key.split("/");
    const view = await page.evaluate(
      ({ rep, scene }) => {
        const $ = (id) => document.getElementById(id);
        for (const [id, val] of Object.entries({ rep, scene })) {
          $(id).value = val;
          $(id).dispatchEvent(new Event("change", { bubbles: true }));
          if ($(id).value !== val) throw new Error("Unavailable " + val);
        }
        const marks = (el, selector) =>
          [...el.querySelectorAll(selector)].map((mark) => [
            Math.round(50 * parseFloat(mark.style.left)),
            mark.style.width
              ? Math.round(50 * parseFloat(mark.style.width))
              : null,
          ]);
        const rows = [...$("lanes").children].map((row) => {
          const track = row.querySelector('.track[role="img"]');
          return {
            mode: row.dataset.mode,
            reads: marks(track, "b"),
            shown: marks(track, "em"),
            window: marks(track, "i"),
            description: track.getAttribute("aria-label"),
            count: row.children[2].textContent,
            result: row.children[3].textContent,
          };
        });
        return {
          rows,
          score: $("score").textContent,
          headline: $("headline").textContent,
          remark: $("remark").textContent,
        };
      },
      { rep, scene },
    );
    const wins = Object.values(expected.rows).filter((x) => x.hit).length;
    assert.equal(
      view.score,
      expected.until === null ? "6가지 모두 미표시" : wins + " / 6 성공",
    );
    assert.equal(
      view.headline,
      expected.until === null
        ? "표시하면 안 되는 경우"
        : "표시 기회 " +
            (expected.begin / 1000).toFixed(2) +
            "~" +
            (expected.until / 1000).toFixed(2) +
            "초",
    );
    assert.ok(view.remark.trim());
    assert.deepEqual(
      view.rows.map((x) => x.mode),
      modes,
    );
    for (const row of view.rows) {
      const v = expected.rows[row.mode];
      assert.deepEqual(
        row.reads,
        v.reads.map((t) => [t, null]),
        key + " " + row.mode,
      );
      assert.deepEqual(row.shown, v.hit ? [[v.first, v.last - v.first]] : []);
      assert.deepEqual(
        row.window,
        v.expected ? [[expected.begin, expected.until - expected.begin]] : [],
      );
      assert.equal(row.count, v.reads.length + "회");
      assert.equal(row.result, v.hit ? "성공" : v.expected ? "놓침" : "없음");
      assert.ok(
        row.description.includes(
          v.reads.length ? v.reads.join(", ") + "ms" : "없음",
        ),
      );
      assert.ok(
        row.description.includes(
          v.hit ? v.first + "~" + v.last + "ms" : "표시 없음",
        ),
      );
    }
    await layout("clock");
  }
  await section("price");
  assert.equal(await txt("plain"), ratio(store.html));
  assert.equal(await txt("history"), ratio(store.text));
  assert.deepEqual(
    await table("prices"),
    [...storeModes.slice(1), "stop"].map((m) => [
      ratio(store[m]),
      String(store[m].reads),
      String(store[m].cart),
    ]),
  );
  await section("test");
  assert.match(await txt("review"), /^카트 확인 후보 .*104,000원.*100,000원/);
  async function sample(text, expected) {
    await page.fill("#csv", text);
    assert.match(await txt("review"), /기록 확인을 누르면/);
    await page.click("#inspect");
    assert.match(await txt("review"), expected);
  }
  await sample(
    rewrite(4, 6, (v) => +v + 1),
    /^보류 .*100,001원.*1원 초과/,
  );
  await sample(
    rewrite(4, 2, (v) => (v === "04524" ? "63122" : "04524")),
    /^입력 오류 .*배송 구역/,
  );
  await sample(
    rewrite(4, 3, (v) => +v + 1),
    /^입력 오류 .*판 번호/,
  );
  await sample(
    rewrite(4, 7, () => 0),
    /^보류 .*구매할 수 없/,
  );
  await sample(
    rewrite(2, 7, () => 0),
    /^보류 .*기록이 없/,
  );
  await sample(
    rewrite(4, 8, () => +csv[4].split(",")[4] + 1000),
    /^보류 .*1초 이하/,
  );
  await sample(csv.join("\n"), /^카트 확인 후보 /);
  await page.fill("#budget", "99999");
  await page.click("#inspect");
  assert.match(await txt("review"), /이번 재확인 실습의 대상이 아닙니다/);
  await page.click("#reset");
  assert.equal(await page.inputValue("#budget"), "100000");
  assert.equal((await page.inputValue("#csv")).trim(), data.csv.trim());
  assert.match(await txt("review"), /^카트 확인 후보 /);
  await layout("test");
  await section("clock");
  await page.locator("footer summary").click();
  await layout("clock");
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.click("#download"),
  ]);
  assert.equal(download.suggestedFilename(), "OfferWatch-Reopen.zip");
  assert.deepEqual(fs.readFileSync(await download.path()), blob);
  await page.close();
  assert.deepEqual(errors, [], "browser errors at " + width);
}

async function main() {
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
    "Reopen · 420 chart rows, 5 widths, CSV checks and downloads verified",
  );
}
main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
