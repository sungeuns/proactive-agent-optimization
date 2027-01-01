"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { Script, runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const base = path.resolve(__dirname, "..");
const original = path.join(base, "docs/renew-handoff.ko.html");
const copy = process.env.OW_HANDOFF_COPY || original;
const html = fs.readFileSync(original, "utf8");
const marker =
  /(<script id="sample" type="text\/plain">)([\s\S]*?)(<\/script>)/;
const sample = html.match(marker)[2];
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
const { HEADER, LIMIT, evaluate, compareFormats, parseCSV } = runInNewContext(
  model + "\n;({ HEADER, LIMIT, evaluate, compareFormats,parseCSV })",
  { TextEncoder },
);
const plain = (object) => JSON.parse(JSON.stringify(object));
const check = (raw, keys = ["html", 3]) => plain(evaluate(raw, ...keys));
const dataFile =
  process.env.OW_HANDOFF_SAMPLE ||
  path.join(base, "examples/renew-handoff/observations.csv");
if (process.argv.includes("--embed")) {
  const data = fs.readFileSync(dataFile, "utf8");
  check(data);
  assert(
    !data.includes("\r") && !data.startsWith("\ufeff"),
    "Embed LF CSV without a BOM so HTML does not normalize the bytes",
  );
  process.stdout.write(
    html.replace(marker, (_, before, old, after) => before + data + after),
  );
  return;
}
assert(
  html === fs.readFileSync(copy, "utf8"),
  "Portable copy differs from source",
);
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
assert(
  sample === fs.readFileSync(dataFile, "utf8"),
  "Re-embed the measured CSV",
);

const summary = check(sample);
const asJSON = ["json", 3];
assert.equal(summary.expected, check(sample, asJSON).expected);
assert(summary.expected > 0 && summary.negative > 0);
if (!process.env.OW_HANDOFF_SAMPLE) {
  const result = JSON.parse(
    fs.readFileSync(
      path.join(base, "results/measured/catch-renew-handoff.json"),
      "utf8",
    ),
  );
  assert.deepEqual(result.evaluation, {
    html: summary,
    json: check(sample, asJSON),
  });
  assert.equal(summary.cases, result.cases.length);
  assert.equal(parseCSV(sample).length, summary.cases * 10);
  assert.equal(
    require("node:crypto").createHash("sha256").update(sample).digest("hex"),
    result.csvSha256,
  );
}

const [A, B, C, D, E] = [
  "a_primary",
  "b_always",
  "c_receipt",
  "d_reopen",
  "e_guard",
].map((n) => n + ".html");
assert.deepEqual(Object.keys(summary.routes), [A, B, C, D, E]);
const row = (key, name, state, expected = 1, posts = 1) => {
  const head = [key, name, expected, 1000, 5000, 1100, 1200, 204];
  const tail = ["unknown", "quiet"].includes(state)
    ? ["", "", "", "", state]
    : [
        state === "unverified" ? "" : 1250,
        1300,
        state === "short" ? 2299 : 2300,
        state === "late" ? 5000 : 4999,
        "shown",
      ];
  return [...head, ...tail, posts].join(",");
};
const csv = (lines) => [HEADER, ...lines, ""].join("\n");
const tests = [];
function compare(raw, keys = ["html", 3]) {
  tests.push([raw, keys]);
  return check(raw, keys);
}
for (const fmt of ["html", "json"]) {
  for (const budget of [0, 1, 2, 3, 5, 17, 999999])
    compare(sample, [fmt, budget]);
}
const owned = csv([
  row("buyer", A, "quiet"),
  row("buyer", B, "ok", 1, 2),
  row("buyer", C, "short"),
  row("second", A, "ok"),
  row("second", B, "ok"),
  row("second", C, "late"),
  row("control", A, "quiet", 0),
  row("control", B, "quiet", 0, 3),
  row("control", C, "ok", 0),
  row("missing", A, "unknown"),
  row("missing", B, "ok", 1, 40),
  row("cart", B, "unverified"),
  row("cart", C, "quiet"),
  row("unlabelled", B, "ok", "", 400),
]);
const target = compare(owned);
assert.deepEqual(target.routes[B], {
  posts: 447,
  correct: 3,
  missed: 0,
  unknown: 1,
  wrong: 0,
  negative_unknown: 0,
  common_posts: 6,
  common_correct: 2,
  gained: 1,
  lost: 0,
  net: 1,
  extra: 3,
  within: true,
});
assert.equal(target.common, 3);
assert.equal(target.common_negative, 1);
assert.equal(target.cases, 6);
assert.equal(target.routes[C].lost, 1);
assert.equal(target.routes[C].wrong, 1);
assert.equal(target.unlabelled, 1);
assert.equal(compare(owned, ["html", 2]).routes[B].within, false);
const bom = "\ufeff" + owned.replaceAll("\n", "\r\n");
assert.deepEqual(compare(bom), target);
assert.deepEqual(compare(owned.trim()), target);
const jsonOnly = owned.replaceAll(".html", ".json");
assert.deepEqual(
  compare(jsonOnly, asJSON).routes["b_always.json"],
  target.routes[B],
);
const mixed =
  owned +
  jsonOnly
    .slice(HEADER.length + 1)
    .replace("1250,1300,2300,4999", "1250,1300,2299,4999");
assert.deepEqual(plain(compareFormats(parseCSV(mixed))).b_always, {
  both: 2,
  html: 1,
  json: 0,
  missed: 0,
  unknown: 1,
});
assert.deepEqual(compare(mixed), target);
assert.equal(compare(mixed, asJSON).routes["b_always.json"].correct, 2);
const addition = (rows) => rows.map((r) => r + "\n").join("");
for (const [extra, expected] of [
  [[row("bad", A, "quiet", 0), row("bad", B, "late", 0)], false],
  [[row("bad", A, "quiet", 0), row("bad", B, "unknown", 0)], true],
  [[row("bad", A, "ok"), row("bad", B, "quiet"), row("bad", C, "ok")], false],
]) {
  assert.equal(compare(owned + addition(extra)).routes[B].within, expected);
}
const gain = [row("ok", A, "quiet"), row("ok", B, "ok", 1, 0)];
assert.equal(compare(csv(gain)).routes[B].within, false);
assert.equal(
  compare(
    csv([...gain, row("ctrl", A, "quiet", 0), row("ctrl", B, "quiet", 0)]),
    ["html", 0],
  ).routes[B].within,
  true,
);
const largest = owned
  .replaceAll("buyer", "x".repeat(48))
  .replace(/,([1-9][0-9]*)\n/g, ",999999\n");
compare(largest);
const boundary = csv(
  Array.from({ length: 10000 }, (_, i) =>
    row(i, i === 0 ? A : B, "unknown", 1, 999999),
  ),
);
assert.equal(compare(boundary).routes[B].posts, 9999 * 999999);
let index = 0;
const states = ["ok", "late", "short", "quiet", "unknown", "unverified", null];
for (const expected of [1, 0, ""]) {
  const all = [];
  for (const a of states)
    for (const b of states)
      for (const c of states) {
        const data = [];
        for (const [name, state] of [
          [A, a],
          [B, b],
          [E, c],
        ]) {
          if (state)
            data.push(row(index, name, state, expected, name === B ? 2 : 1));
        }
        tests.push([csv(data), ["html", index % 6]]);
        all.push(...data);
        index++;
      }
  const s = compare(csv(all));
  assert.deepEqual(compare(csv(all.reverse())), s);
  assert.equal(s.cases, 342);
  assert.equal(s.common, expected === 1 ? 64 : expected === 0 ? 125 : 0);
}
for (const bad of [
  "",
  HEADER + "\n",
  owned + "\n",
  owned.replace("\n", "\r\n"),
  "\ufeff" + bom,
  owned.replace("buyer", "한글"),
  owned.replace("buyer", "x".repeat(49)),
  owned.replace("buyer", "<svg>"),
  owned.replace("buyer", "=SUM()"),
  owned.replace("buyer", '"buyer"'),
  owned.replace("buyer", "buyer\r"),
  owned.replace("posts", "post"),
  owned.replace("a_primary", "other"),
  owned.replace(A, B),
  owned.replace("quiet", "shown"),
  owned.replace("1100", "999"),
  owned.replace("204", "999"),
  owned.replace("1000", "1001"),
  owned.replace("5000", "5100"),
  owned.replace(",1,1000", ",0,1000"),
  mixed.replace("buyer,b_always.json,1", "buyer,b_always.json,0"),
  mixed.replace("b_always.json", "bad.json"),
  csv([row(1, B, "ok"), row(1, C, "quiet")]),
  csv([row(1, A, "ok")]),
  boundary + row("x", A, "quiet") + "\n",
  "a".repeat(LIMIT + 1),
  jsonOnly,
  ...["", -1, "00", "01", 1000000, " 2", "0.0", "1e2", "+1", "2,2"].map(
    (posts) => owned.replace("quiet,1\n", "quiet," + posts + "\n"),
  ),
])
  assert.throws(() => compare(bad));
for (const args of [
  ["html", -1],
  ["html", 1000000],
  ["html", "2"],
  ["html", true],
  ["html", 1.5],
  ["html", null],
  ["HTML", 3],
  ["json", 3],
])
  assert.throws(() => compare(owned, args));
console.log(
  tests.length +
    " handoff evaluator cases, CSV boundaries and format pairs passed",
);

async function python() {
  const input = tests
    .map(([csv, keys]) => {
      let report = null;
      try {
        report = check(csv, keys);
      } catch {}
      return JSON.stringify([csv, keys, report]);
    })
    .join("\n");
  const src = [
    "import json,sys",
    "from tools.offerwatch_renew_handoff import evaluate",
    "for i,line in enumerate(sys.stdin,1):",
    "    text,keys,want=json.loads(line)",
    "    try: got=evaluate(text.encode(),*keys)",
    "    except ValueError: got=None",
    "    assert want==got,(i,want,got)",
    "print(i)",
  ].join("\n");
  const run = require("node:child_process").spawn(
    "python3",
    ["-E", "-B", "-S", "-c", src],
    { cwd: base, timeout: 60000, stdio: ["pipe", "pipe", "inherit"] },
  );
  const done = require("node:events").once(run, "close");
  let output = "";
  run.stdout.setEncoding("utf8");
  run.stdout.on("data", (s) => (output += s));
  run.stdin.end(input);
  const [exit] = await done;
  assert.equal(exit, 0);
  assert.equal(+output, tests.length);
  console.log(tests.length + " comparisons matched Python");
}
async function browserCheck() {
  const chromium = require("playwright").chromium;
  const browser = await chromium.launch();
  try {
    for (const width of [320, 390, 510, 511, 760, 761, 930, 931, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 820 },
        offline: true,
        acceptDownloads: true,
        locale: "ko-KR",
        serviceWorkers: "block",
      });
      const url = pathToFileURL(copy).href,
        errors = [];
      page.on("request", (req) => {
        if (req.url() !== url) errors.push(req.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.setDefaultTimeout(5000);
      await page.goto(url);
      const at = (id) => page.locator("#" + id);
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "handoff-" + name + "-" + width + ".png",
            ),
          });
      };
      const fit = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body, header, main, section, footer, p, h1, h2, h3, label, button, div, td, th, code, b, span",
            ),
          ]
            .filter(
              (x) =>
                !x.classList.contains("sr") &&
                x.clientWidth > 0 &&
                x.scrollWidth > x.clientWidth + 2,
            )
            .map((x) => [
              x.className,
              x.id,
              x.textContent.slice(0, 40),
              x.clientWidth,
              x.scrollWidth,
            ]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const save = async (id) => {
        const [download] = await Promise.all([
          page.waitForEvent("download"),
          at(id).press("Enter"),
        ]);
        return fs.readFileSync(await download.path(), "utf8");
      };
      const open = async (input) => {
        await at("file").setInputFiles({
          name: "orders.csv",
          mimeType: "text/csv",
          buffer: Buffer.from(input),
        });

        await page.waitForFunction(
          () =>
            !document.getElementById("workspace").hidden ||
            !document.getElementById("problem").hidden,
        );
      };
      const report = async () => JSON.parse(await save("summary"));
      assert.equal(await at("format").inputValue(), "html");
      assert.equal(await at("route").inputValue(), E);
      assert.equal(await at("budget").inputValue(), "3");
      assert.equal(await save("save"), sample);
      assert.deepEqual(await report(), summary);
      const item = await at("event").inputValue();
      assert.equal(item, "first.after_commit");
      assert.match(
        await at("caseNote").innerText(),
        /전달하기 전에 멈췄습니다/,
      );
      assert.equal(await at("chart").locator(".strategy").count(), 5);
      if (!process.env.OW_HANDOFF_SAMPLE) {
        const overlap = await at("decision").locator(".overlap").innerText();
        assert.match(overlap, /20건/);
        assert.match(overlap, /all_commit/);
        assert.match(overlap, /false_ack/);
        assert.match(overlap, /-22회/);
      }
      await fit();
      await snap("sample");
      await at("format").selectOption("json");
      assert.equal(await at("event").inputValue(), item);
      assert.equal(await at("route").inputValue(), "e_guard.json");
      assert.deepEqual(await report(), check(sample, asJSON));
      await at("chart").locator(".route").nth(2).press("Enter");
      assert.equal(await at("route").inputValue(), "d_reopen.json");
      await at("ab").locator("summary").press("Enter");
      await at("full").locator("summary").press("Enter");
      assert.equal(await at("paired").locator(".listitem").count(), 5);
      await fit();
      await snap("paired");
      await open(sample);
      assert.doesNotMatch(
        await at("caseNote").innerText(),
        /전달하기 전에 멈췄습니다/,
      );
      assert.equal(await at("format").inputValue(), "html");
      await open(owned);
      assert(await at("ab").isHidden());
      assert.equal(await save("save"), owned);
      assert.deepEqual(await report(), target);
      assert.equal(await at("route").inputValue(), B);
      assert.equal(await at("event").inputValue(), "buyer");
      assert.match(await at("headline").innerText(), /1개/);
      assert.match(await at("decision").innerText(), /최소 3회/);
      await snap("own");
      await at("slider").press("ArrowLeft");
      assert.equal(await at("budget").inputValue(), "2");
      assert.match(await at("decision").innerText(), /한도 초과/);
      assert.deepEqual(await report(), check(owned, ["html", 2]));
      for (const value of ["", "-1", "1000000", "003"]) {
        await at("budget").fill(value);
        assert(await at("problem").isVisible());
        assert(await at("dashboard").isHidden());
        assert(await at("summary").isDisabled());
      }
      await at("budget").fill("999999");
      assert.deepEqual(await report(), check(owned, ["html", 999999]));
      await fit();
      await at("filter").selectOption("unknown");
      assert.equal(await at("event").inputValue(), "missing");
      await at("next").press("Enter");
      assert.equal(await at("event").inputValue(), "cart");
      assert.match(await at("caseCards").innerText(), /장바구니 미확인/);
      await at("prev").press("Space");
      await at("filter").selectOption("negative");
      await at("route").selectOption(C);
      assert.match(await at("decision").innerText(), /오표시/);
      assert.match(await at("caseCards").innerText(), /비대상 오표시/);
      await at("guide").locator("summary").press("Enter");
      await open(largest);
      await fit();
      await open(bom);
      assert.equal(await save("save"), bom);
      await open(jsonOnly);
      assert.equal(await at("format").inputValue(), "json");
      assert.deepEqual(await report(), check(jsonOnly, asJSON));
      for (const raw of [
        owned + "\n",
        Buffer.from([255]),
        "a".repeat(LIMIT + 1),
        csv([row("n", B, "ok")]),
        owned.replace("quiet,1", "quiet,-1"),
      ]) {
        await open(raw);
        assert(await at("problem").isVisible());
        assert(await at("dashboard").isHidden());
        assert(await at("save").isDisabled());
        assert(await at("summary").isDisabled());
      }
      if (width === 1280) {
        await open(boundary);
        await at("event").press("End");
        assert.equal(await at("event").inputValue(), "9999");
        await fit();
      }
      await at("reset").press("Enter");
      assert.equal(await at("route").inputValue(), E);
      assert.equal(await at("budget").inputValue(), "3");
      assert(await at("summary").isEnabled());

      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width + "px offline selection, comparison, upload and export passed",
      );
    }
  } finally {
    await browser.close();
  }
}
if (process.argv.includes("--python"))
  python().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
else if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
