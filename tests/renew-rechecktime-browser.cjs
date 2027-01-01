"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-rechecktime.ko.html");
const copy = process.env.OW_RECHECKTIME_COPY || source;
const html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { parse, evaluate, example, csv, simulate } = runInNewContext(
  model + "\n;({parse, evaluate, example, csv, simulate})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));

const text = csv(example());
assert.equal(
  text,
  fs.readFileSync(
    path.resolve(__dirname, "../examples/renew-rechecktime/example.csv"),
    "utf8",
  ),
);
assert.equal(
  csv(parse("\ufeff" + text.trimEnd().replaceAll("\n", "\r\n"))),
  text,
);
assert.equal(csv(parse(text.replaceAll("\n", "\r"))), text);
const baseline = [8, 5, 1000, 5000, 600];
const normal = {
  first: 1200,
  ready: 2600,
  review: 3000,
  finish: 3600,
  timely: true,
};
assert.deepEqual(clean(evaluate(example(), ...baseline)), normal);
assert.deepEqual(clean(evaluate(example().reverse(), ...baseline)), normal);
assert.deepEqual(
  clean(
    evaluate(
      [
        [1200, 1],
        [2600, 3],
        [5200, 2],
        [7500, 1],
      ],
      ...baseline,
    ),
  ),
  normal,
);
assert.deepEqual(clean(evaluate(example(), 8, 5, 1000, 3600, 600)), {
  ...normal,
  timely: false,
});
assert.deepEqual(clean(evaluate(example(), 8, 9, 1000, 5000, 600)), {
  first: 1200,
  ready: null,
  review: null,
  finish: null,
  timely: false,
});
assert.deepEqual(clean(evaluate(example(), 12, 5, 1000, 5000, 0)), {
  first: 0,
  ready: 0,
  review: 0,
  finish: 0,
  timely: true,
});
assert.deepEqual(
  clean(evaluate([[86400000, 9999]], 9999, 9999, 60000, 86400000, 60000)),
  {
    first: 86400000,
    ready: 86400000,
    review: 86400000,
    finish: 86460000,
    timely: false,
  },
);
for (const [mode, free, enough] of [
  ["same", 5, true],
  ["extend", 2, false],
  ["again", 4, false],
]) {
  assert.deepEqual(clean(simulate(example(), ...baseline, mode)), {
    free,
    enough,
  });
}
assert.throws(() => simulate(example(), 8, 5, 1000, 3600, 600, "same"));
assert.throws(() => simulate(example(), ...baseline, "bad"));
const header = "expires_ms,quantity\n";
const full = Array.from({ length: 128 }, (_, i) => [86400000 - i, 1]);
assert.deepEqual(clean(parse(csv(full))), full);
const one = [[1, 1]];
assert.deepEqual(clean(parse(csv(one))), one);
for (const raw of [
  "",
  header,
  "\ufeff\ufeff" + text,
  header + "1,1\n\n",
  text.replace("expires_ms", "at"),
  header + "1,1\n".repeat(129),
  "X".repeat(65537),
  ...[
    "1",
    "1,",
    "1,1,",
    "1,1,1",
    "0,1",
    "1,0",
    "01,1",
    "1,01",
    "-1,1",
    "1,-1",
    "86400001,1",
    "1,10000",
    "+2,1",
    "1,1.2",
    "1e2,1",
    '"1",1',
    "=1,2",
    " 1,1",
    "1,1 ",
    "１,１",
    "1,\0",
    "1,\u2028",
  ].map((s) => header + s),
]) {
  assert.throws(() => parse(raw));
}
for (const rows of [
  [],
  [[]],
  [[1]],
  [[1, 1, 1]],
  [["1", 1]],
  [[1, 0]],
  [[1, false]],
  [[0, 1]],
  [[86400001, 1]],
  [[1, 10000]],
  [[1, 1.2]],
  [
    [1, 9999],
    [2, 1],
  ],
  full.concat(one),
]) {
  assert.throws(() => evaluate(rows, 9999, 1, 1, 1, 0));
}
for (const [i, invalid] of [
  [0, [0, 6, 10000]],
  [1, [0, 10000]],
  [2, [0, 60001]],
  [3, [0, 86400001]],
  [4, [-1, 60001]],
]) {
  for (const v of [...invalid, NaN, true, 1.5, "1", null]) {
    const args = baseline.slice();
    args[i] = v;
    assert.throws(() => evaluate(example(), ...args));
  }
}

// Simulate each millisecond from scratch instead of summing event batches.
let count = 0;
for (let n = 1; n <= 3; n++) {
  for (let code = 0; code < 6 ** n; code++) {
    const rows = Array.from({ length: n }, (_, i) => {
      const digit = Math.floor(code / 6 ** i) % 6;
      return [1 + (digit % 3), 1 + Math.floor(digit / 3)];
    });
    const before = JSON.stringify(rows);
    const sum = rows.reduce((a, r) => a + r[1], 0);
    for (const stock of [sum, sum + 1]) {
      const free = [0, 1, 2, 3].map(
        (t) => stock - rows.reduce((n, [end, q]) => n + (t < end ? q : 0), 0),
      );
      for (let want = 1; want <= sum + 2; want++) {
        const first = free[0] >= want ? 0 : free.findIndex((v) => v > free[0]);
        const at = free.findIndex((v) => v >= want);
        const ready = at < 0 ? null : at;
        for (const step of [1, 2, 3, 4]) {
          let review = ready;
          while (review !== null && review % step) review++;
          for (const close of [1, 2, 3, 4, 5, 6]) {
            for (const cost of [0, 1, 2]) {
              const finish = review === null ? null : review + cost;
              const timely = finish !== null && finish < close;
              const got = evaluate(rows, stock, want, step, close, cost);
              if (
                got.first !== first ||
                got.ready !== ready ||
                got.review !== review ||
                got.finish !== finish ||
                got.timely !== timely
              ) {
                assert.fail(
                  JSON.stringify({
                    rows,
                    stock,
                    want,
                    step,
                    close,
                    cost,
                    got,
                    first,
                    ready,
                    review,
                    finish,
                    timely,
                  }),
                );
              }
              count++;
            }
          }
        }
      }
    }
    assert.equal(JSON.stringify(rows), before);
  }
}
assert.equal(count, 231120);
console.log(count + " per-millisecond recheck comparisons passed");

async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 410, 411, 645, 646, 920, 921, 1024, 1280]) {
      const url = pathToFileURL(copy).href;
      const page = await browser.newPage({
        viewport: { width, height: 880 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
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
      const at = (id) => page.locator("#" + id),
        click = (id) => at(id).click(),
        content = (id) => at(id).textContent();
      const fit = async () => {
        const over = await page.evaluate(() =>
          Array.from(
            document.querySelectorAll(
              "html,body,header,main,section,p,button,label,ol,li,div,small,b,span,h1,h2,h3,strong,footer",
            ),
          )
            .filter(
              (x) =>
                x.scrollWidth > x.clientWidth + 1 &&
                getComputedStyle(x).display !== "inline",
            )
            .map((x) => [x.tagName, x.id, x.className]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const preview = async (type) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "rechecktime-" + type + "-" + width + ".png",
            ),
            fullPage: true,
          });
      };
      const save = async (id, filename) => {
        const [file] = await Promise.all([
          page.waitForEvent("download"),
          click(id),
        ]);
        assert.equal(file.suggestedFilename(), filename);
        return fs.readFileSync(await file.path());
      };
      const upload = async (blob) => {
        const [picker] = await Promise.all([
          page.waitForEvent("filechooser"),
          click("open"),
        ]);
        await picker.setFiles({
          name: "PRIVATE.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(blob),
        });
        await page.waitForFunction(
          () => !document.getElementById("open").disabled,
        );
      };

      const check = async (id, expected) =>
        assert.equal(await content(id), expected);
      await check("public", "3,000ms 뒤");
      await check("finishTime", "3,600ms");
      await check("margin", "1,400ms");
      assert.equal(await at("log").locator(".line").count(), 5);
      assert.match(await content("log"), /2,600ms처음 충족\+35개/);
      await preview("start");
      await at("simulate").press("Enter");
      assert.match(await content("outcome"), /5개.*수량 충족/);
      await click("extend");
      assert.match(await content("outcome"), /알림 보류/);
      await click("simulate");
      assert.match(await content("outcome"), /2개.*수량 부족/);
      await click("again");
      await click("simulate");
      assert.match(await content("outcome"), /4개.*수량 부족/);
      await check("public", "3,000ms 뒤");
      await preview("again");
      await click("late");
      await check("public", "공개 시각 없음");
      await check("margin", "0ms");
      assert.ok(await at("simulate").isDisabled());
      await at("step").fill("1");
      await check("public", "2,600ms 뒤");
      await at("cost").fill("0");
      await check("finishTime", "2,600ms");
      await click("now");
      await check("public", "지금 확인");
      await click("short");
      await check("finishTime", "예정 없음");
      assert.ok(await at("simulate").isDisabled());
      await click("normal");
      for (const [id, invalid, valid] of [
        ["stock", "6", "8"],
        ["want", "0", "5"],
        ["close", "86400001", "5000"],
        ["cost", "-1", "600"],
        ["step", "0600", "1000"],
        ["expires", "0", "1200"],
        ["quantity", "1.5", "1"],
      ]) {
        await at(id).fill(invalid);
        assert.equal(await at(id).getAttribute("aria-invalid"), "true");
        assert.ok(await at("save").isDisabled());
        assert.ok(await at("simulate").isDisabled());
        await fit();
        await at(id).fill(valid);
        await check("public", "3,000ms 뒤");
      }
      await at("row").selectOption("3");
      await at("expires").fill("3900");
      await check("public", "4,000ms 뒤");
      const changed = example();
      changed[2][0] = 3900;
      assert.equal(
        (await save("save", "offerwatch-rechecktime.csv")).toString(),
        csv(changed),
      );
      assert.equal((await save("sample", "example.csv")).toString(), text);
      await click("add");
      assert.equal(await at("row").inputValue(), "6");
      await click("remove");
      await click("reset");
      await check("public", "3,000ms 뒤");
      await upload(csv(full));
      assert.equal(await at("stock").inputValue(), "128");
      assert.ok(await at("add").isDisabled());
      await check("page", "1~6 / 128시점");
      await click("next");
      await check("page", "7~12 / 128시점");
      await click("prev");
      await at("want").fill("128");
      await check("page", "127~128 / 128시점");
      await at("row").selectOption("128");
      await fit();
      for (const bad of [
        header + "0,1",
        header + "120,9999\n130,1",
        Buffer.from([255]),
        " ".repeat(65537),
      ]) {
        await upload(bad);
        assert.match(await content("notice"), /이전 조건/);
        assert.equal(await at("row").inputValue(), "128");
      }
      assert.equal(
        (await save("save", "offerwatch-rechecktime.csv")).toString(),
        csv(full),
      );
      await upload(csv([[86400000, 9999]]));
      assert.ok(await at("remove").isDisabled());
      await at("want").fill("9999");
      await at("step").fill("60000");
      await at("cost").fill("60000");
      await at("close").fill("86400000");
      await check("finishTime", "86,460,000ms");
      await check("margin", "60,000ms 초과");
      await fit();
      await upload("\ufeff" + text.replaceAll("\n", "\r\n"));
      await check("public", "3,000ms 뒤");
      for (const s of await page.locator("summary").all()) await s.click();
      await fit();

      const kit = html.match(/const kit =\s*"([^"]+)"/)[1];
      if (kit !== "OW_KIT") {
        const bytes = await save("kit", "OfferWatch-RecheckTools.zip");
        assert.equal(bytes.readUInt32LE(0), 0x04034b50);
        assert.deepEqual(bytes, Buffer.from(kit, "base64"));
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width +
          "px rechecktime comparisons, CSV roundtrip and rejection checks passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((error) => {
    console.error(error);
    process.exitCode = 1;
  });
