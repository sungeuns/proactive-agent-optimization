"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-lotsync.ko.html"),
  copy = process.env.OW_LOTSYNC_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const {
  UNIT,
  SHIP,
  CAP,
  PAIRS,
  TIMES,
  BOARDS,
  CASES,
  price,
  opportunity,
  replay,
} = runInNewContext(
  model +
    ";({UNIT,SHIP,CAP,PAIRS,TIMES,BOARDS,CASES,price,opportunity,replay})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
assert.deepEqual([UNIT, SHIP, CAP], [96000, 4000, 292000]);
assert.deepEqual(clean(PAIRS), ["11", "12", "21", "22"]);
assert.deepEqual(clean(PAIRS.map(price)), [196000, 292000, 292000, 388000]);
assert.deepEqual(clean(PAIRS.map(opportunity)), [3, 2, 2, 0]);
assert.deepEqual(clean(TIMES), [0, 2, 3, 5, 6]);
assert.deepEqual(clean(CASES.map((item) => item.delivery)), [
  [1, 2, 2, 3, 3],
  [1, null, 2, 3, 3],
  [1, null, null, 3, 3],
  [1, null, null, 3, 2],
]);
assert.throws(() => replay("00", 1));
const sku = ["OW-Q", "OW-S"];
let validations = 0;
function compare(rows, c) {
  const input =
    rows
      .map(({ t, revision }) => {
        const board = BOARDS[revision - 1];
        const frame = !board
          ? null
          : {
              format: "OfferWatch-LotSync-1",
              shop: "TEST",
              seq: revision,
              observed: board.at * 1000,
              menu: {
                format: "OfferWatch-Lot-1",
                skus: sku,
                units: [96000, 96000],
                allowed: board.allowed,
              },
            };
        return JSON.stringify({ now: t * 1000, frame, cancel: false });
      })
      .join("\n") + "\n";
  const result = require("node:child_process").spawnSync(
    "python3",
    [
      "-I",
      "-B",
      "-S",
      "tools/offerwatch_renew_lotsync.py",
      "follow",
      "TEST",
      ...sku,
      c[0],
      c[1],
      "4000",
      "292000",
    ],
    { input, encoding: "utf8", timeout: 5000 },
  );
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr);
  const output = result.stdout
    .trim()
    .split("\n")
    .map((line) => JSON.parse(line));
  assert.equal(output.length, rows.length);
  for (const [i, r] of rows.entries()) {
    const source =
      { absent: "tick", duplicate: "duplicate", old: "older" }[r.kind] || "new";
    const action =
      r.kind === "enter"
        ? "display"
        : r.kind === "withdraw"
          ? "withdraw"
          : "hold";
    assert.deepEqual(output[i], {
      seq: r.head,
      gap: r.gaps - (rows[i - 1]?.gaps || 0),
      source,
      action,
      verdict: r.verdict,
      visible: r.live,
      total: r.verdict === "possible" ? price(c) : null,
    });
    validations++;
  }
}
for (const c of PAIRS) {
  for (const [i] of CASES.entries()) {
    const rows = clean(replay(c, i)),
      last = rows.at(-1);
    const shouldEnter = c !== "22" && i < 2;
    const first = c === "11" ? 5 : i === 0 ? 2 : 3;
    assert.deepEqual(
      rows.filter((r) => r.kind === "enter").map((r) => r.t),
      shouldEnter ? [first] : [],
    );
    assert.deepEqual(
      rows.filter((r) => r.kind === "withdraw").map((r) => r.t),
      shouldEnter && c !== "11" ? [5] : [],
    );
    assert.equal(last.count, Number(shouldEnter));
    assert.equal(last.gaps, Number(i > 1));
    assert.equal(last.head, 3);
    assert.equal(last.kind, i === 3 ? "old" : "duplicate");
    assert.equal(last.live, c === "11" && shouldEnter);
    assert.equal(last.lost, ["12", "21"].includes(c) && !shouldEnter);
    assert.equal(rows[2].verdict === "review", i >= 2);
    for (const r of rows) {
      assert.equal(r.legacyCount, 0);
      assert.ok(r.count <= 1);
      if (r.live) assert.ok(r.truth);
      if (r.kind === "enter") assert.equal(r.actual, r.head);
    }
    if (process.argv.includes("--parity")) compare(rows, c);
  }
}
console.log(
  "LotSync 16 scenarios at 5 moments verified, " +
    validations +
    " Python comparisons",
);
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 370, 371, 390, 420, 510, 599, 600, 601, 720, 760, 761, 850, 980,
      1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();

      const fit = async () => {
        const issues = await page.evaluate(() => {
          const over = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,a,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
            ),
          ]
            .filter(
              (x) =>
                getComputedStyle(x).display !== "inline" &&
                x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => [
              x.tagName,
              x.id,
              x.className,
              x.scrollWidth,
              x.clientWidth,
            ]);
          return over;
        });
        assert.deepEqual(
          issues,
          [],
          width + "px overflow " + JSON.stringify(issues),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "lotsync-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const pick = async (id, i) => at(id).locator("button").nth(i).click();
      const state = () => at("player").getAttribute("data-state");
      assert.equal(await state(), "enter");
      assert.equal(await content("cost"), "292,000원");
      assert.match(await content("verdict"), /한 번/);
      assert.equal(await at("rows").locator(".score").count(), 4);
      await preview("start");
      await click("next");
      assert.equal(await state(), "duplicate");
      assert.match(await content("outcome"), /누적 1회/);
      await click("next");
      assert.equal(await state(), "withdraw");
      await pick("conditions", 1);
      assert.equal(await state(), "enter");
      assert.equal(await content("time"), "3초");
      await pick("ticks", 1);
      assert.equal(await state(), "absent");
      assert.match(await content("head"), /1판/);
      await pick("conditions", 2);
      assert.match(await content("outcome"), /2판 공백/);
      assert.match(await content("verdict"), /누락 가능성/);
      assert.match(await content("rows"), /놓침/);
      await pick("ticks", 2);
      assert.match(await content("device"), /보류/);
      await pick("conditions", 3);
      assert.equal(await state(), "old");
      assert.match(await content("head"), /3판/);
      await preview("late");
      await at("quantities").locator("button").first().press("Enter");
      assert.equal(await content("cost"), "196,000원");
      assert.match(await content("verdict"), /미확인/);
      await at("rows").locator("button").first().press("Enter");
      await pick("ticks", 3);
      assert.equal(await state(), "enter");
      await pick("quantities", 3);
      assert.match(await content("verdict"), /예산/);
      assert.match(await content("room"), /96,000원 초과/);
      for (const d of ["how", "usage"])
        await at(d).locator("summary").press("Enter");
      await fit();
      if (width === 390 || width === 1280) {
        const results = await page.evaluate(() => {
          const el = (id) => document.getElementById(id),
            choose = (id, i) => el(id).children[i].click();
          const result = [];
          for (let q = 0; q < 4; q++) {
            choose("quantities", q);
            for (let scenario = 0; scenario < 4; scenario++) {
              choose("conditions", scenario);
              for (let i = 0; i < 5; i++) {
                choose("ticks", i);
                result.push([
                  el("player").dataset.state,
                  el("time").textContent,
                  el("outcome").textContent,
                  el("head").textContent,
                ]);
              }
            }
          }
          return result;
        });
        let n = 0;
        for (const c of PAIRS)
          for (const [i] of CASES.entries())
            for (const r of replay(c, i)) {
              const [kind, t, outcome, head] = results[n++];
              assert.equal(kind, r.kind);
              assert.equal(t, r.t + "초");
              assert.ok(outcome.includes("누적 " + r.count + "회"));
              assert.ok(head.startsWith(r.head + "판"));
            }
      }
      await pick("quantities", 2);
      await pick("conditions", 0);
      await click("run");
      assert.equal(await state(), "first");
      await click("run");
      assert.match(await content("run"), /이어서/);
      await click("run");
      await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
      assert.ok(await at("paused").isVisible());
      assert.match(await content("run"), /이어서/);
      await click("end");
      assert.equal(await content("time"), "6초");
      if (width === 390) {
        await click("run");
        await page.waitForFunction(
          () => document.getElementById("time").textContent === "6초",
          null,
          { timeout: 9500 },
        );
        assert.match(await content("run"), /처음부터/);
        assert.match(await content("outcome"), /누적 1회/);
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px LotSync checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
