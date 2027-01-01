"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { Script, runInNewContext } = require("node:vm");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, "..");
const source = path.join(root, "docs/renew-mirror.ko.html");
const copy = process.env.OW_MIRROR_COPY || source;
const html = fs.readFileSync(source, "utf8");
const marker =
  /(<script id="sample" type="application\/json">)([\s\S]*?)(<\/script>)/;
const script = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const {
  compare,
  studies,
  columns,
  methods,
  formats,
  scenes,
  stores,
  labels,
  defaults,
  measures,
  filters,
  presets,
  expand,
  paired,
  casesFor,
  labelFor,
} = runInNewContext(
  script +
    "\n;({compare,studies,columns,methods,formats,scenes,stores,labels,defaults,measures,filters,presets,expand,paired,casesFor,labelFor})",
);
const plain = (x) => JSON.parse(JSON.stringify(x));
const readyMarker =
  /(<script id="ready" type="application\/json">)([\s\S]*?)(<\/script>)/;
const read = (suffix) =>
  JSON.parse(
    fs.readFileSync(
      path.join(root, "results/measured/catch-renew-mirror" + suffix + ".json"),
      "utf8",
    ),
  );
const records = { initial: read("").rows, ready: read("-ready").rows };
const fonts = read("-font");
assert.deepEqual(plain(studies), {
  initial: "초기 시험",
  ready: "글꼴 준비 후 재시험",
});
assert.equal(defaults.study, "ready");
assert.equal(fonts.rows.length, 40);
assert.deepEqual(fonts.pairs, { gained: 20, lost: 0, both: 0, neither: 0 });
for (const policy of ["empty", "primed"]) {
  const group = fonts.rows.filter((r) => r.policy === policy);
  assert.equal(group.length, 20);
  const median = (f) => {
    const times = group.map(f).sort((a, b) => a - b);
    return (times[9] + times[10]) / 2;
  };
  const cold = policy === "empty";
  assert.equal(
    median((r) => r.renderDelayMs),
    cold ? 672 : 33.5,
  );
  assert.equal(
    median((r) => r.setupMs),
    cold ? 0 : 615,
  );
  assert.equal(
    median((r) => r.setupMs + r.renderDelayMs),
    cold ? 672 : 649,
  );
  assert.equal(group.filter((r) => r.status === "shown").length, cold ? 0 : 20);
}
for (const value of ["672ms", "33.5ms", "615ms", "649ms", "0/20건", "20/20건"])
  assert(html.includes(value));
const keys = Object.keys;
const names = keys(methods);
assert.deepEqual(names, ["rotate", "batch", "full", "changes", "journal"]);
assert.deepEqual(keys(stores), ["all", "first", "repeat"]);
assert.deepEqual(keys(formats), ["json", "html"]);
const counts = {
  normal: 12,
  gap: 4,
  delay: 2,
  late: 1,
  outage: 1,
  flat: 1,
  withdraw: 1,
  fee: 1,
};
assert.deepEqual(keys(scenes), ["all", ...keys(counts)]);
function validate(rows) {
  assert.equal(rows.length, 460);
  const identities = new Set();
  for (const row of rows) {
    assert.deepEqual(keys(row).sort(), [...columns].sort());
    assert(["first", "repeat"].includes(row.store));
    assert(names.includes(row.method) && Object.hasOwn(formats, row.format));
    assert(Object.hasOwn(counts, row.scene));
    assert.match(row.sku, /^RP-(0[1-9]|1[012])$/);
    const id = [row.store, row.scene, row.sku, row.method, row.format].join(
      "/",
    );
    assert(!identities.has(id));
    identities.add(id);
    assert.equal(
      row.eligible,
      !["flat", "withdraw", "fee"].includes(row.scene),
    );
    assert(Object.hasOwn(labels, row.status));
    if (row.status === "shown") {
      assert(row.eligible && row.cart && row.candidate);
      assert(
        Number.isInteger(row.latencyMs) &&
          row.latencyMs >= 0 &&
          row.latencyMs < 4000,
      );
    } else assert.equal(row.latencyMs, null);
    for (const field of ["cart", "candidate"])
      assert.equal(typeof row[field], "boolean");
    for (const field of ["gets", "wire", "body", "errors", "deviceBytes"])
      assert(Number.isSafeInteger(row[field]) && row[field] >= 0, field);
    assert(
      row.gets > 0 &&
        row.body > 0 &&
        row.deviceBytes > 0 &&
        row.wire > row.body &&
        row.gets > row.errors,
    );
    assert.equal(
      row.errors > 0,
      ["gap", "delay", "late", "outage"].includes(row.scene),
    );
  }
  for (const store of ["first", "repeat"])
    for (const scene in counts)
      for (const format of keys(formats))
        for (const method of names) {
          const selected = rows.filter(
            (r) =>
              r.store === store &&
              r.scene === scene &&
              r.format === format &&
              r.method === method,
          );
          assert.equal(selected.length, counts[scene]);
        }
  return [...identities].sort();
}
assert.deepEqual(validate(records.initial), validate(records.ready));
if (process.argv.includes("--embed")) {
  function embed(page, regex, rows) {
    const text = rows
      .map(
        (r) =>
          "      " +
          JSON.stringify(columns.map((c) => r[c])).replaceAll("<", "\\u003c"),
      )
      .join(",\n");
    assert(regex.test(page));
    return page.replace(
      regex,
      (_, start, old, end) => start + "[\n" + text + "\n    ]" + end,
    );
  }
  process.stdout.write(
    embed(embed(html, marker, records.initial), readyMarker, records.ready),
  );
  return;
}
assert.equal(html, fs.readFileSync(copy, "utf8"));
assert.match(html, /default-src 'none'/);
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\b(?:src|href)\s*=\s*["']|\b(?:innerHTML|fetch|localStorage|indexedDB|sessionStorage|sendBeacon|XMLHttpRequest)\b/i,
);
const present = (r) => r.status === "shown";
const embedded = {};
for (const study of keys(studies)) {
  const rows = records[study];
  const data = plain(
    expand(
      JSON.parse(html.match(study === "initial" ? marker : readyMarker)[2]),
    ),
  );
  embedded[study] = data;
  assert.deepEqual(
    data,
    rows,
    "Embedded data differs from measured mirror rows",
  );
  const successful = (rs) => rs.filter(present);
  const stats = (rs) => {
    const sorted = successful(rs)
      .map((r) => r.latencyMs)
      .sort((a, b) => a - b);
    const size = sorted.length;
    const out = {
      total: rs.length,
      eligible: rs.filter((r) => r.eligible).length,
      shown: size,
      latency: !size
        ? null
        : size % 2 === 1
          ? sorted[size >> 1]
          : (sorted[size / 2 - 1] + sorted[size / 2]) / 2,
    };
    for (const field of [
      "candidate",
      "cart",
      "gets",
      "wire",
      "deviceBytes",
      "body",
      "errors",
    ])
      out[field] = rs.reduce((x, r) => Number(r[field]) + x, 0);
    for (const status of ["wrong", "unknown", "short"])
      out[status] = rs.filter((r) => r.status === status).length;
    return out;
  };
  let checks = 0;
  for (const store of keys(stores))
    for (const scene of keys(scenes)) {
      const subset = rows.filter(
        (r) =>
          (store === "all" || r.store === store) &&
          (scene === "all" || r.scene === scene),
      );
      const samples = (method, format) =>
        subset.filter((r) => r.method === method && r.format === format);
      const oracle = Object.fromEntries(
        names.map((m) => [
          m,
          Object.fromEntries(
            keys(formats).map((f) => [f, stats(samples(m, f))]),
          ),
        ]),
      );
      for (const format of keys(formats))
        for (const baseline of names)
          for (const candidate of names) {
            const a = samples(baseline, format),
              b = samples(candidate, format);
            const opts = { study, store, scene, baseline, candidate, format };
            if (baseline === candidate) {
              assert.throws(() => compare(data, { ...opts, measure: "shown" }));
              continue;
            }
            let gains = 0,
              losses = 0;
            for (const row of a) {
              const match = b.find(
                (r) =>
                  r.scene === row.scene &&
                  r.sku === row.sku &&
                  r.store === row.store,
              );
              assert(match);
              if (present(row) && !present(match)) losses++;
              if (!present(row) && present(match)) gains++;
            }
            for (const measure of keys(measures)) {
              const result = compare(data, { ...opts, measure });
              assert.deepEqual(plain(result.before), oracle[baseline][format]);
              assert.deepEqual(plain(result.after), oracle[candidate][format]);
              assert.equal(result.gains, gains);
              assert.equal(result.losses, losses);
              assert.equal(
                result.after.shown - result.before.shown,
                gains - losses,
              );
              const maximum = Math.max(
                0,
                ...Object.values(oracle).flatMap((r) =>
                  Object.values(r).map((x) => x[measure] ?? 0),
                ),
              );
              assert.equal(result.maximum, maximum);
              assert.equal(result.bars.length, names.length);
              for (const bar of result.bars) {
                assert.equal(bar.lanes.length, 2);
                for (const { fmt, total } of bar.lanes)
                  assert.equal(
                    total[measure],
                    oracle[bar.method][fmt][measure],
                  );
              }
              if (measure === "shown") {
                assert.equal(result.events.length, a.length);
                const amounts = {
                  all: a.length,
                  different: gains + losses,
                  gain: gains,
                  loss: losses,
                  negative: a.length - result.before.eligible,
                };
                for (const f in filters)
                  assert.equal(casesFor(result.events, f).length, amounts[f]);
                for (const pair of result.events) {
                  assert.deepEqual(
                    pair.x,
                    a.find(
                      (x) =>
                        x.store === pair.y.store &&
                        x.sku === pair.y.sku &&
                        x.scene === pair.y.scene,
                    ),
                  );
                  assert.equal(
                    pair.change,
                    Number(present(pair.y)) - Number(present(pair.x)),
                  );
                }
              }
              checks++;
            }
          }
    }
  for (const field of keys(defaults))
    assert.throws(() => compare(data, { ...defaults, [field]: "toString" }));
  assert.throws(() => casesFor([], "toString"));
  assert.throws(() => paired(rows.slice(0, 1), []));
  assert.throws(() =>
    paired(rows.slice(0, 1), [{ ...rows[0], eligible: !rows[0].eligible }]),
  );
  const noDisplays = compare(data, { ...defaults, scene: "flat" });
  assert.equal(noDisplays.before.eligible, 0);
  assert.equal(noDisplays.metrics[0].delta, "대상 없음");
  assert.equal(labelFor({ latency: null }, "latency"), "표시 없음");
  assert.equal(checks, 8640);
  console.log(
    study,
    checks + " comparisons, paired outcomes and measured bytes passed",
  );
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    for (const width of [320, 390, 510, 511, 700, 701, 960, 961, 1280]) {
      const page = await browser.newPage({
        viewport: { width, height: 840 },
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
      const fit = async () => {
        const over = await page.evaluate(() =>
          [
            ...document.querySelectorAll(
              "body,main,header,section,details,footer,div,button,select,label,span,b,small,p,h1,h2,h3",
            ),
          ]
            .filter(
              (el) => el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2,
            )
            .map((el) => [
              el.className,
              el.id,
              el.textContent.slice(0, 30),
              el.clientWidth,
              el.scrollWidth,
            ]),
        );
        assert.deepEqual(
          over,
          [],
          "overflow at " + width + "px " + JSON.stringify(over),
        );
      };
      const snap = async (name) => {
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width))
          await page.screenshot({
            fullPage: true,
            path: path.join(
              process.env.OW_PREVIEW,
              "mirror-" + name + "-" + width + ".png",
            ),
          });
      };
      const rendered = async (opts) => {
        const result = compare(embedded[opts.study], opts);
        assert.equal(await at("study").inputValue(), opts.study);
        assert.equal(
          (await at("studyNote").innerText()).includes("fc-list"),
          opts.study === "ready",
        );
        const view = await page.evaluate(() => ({
          selection,
          filter: at("filter").value,
          event: at("event").value,
          displays: [...at("trace").querySelectorAll("b")].map(
            (e) => e.textContent,
          ),
          bars: [...at("chart").querySelectorAll(".lane span:last-child")].map(
            (e) => e.textContent,
          ),
          widths: [...at("chart").querySelectorAll(".track i")].map((e) =>
            parseFloat(e.style.width),
          ),
          metrics: [...at("metrics").querySelectorAll("b")].map(
            (e) => e.textContent,
          ),
          labels: [...at("metrics").querySelectorAll("small")].map(
            (e) => e.textContent,
          ),
          measure: at("measures").querySelector("button[aria-pressed=true]")
            .value,
          dots: at("trace").querySelectorAll(".rail i").length,
          marker: at("chart").querySelectorAll(".active").length,
        }));
        assert.deepEqual(view.selection, plain(opts));
        assert.equal(view.measure, opts.measure);
        assert.equal(view.marker, names.length);
        assert.deepEqual(
          view.metrics,
          plain(result.metrics.map((m) => m.delta)),
        );
        assert.deepEqual(
          view.labels,
          plain(result.metrics.map((m) => m.label)),
        );
        const lanes = result.bars.flatMap((b) => b.lanes);
        assert.deepEqual(
          view.bars,
          plain(lanes.map((l) => labelFor(l.total, opts.measure))),
        );
        for (const [i, lane] of lanes.entries()) {
          const length = result.maximum
            ? (100 * (lane.total[opts.measure] ?? 0)) / result.maximum
            : 0;
          assert(Math.abs(length - view.widths[i]) < 0.001);
        }
        const event = casesFor(result.events, view.filter).find(
          (e) => e.id === view.event,
        );
        assert(event);
        assert.equal(
          view.dots,
          Number(present(event.x)) + Number(present(event.y)),
        );
        for (const [i, r] of [event.x, event.y].entries()) {
          assert(view.displays[i].startsWith(labels[r.status]));
          if (present(r))
            assert(
              view.displays[i].includes(
                r.latencyMs.toLocaleString("ko-KR") + "ms",
              ),
            );
        }
        return view;
      };
      await rendered(defaults);
      await fit();
      await snap("sample");
      const opts = plain(defaults);
      for (const [i, [, baseline, candidate]] of presets.entries()) {
        const button = at("presets").locator("button").nth(i);
        await button.press("Enter");
        assert.equal(await button.getAttribute("aria-pressed"), "true");
        Object.assign(opts, { baseline, candidate });
        await rendered(opts);
      }
      await at("guide").locator("summary").press("Space");
      const choose = async (key, value) => {
        await at(key).selectOption(value);
        opts[key] = value;
        await rendered(opts);
      };
      await choose("study", "initial");
      await fit();
      await snap("initial");
      await choose("study", "ready");
      await choose("format", "html");
      await choose("store", "repeat");
      await choose("scene", "gap");
      await choose("candidate", "journal");
      for (const field in measures) {
        await at("measures")
          .locator('button[value="' + field + '"]')
          .press("Space");
        opts.measure = field;
        await rendered(opts);
        await fit();
        if (field === "wire") await snap("gap");
      }
      for (const scene of keys(scenes)) await choose("scene", scene);
      await fit();
      await choose("scene", "all");
      await choose("store", "all");
      if (width < 701) await choose("study", "initial");
      const choices = await at("filter")
        .locator("option")
        .evaluateAll((list) => list.map((o) => o.value));
      for (const key of choices) {
        await at("filter").selectOption(key);
        const last = await at("event")
          .locator("option")
          .last()
          .getAttribute("value");
        await at("event").selectOption(last);
        const current = await rendered(opts);
        assert.equal(current.filter, key);
        assert.equal(current.event, last);
      }
      const swap = async (key) => {
        const value = opts[key === "candidate" ? "baseline" : "candidate"];
        await at(key).selectOption(value);
        [opts.baseline, opts.candidate] = [opts.candidate, opts.baseline];
        return rendered(opts);
      };
      await swap("baseline");
      const { filter, event } = await swap("candidate");
      await fit();
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        at("save").press("Enter"),
      ]);
      assert.deepEqual(
        JSON.parse(fs.readFileSync(await download.path(), "utf8")),
        {
          selection: opts,
          filter,
          event,
          studyLabel: studies[opts.study],
          rows: records[opts.study],
        },
      );
      assert.equal(
        download.suggestedFilename(),
        "offerwatch-mirror-" + opts.study + ".json",
      );
      await at("reset").press("Enter");
      await rendered(defaults);
      assert(await at("methods").isHidden());
      assert.deepEqual(errors, []);
      await page.close();
      console.log(
        width + "px mirror controls, paired case and offline download passed",
      );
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
