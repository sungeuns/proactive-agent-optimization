"use strict";

const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");
const { pathToFileURL } = require("node:url");

const root = path.resolve(__dirname, "..");
const stem = "lantern-latch-pulse-gap-window-recheck";
const file = path.join(root, "docs", stem + ".ko.html");
const kit = "OfferWatch-Resume";

function pageData() {
  const html = fs.readFileSync(file, "utf8");
  const record = JSON.parse(html.match(/const record = ([^\n]+);/)[1]);
  const assets = [...html.matchAll(/bytes\("([A-Za-z0-9+/=]+)"\)/g)].map((m) =>
    Buffer.from(m[1], "base64"),
  );
  const zip = assets.find((b) => b.subarray(0, 2).toString() === "PK");
  const guide = fs.readFileSync(
    path.join(root, "pilot", "lantern-latch-pulse-gap-window-resume.ko.md"),
  );
  assert.ok(zip && zip.length > 10000);
  assert.ok(assets.some((b) => b.equals(guide)));
  return { html, record, zip, guide };
}

function python(cwd, ...args) {
  return execFileSync("python3", ["-I", "-B", "-S", ...args], {
    cwd,
    stdio: ["ignore", "pipe", "pipe"],
    timeout: 20000,
  });
}

test("sealed page carries verified observations and the current local pilot", () => {
  const { html, record, zip } = pageData();
  for (const tag of ["script", "style"]) {
    const body = html.split("<" + tag + ">")[1].split("</" + tag + ">")[0];
    const digest = crypto.createHash("sha256").update(body).digest("base64");
    assert.ok(html.includes(tag + "-src 'sha256-" + digest + "'"));
  }
  assert.match(html, /default-src 'none'/);
  assert.match(html, /connect-src 'none'/);
  assert.doesNotMatch(
    html,
    /\b(?:eval|fetch|XMLHttpRequest|localStorage|sessionStorage|innerHTML)\b/,
  );
  for (const dir of ["", "artifacts"]) {
    const candidate = path.join(root, dir, kit + ".zip");
    if (fs.existsSync(candidate))
      assert.deepEqual(zip, fs.readFileSync(candidate));
  }
  const reference = [
    "import json, sys",
    "sys.path.insert(0, sys.argv[1])",
    "from optional import lantern_latch_pulse_gap_window_recheck_retail as retail",
    "from optional import lantern_latch_pulse_gap_window_recheck_shop as shop",
    "from optional import lantern_latch_pulse_gap_window_recheck_trace as trace",
    'print(json.dumps({"retail": retail.read()["panels"], "trace": trace.totals(trace.read()), "lab": shop.grade(shop.read())}))',
  ].join("\n");
  const expected = JSON.parse(python(root, "-c", reference, root));
  for (const [key, value] of Object.entries(expected))
    assert.deepEqual(record[key], value, key);
  const { lab, retail, trace } = record;
  assert.equal(Object.keys(lab.cases).length, 11);
  for (const format of ["html", "json"]) {
    const current = lab.methods["current_" + format];
    const history = lab.methods["pulse_" + format];
    assert.deepEqual(
      [current.timely, current.eligible, history.timely, history.eligible],
      [2, 8, 6, 8],
    );
    assert.equal(current.unwanted + history.unwanted, 0);
  }
  const repeat = retail["2014"].arms.hour_either.repeat;
  assert.deepEqual(
    [repeat.current, repeat.history, repeat.denominator],
    [6802, 10318, 16547],
  );
  const { all, group, item, none } = trace.policies;
  assert.deepEqual(
    [all.reads, group.reads, item.reads, none.reads],
    [7752, 216, 15, 0],
  );
  assert.deepEqual(
    [all.strict, group.strict, item.strict, none.strict],
    [194, 194, 194, 181],
  );
});

function runDownload(tmp, raw, guide) {
  fs.writeFileSync(path.join(tmp, "recheck.zip"), raw, { flag: "wx" });
  python(tmp, "-m", "zipfile", "-e", "recheck.zip", ".");
  const cwd = path.join(tmp, kit);
  assert.deepEqual(fs.readFileSync(path.join(cwd, "START.ko.md")), guide);
  const demo = JSON.parse(python(cwd, kit + ".pyz", "recheck-demo"));
  assert.equal(demo.sent, false);
  assert.equal(demo.local_records, 1);
  assert.equal(demo.route, "backup");
  assert.deepEqual(demo.requests, ["refresh", "consumed"]);
  assert.deepEqual(demo.statuses, ["accepted", "empty"]);
  assert.equal(demo.end, "withdrawn");
}

test(
  "offline keyboard controls, every comparison, responsive layouts and downloaded demo",
  { skip: process.env.LANTERN_FEED_BROWSER !== "1", timeout: 90000 },
  async () => {
    const { record, guide, zip } = pageData();
    const browser = await require("playwright").chromium.launch();
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ow-recheck-"));
    try {
      const page = await browser.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(6000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      page.on("request", (r) => {
        if (!r.url().startsWith("file:")) errors.push(r.url());
      });
      const $ = (id) => page.locator("#" + id);
      const set = (id, value) => $(id).selectOption(value);
      const shown = (...ids) =>
        page.evaluate(
          (keys) =>
            keys.map((id) => document.getElementById(id).textContent.trim()),
          ids,
        );
      const fmt = (n) => n.toLocaleString("ko-KR");
      const fits = async (width) => {
        await page.setViewportSize({ width, height: 810 });
        const { actual, clipped } = await page.evaluate(() => {
          // Native selects can clip text without changing the document width.
          const context = document.createElement("canvas").getContext("2d");
          const clipped = [];
          for (const field of document.querySelectorAll("select")) {
            const css = getComputedStyle(field);
            context.font = [css.fontWeight, css.fontSize, css.fontFamily].join(
              " ",
            );
            const arrow = 18;
            const space =
              field.clientWidth -
              parseFloat(css.paddingLeft) -
              parseFloat(css.paddingRight) -
              arrow;
            for (const opt of field.options)
              if (context.measureText(opt.label).width > space)
                clipped.push([field.id, opt.label]);
          }
          return { actual: document.documentElement.scrollWidth, clipped };
        });
        assert.ok(actual <= width, width + "px overflows to " + actual + "px");
        assert.deepEqual(clipped, [], "select labels at " + width + "px");
      };
      const download = async (id) => {
        const pending = page.waitForEvent("download");
        await $(id).press("Enter");
        return fs.readFileSync(await (await pending).path());
      };
      await page.goto(pathToFileURL(file).href);
      await page.evaluate(() => {
        for (const details of document.querySelectorAll("details"))
          details.open = true;
      });
      for (const width of [
        320, 340, 360, 390, 420, 520, 611, 675, 820, 1120, 1440,
      ])
        await fits(width);
      await $("year").press("Home");
      const first = await $("year").inputValue();
      await $("year").press("End");
      assert.notEqual(await $("year").inputValue(), first);
      let comparisons = 0;
      for (const year of ["2014", "2015"]) {
        await set("year", year);
        for (const cadence of ["hour", "all"]) {
          await set("cadence", cadence);
          for (const display of ["either", "primary", "online"]) {
            await set("display", display);
            const arm = record.retail[year].arms[cadence + "_" + display];
            for (const subset of ["repeat", "all"]) {
              await set("subset", subset);
              for (const guard of ["normal", "guarded"]) {
                await set("guard", guard);
                const prefix = guard === "guarded" ? "guarded_" : "";
                const before = arm[subset][prefix + "current"];
                const after = arm[subset][prefix + "history"];
                assert.deepEqual(
                  await shown("current", "history", "added"),
                  [before, after, after - before].map(fmt),
                  [year, cadence, display, subset, guard].join("/"),
                );
                comparisons++;
              }
            }
          }
        }
      }
      assert.equal(comparisons, 48);
      for (const [key, c] of Object.entries(record.lab.cases)) {
        await set("sample", key);
        for (const format of ["html", "json"]) {
          await set("format", format);
          assert.deepEqual(
            await shown("beforeMs", "afterMs"),
            ["current_", "pulse_"].map((p) => fmt(c.screens[p + format].ms)),
            key + "/" + format,
          );
        }
      }
      for (const policy of ["item", "group", "all", "none"]) {
        await set("policy", policy);
        const row = record.trace.policies[policy];
        assert.deepEqual(
          await shown("reads", "strict"),
          [row.reads, row.strict].map(fmt),
        );
      }
      await fits(320);
      assert.deepEqual(await download("guide"), guide);
      const raw = await download("zip");
      assert.deepEqual(raw, zip);
      runDownload(tmp, raw, guide);
      const exchange = await download("exchangeZip");
      const expected = python(root, "-c", [
        "import sys",
        "sys.path.insert(0, sys.argv[1])",
        "from optional import lantern_latch_pulse_gap_window_exchange_kit as kit",
        "sys.stdout.buffer.write(kit.build())",
      ].join("\n"), root);
      assert.deepEqual(exchange, expected);
      fs.writeFileSync(path.join(tmp, "exchange.zip"), exchange, { flag: "wx" });
      python(tmp, "-m", "zipfile", "-e", "exchange.zip", ".");
      const demo = JSON.parse(execFileSync(process.execPath, ["check.cjs"], {
        cwd: path.join(tmp, "OfferWatch-Exchange"),
      }));
      assert.equal(demo.agent_checks, 40);
      assert.equal(demo.sample.pending.origin, 1700000002000);
      assert.equal(demo.sent, false);
      assert.deepEqual(errors, []);
    } finally {
      await browser.close();
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  },
);
