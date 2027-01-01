"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const lab = require("../tools/lantern_latch_pulse_spare.js");

const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/lantern-latch-pulse-spare.ko.html");
const html = fs.readFileSync(file, "utf8");
const data = JSON.parse(html.match(/const measured=(\{[^\n]*\});/)[1]);
const archive = Buffer.from(
  html.match(/const archive="([A-Za-z0-9+/=]+)";/)[1],
  "base64",
);
const name = "OfferWatch-Spare.pyz";
const digest = (bytes, fmt = "hex") =>
  createHash("sha256").update(bytes).digest(fmt);
const python = (...args) =>
  execFileSync("python3", args, {
    cwd: root,
    timeout: 30000,
    stdio: ["ignore", "pipe", "pipe"],
  });
const methods = ["spread", "fixed", "bell", "first", "learned", "retry"];
const kinds = ["current", "pair", "union"];
const missing = { tenth: [15, 25], burst: [10, 11, 12, 13, 14], all: [] };
const prices = ["bytes", "with64"];

test("the published offline page, embedded program and script policies reproduce", () => {
  const rendered = python(
    "-B",
    "-c",
    "from optional import lantern_latch_pulse_spare_page as p; import sys; sys.stdout.buffer.write(p.render())",
  );
  assert.equal(digest(rendered), digest(html));
  const program = python(
    "-B",
    "-c",
    "from optional import lantern_latch_pulse_spare_kit as k; import sys; sys.stdout.buffer.write(k.build())",
  );
  assert.deepEqual(archive, program);
  assert.ok(html.includes(digest(archive)));
  for (const folder of ["artifacts", ""]) {
    const pathname = path.join(root, folder, name);
    if (fs.existsSync(pathname))
      assert.deepEqual(fs.readFileSync(pathname), archive);
  }
  const hashes = ["style", "script"].map((tag) => {
    const bodies = [
      ...html.matchAll(new RegExp("<" + tag + ">(.*?)</" + tag + ">", "gs")),
    ];
    assert.equal(bodies.length, 1);
    return tag + "-src 'sha256-" + digest(bodies[0][1], "base64") + "'";
  });
  assert.equal(
    html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1],
    [
      "default-src 'none'",
      "connect-src 'none'",
      ...hashes,
      "base-uri 'none'",
      "form-action 'none'",
    ].join("; "),
  );
  assert.doesNotMatch(
    html,
    /innerHTML|localStorage|sessionStorage|XMLHttpRequest|fetch\(|<form|<iframe|sendBeacon/,
  );
});

test("the embedded model, monthly totals and display counts agree with the pinned panels", () => {
  const read = (suffix) =>
    JSON.parse(
      fs.readFileSync(
        path.join(
          root,
          "results/measured/lantern-latch-pulse-spare" + suffix + ".json",
        ),
        "utf8",
      ),
    );
  const base = read(""),
    repeat = read("-ab");
  assert.deepEqual(data.model, base.model);
  function check(d, parts) {
    const sum = (f) => parts.reduce((n, p) => n + f(p), 0);
    for (const key of ["groups", "episodes", "oracle_found"])
      assert.equal(
        d[key],
        sum((p) => p[key]),
      );
    for (const [arm, row] of Object.entries(d.arms)) {
      for (const [k, v] of Object.entries(row))
        assert.equal(
          v,
          sum((p) => p.arms[arm][k]),
        );
      assert.equal(row.found + row.missed, d.episodes);
      assert.ok(row.early <= row.found && row.failures <= row.attempts);
    }
    for (const cost of prices) {
      const match = d.matches[cost];
      if (match) assert.ok(match[1] <= d.arms.learned[cost]);
    }
  }
  assert.equal(Object.keys(data.market).length, 90);
  for (const [key, group] of Object.entries(data.market)) {
    const [label, mask, budget] = key.split("_");
    const months = label === "sum" ? ["jun", "sep"] : [label];
    check(
      group,
      months.map((m) => base.panels[m + "25"].results[mask][budget]),
    );
    for (const row of Object.values(group.arms))
      assert.ok(row.found <= group.oracle_found);
  }
  for (const [label, group] of Object.entries(data.test)) {
    const months = label === "sum" ? ["nov", "dec"] : [label];
    check(
      group,
      months.map((m) => repeat.panels[m + "25"].result),
    );
    for (const mask of Object.keys(missing)) {
      for (const kind of kinds) {
        const key = mask + "_" + kind + "_";
        for (const k of ["found", "missed", "early", "attempts", "failures"]) {
          assert.equal(
            group.arms[key + "html"][k],
            group.arms[key + "json"][k],
          );
        }
      }
    }
  }
  assert.deepEqual(data.encoding.pair_int, [9, 14, 9, 720]);
  assert.deepEqual(data.union.union_int, [12, 14, 9, 720]);
  assert.deepEqual(data.paired.shared, [10, 13, 3, 0]);
});

const metrics = (x) => [x.found, x.missed, x.early, x.attempts];
const table = (arms, cost) =>
  ["primary", ...methods].map((k) => {
    const x = arms[k];
    return [...metrics(x), x.failures, ...(cost ? [x[cost]] : [])];
  });

// Dispatch native change events inside Chromium so all combinations run
// without thousands of separate browser round trips. Only read visible DOM.
function panels() {
  const byId = (id) => document.getElementById(id);
  const numbers = (id) =>
    Array.from(byId(id).querySelectorAll("tr"), (row) =>
      Array.from(row.querySelectorAll("td"), (cell) =>
        Number(cell.textContent.replaceAll(",", "")),
      ),
    );
  const values = (id) => Array.from(byId(id).options, (o) => o.value);
  const focus = (id) =>
    Array.from(byId(id).rows).findIndex((r) => r.classList.contains("focus"));
  function each(ids, visit) {
    const [id, ...rest] = ids;
    for (const v of values(id)) {
      const el = byId(id);
      if (el.value !== v) {
        el.value = v;
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }
      if (rest.length) each(rest, visit);
      else visit();
    }
  }
  const val = (id) => byId(id).value;
  const market = [],
    repeat = [],
    local = [];
  each(["source", "mask", "budget", "arm", "cost"], () => {
    market.push([
      [val("source"), val("mask"), val("budget")].join("_"),
      val("arm"),
      val("cost"),
      focus("market"),
      numbers("market"),
      byId("base").value,
      byId("picked").value,
    ]);
  });
  each(["month", "loss", "extra"], () => {
    repeat.push([val("month"), val("loss"), val("extra"), numbers("ab")]);
  });
  each(["localBudget", "localMask", "method", "missing"], () => {
    local.push([
      Number(val("localBudget")),
      val("localMask"),
      val("method"),
      val("missing"),
      focus("results"),
      numbers("results"),
      numbers("signals"),
      Array.from(byId("timeline").children, (el) => el.className),
    ]);
  });
  return { market, repeat, local };
}

function verifyPanels({ market, repeat, local }) {
  assert.equal(market.length, 1080);
  for (const [key, arm, cost, focus, rows, base, picked] of market) {
    const d = data.market[key];
    assert.equal(focus, methods.indexOf(arm) + 1);
    assert.deepEqual(rows, table(d.arms, cost));
    assert.equal(base, d.arms.primary.found / d.episodes);
    assert.equal(picked, d.arms[arm].found / d.episodes);
  }
  assert.equal(repeat.length, 18);
  for (const [month, mask, cost, rows] of repeat) {
    const arms = data.test[month].arms;
    assert.deepEqual(
      rows,
      kinds.flatMap((kind) =>
        ["html", "json"].map((fmt) => {
          const x = arms[[mask, kind, fmt].join("_")];
          return [...metrics(x), x[cost]];
        }),
      ),
    );
  }
  assert.equal(local.length, 540);
  for (const [
    budget,
    mask,
    method,
    loss,
    focus,
    rows,
    signals,
    states,
  ] of local) {
    const blocked = data.masks[mask];
    const { arms } = lab.compare(data.rows, data.model, budget, blocked);
    assert.equal(focus, methods.indexOf(method) + 1);
    assert.deepEqual(rows, table(arms));
    const predicted = lab.signals(
      data.rows,
      data.model,
      budget,
      blocked,
      missing[loss],
    );
    assert.deepEqual(
      signals,
      kinds.map((k) => metrics(predicted[k])),
    );
    assert.deepEqual(
      states,
      Array.from({ length: 20 }, (_, i) => {
        const t = i + 6;
        if ([7, 17, 18, 22, 25].includes(t)) return "core";
        if (!arms[method].trials.includes(t)) return "none";
        return blocked.includes(t) ? "blocked" : "extra";
      }),
    );
  }
}

test(
  "offline Chromium checks every selector, local exports, reset, mobile widths and executable download",
  {
    skip: process.env.LANTERN_FEED_BROWSER !== "1",
    timeout: 90000,
  },
  async () => {
    const app = await require("playwright").chromium.launch();
    try {
      const page = await app.newPage({
        locale: "ko-KR",
        offline: true,
        serviceWorkers: "block",
      });
      page.setDefaultTimeout(7000);
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (!/^(file:|blob:)/.test(r.url())) errors.push(r.url());
      });
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(pathToFileURL(file).href);
      const cells = (id) =>
        page
          .locator("#" + id + " tr")
          .evaluateAll((rows) =>
            rows.map((row) =>
              Array.from(row.querySelectorAll("td")).flatMap((td) =>
                td.textContent.replaceAll(",", "").split("/").map(Number),
              ),
            ),
          );
      assert.deepEqual(await cells("pixels"), [
        ...Object.values(data.encoding),
        ...Object.values(data.union),
      ]);
      assert.deepEqual(await cells("paired"), Object.values(data.paired));
      verifyPanels(await page.evaluate(panels));
      assert.doesNotMatch(await page.innerText("body"), /undefined|NaN/);

      await page.selectOption("#localBudget", "4");
      await page.selectOption("#localMask", "third");
      await page.selectOption("#method", "retry");
      await page.selectOption("#missing", "burst");
      const checkLocal = async (rows) => {
        const args = [rows, data.model, 4, data.masks.third];
        assert.deepEqual(
          await cells("results"),
          table(lab.compare(...args).arms),
        );
        const signals = lab.signals(...args, missing.burst);
        assert.deepEqual(
          await cells("signals"),
          kinds.map((k) => metrics(signals[k])),
        );
      };
      await checkLocal(data.rows);
      const outputs = JSON.parse(
        python(
          "-B",
          "-c",
          "from tools import lantern_latch_pulse_spare_cli as c; import json; print(json.dumps([b.decode() for b in c.examples()]))",
        ),
      );
      const files = outputs
        .map((text, i) => ({
          name: "PRIVATE_" + i + ".csv",
          mimeType: "text/csv",
          buffer: Buffer.from(text),
        }))
        .reverse();
      const select = async (files) => {
        await page.setInputFiles("#files", files);
        await page.waitForFunction(
          () => !document.querySelector("#files").files.length,
        );
        assert.equal(await page.inputValue("#files"), "");
        assert.doesNotMatch(
          await page.innerText("body"),
          /PRIVATE_|SECRET_SKU/,
        );
      };
      await select(files);
      await checkLocal(data.rows);
      const loaded = await page.textContent("#total");
      assert.match(loaded, /내 파일/);
      // Flatten the series to distinguish uploaded results from the built-in demo.
      const flat = outputs.map((text, i) => ({
        ...files[i],
        buffer: Buffer.from(
          outputs[0]
            .replaceAll("ITEM01", "SECRET_SKU")
            .replaceAll("2025-01-01", text.match(/2025-01-\d\d/)[0]),
        ),
      }));
      const zero = Array(25).fill(data.rows[0]);
      await select(flat);
      await checkLocal(zero);
      await page.locator("#reset").press("Enter");
      await checkLocal(data.rows);
      const reset = await page.textContent("#total");
      assert.notEqual(reset, loaded);
      for (const bad of [
        files.slice(1),
        [files[1], ...files.slice(1)],
        [{ ...files[0], buffer: Buffer.from([0xff]) }, ...files.slice(1)],
        [flat[0], ...files.slice(0, 24)],
      ]) {
        await select(flat);
        await checkLocal(zero);
        await select(bad);
        assert.equal(await page.textContent("#total"), reset);
        assert.match(await page.textContent("#status"), /예제/);
        await checkLocal(data.rows);
      }
      await page.evaluate(() =>
        document.querySelectorAll("details").forEach((el) => (el.open = true)),
      );
      for (const width of [
        320, 360, 390, 500, 501, 760, 820, 821, 900, 1100, 1440,
      ]) {
        await page.setViewportSize({ width, height: 800 });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          "overflow at " + width,
        );
      }
      const pending = page.waitForEvent("download");
      await page.locator("#download").press("Enter");
      const download = await pending;
      assert.equal(download.suggestedFilename(), name);
      const saved = await download.path();
      assert.deepEqual(fs.readFileSync(saved), archive);
      const demo = JSON.parse(
        python("-I", "-B", saved, "demo", "--budget", "4", "--blocked", "8,12"),
      );
      const expected = lab.compare(data.rows, data.model, 4, [8, 12]);
      for (const [key, value] of Object.entries(expected))
        assert.deepEqual(demo[key], value);
      assert.equal(demo.sent, false);
      assert.equal(demo.may_display, false);
      assert.deepEqual(errors, []);
    } finally {
      await app.close();
    }
  },
);
