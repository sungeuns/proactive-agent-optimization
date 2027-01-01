"use strict";

// Replay actual local Store API response bodies in a separate browser reader.
// Coupon discovery is measured before customer-specific cart verification.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const copy = require("../examples/lantern/channel.json");
const reader = path.resolve(__dirname, "../tools/lantern_window.js");

function measured() {
  const cases = [];
  for (const set of ["open-a", "open-b", "short-a", "short-b"]) {
    const records = require(
      "../results/measured/lantern-channel-" + set + ".json",
    );
    for (const {
      case: id,
      kind,
      poll,
      seller,
      initial,
      grant,
    } of records.rows) {
      if (!poll.length) {
        assert.equal(kind, "revoked");
        continue;
      }
      const [{ finish, total, rows }] = poll;
      const watch = {
        item: initial.id,
        sku: initial.sku,
        merchant: "local",
        link: initial.permalink,
        allowed: grant.allowed,
        now: finish,
      };
      const snapshot = { merchant: "local", fresh: true, total, rows };
      const { code, end } = seller;
      const candidate = { code, end };
      const expected = finish + 600 <= end * 1000 ? candidate : null;
      cases.push({
        name: [set, id, kind].join(" "),
        watch,
        snapshot,
        expected,
        candidate,
      });
    }
  }
  assert.equal(cases.length, 43);
  assert.equal(cases.filter((c) => c.expected).length, 31);
  return cases;
}

const sku = "FLAX-98";
const link = "https://fixture.invalid/flax";
const merchant = "fixture";
const value = {
  code: "PINE5049",
  end: Date.parse("2028-02-29T19:30:00+09:00") / 1000,
};
const deadline = "2028-02-29 19:30:00 KST";
const watch = {
  item: 1,
  sku,
  link,
  merchant,
  allowed: true,
  now: value.end * 1000 - 600,
};
const marked = "<b data-ow-code>" + value.code + "</b>";
const snippet = "<p>" + sku + " 할인 " + marked + " " + deadline + "</p>";
const row = {
  id: 1,
  sku,
  permalink: link,
  type: "simple",
  is_password_protected: false,
  short_description: snippet,
};
const other = Array.from({ length: 100 }, (_, i) => ({
  ...row,
  id: i + 3,
  sku: "TEA-" + (i + 3),
  permalink: link + "/" + (i + 3),
  short_description: "<p>찻잎</p>",
}));
function page(rows = [row]) {
  return { merchant, fresh: true, total: rows.length, rows };
}
function challenges() {
  assert.equal(copy.length, 20);
  return copy.map(({ html, id }, i) => {
    const desc = html
      .replace(">{code}<", " data-ow-code>" + value.code + "<")
      .replace("{other}", "FERN8193")
      .replace("{sku}", sku)
      .replace("{end}", deadline);
    const rows = other.slice(0, 99);
    rows.splice(Math.round((i * 99) / 19), 0, {
      ...row,
      short_description: desc,
    });
    return { name: id, watch, snapshot: page(rows), expected: value };
  });
}

function negative() {
  const invalid = [];
  function reject(name, w = watch, snapshot = page()) {
    invalid.push({ name, watch: w, snapshot, expected: null });
  }
  for (const change of [
    { item: 0 },
    { item: true },
    { item: 2 },
    { item: 1.5 },
    { allowed: false },
    { allowed: 1 },
    { allowed: "true" },
    { sku: sku + "0" },
    { link: link + "/" },
    { merchant: "different" },
    { now: -1 },
    { now: watch.now + 1 },
    { now: watch.now + 600 },
    { now: String(watch.now) },
    { now: watch.now + 0.1 },
  ])
    reject("watch " + JSON.stringify(change), { ...watch, ...change });
  for (const change of [
    { merchant: "wrong" },
    { fresh: false },
    { fresh: 1 },
    { total: 101 },
    { total: 0 },
    { total: "1" },
    { rows: null },
  ])
    reject("snapshot " + JSON.stringify(change), watch, {
      ...page(),
      ...change,
    });
  for (const rows of [
    [],
    [row, ...other],
    [row, row],
    [other[0], other[0], row],
    [row, { ...other[0], permalink: link }],
    [{ ...other[0], sku }, row],
    [null],
    [...other],
  ])
    reject("collection " + invalid.length, watch, page(rows));
  for (const change of [
    { id: 0 },
    { id: true },
    { sku: "MINT-1" },
    { permalink: link + "/" },
    { type: "variable" },
    { is_password_protected: true },
    { is_password_protected: 0 },
    { short_description: null },
  ])
    reject(
      "target " + JSON.stringify(change),
      watch,
      page([{ ...row, ...change }]),
    );
  for (const bad of [
    "",
    "/item",
    "https://user:pass@fixture.invalid/flax",
    "https://fixture.invalid/#other",
    "file:///tmp/x",
  ])
    reject(
      "link " + bad,
      { ...watch, link: bad },
      page([{ ...row, permalink: bad }]),
    );
  for (const html of [
    snippet.replace(" data-ow-code", ""),
    snippet.replace("data-ow-code", 'data-ow-code="no"'),
    snippet.replace("data-ow-code", "data-ow-code data-ow-code"),
    snippet.replace(marked, "<s>" + marked + "</s>"),
    snippet.replace(sku, "<s>" + sku + "</s>"),
    snippet.replace(deadline, "<s>" + deadline + "</s>"),
    snippet.replace("19:30", "19:<s>30</s>"),
    snippet.replace(marked, "<b data-ow-code><em>PINE5049</em></b>"),
    snippet.replace(marked, "<strong data-ow-code>PINE5049</b>"),
    snippet.replace(marked, "<strong data-ow-code>PINE5049"),
    snippet + marked,
    snippet + "<em data-ow-code>FERN8193</em>",
    snippet + "<span>PINE5049</span>",
    snippet + " FERN8193 BEAN8391",
    snippet.replace("PINE5049", "PINE123"),
    snippet.replace("PINE5049", "pine5049"),
    snippet.replace("PINE5049", "PINE5049\n"),
    snippet.replace(sku, "X" + sku),
    snippet.replace(sku, sku + "0"),
    snippet + sku,
    snippet.replace("02-29", "02-30"),
    snippet.replace("19:30", "24:00"),
    snippet.replace("KST", "UTC"),
    snippet + " " + deadline,
    snippet + "<span hidden>FEED</span>",
    snippet + "<!-- hi -->",
    snippet + "<br class=x>",
    snippet + "<img src='https://fixture.invalid/tracker'>",
    snippet + "<iframe></iframe>",
    snippet + "<script>window.__bad=true</script>",
    snippet + "<a href='https://fixture.invalid/'>go</a>",
    snippet + "<style>p{display:none}</style>",
    snippet + "<svg />",
    snippet + "&nbsp;",
    snippet + "\x00",
    snippet + "<",
    snippet + "x".repeat(500),
    snippet + " ".repeat(4097),
    "<div>".repeat(12) + snippet + "</div>".repeat(12),
  ])
    reject(
      "notice " + html.slice(-120),
      watch,
      page([{ ...row, short_description: html }]),
    );
  return invalid;
}

// Each observation preserves the native IDs, header total, timing and target
// product body. Unrelated synthetic neighbors are reconstructed for the reader.
function burstCases() {
  const cases = [];
  for (const group of ["early", "late", "first", "last", "race"]) {
    const doc = require(
      "../results/measured/lantern-window-" + group + ".json",
    );
    for (const record of doc.rows) {
      const { initial, seller } = record;
      for (const q of record.reads) {
        const rows = q.ids.map((id) =>
          id === initial.id
            ? q.target
            : {
                id,
                sku: "OTHER-" + id,
                permalink: "http://offerwatch.invalid/?product=other-" + id,
                type: "simple",
                short_description: "",
                is_password_protected: false,
              },
        );
        const snapshot = {
          merchant: "local",
          fresh: true,
          total: q.total,
          rows,
        };
        const watch = {
          item: initial.id,
          sku: initial.sku,
          merchant: "local",
          link: initial.permalink,
          now: q.finish,
          allowed: true,
        };
        const candidate =
          q.target && q.n === q.total && seller.end * 1000 - q.finish >= 600;
        cases.push({
          name: group + " " + record.case + " " + q.path,
          watch,
          snapshot,
          expected: candidate ? { code: seller.code, end: seller.end } : null,
        });
      }
    }
  }
  assert.equal(cases.length, 233);
  return cases;
}
async function main() {
  const burst = burstCases();
  const observed = measured();
  const shape = observed.map(({ name, watch, snapshot, candidate }) => ({
    name: name + " (markup only)",
    watch: { ...watch, now: candidate.end * 1000 - 1000 },
    snapshot,
    expected: candidate,
  }));
  const large = challenges(),
    guards = negative();
  const alternate =
    snippet.replace(" data-ow-code>", ' data-ow-code="">') +
    "<br /><s>옛 쿠폰 FERN8193</s>";
  const examples = [
    ...burst,
    ...observed,
    ...shape,
    ...large,
    ...guards,
    {
      name: "serialized empty attribute with a previous code",
      watch,
      snapshot: page([{ ...row, short_description: alternate }]),
      expected: value,
    },
  ];
  const browser = await chromium.launch();
  try {
    for (const timezoneId of ["Asia/Seoul", "America/New_York"]) {
      const tab = await browser.newPage({
        offline: true,
        serviceWorkers: "block",
        timezoneId,
      });
      const issues = [];
      tab.on("request", (request) => issues.push(request.url()));
      tab.on("pageerror", (err) => issues.push(err.message));
      await tab.addScriptTag({ path: reader });
      const actual = await tab.evaluate(
        (inputs) =>
          inputs.map(([watch, snapshot]) =>
            globalThis.offerWatchCandidate(watch, snapshot),
          ),
        examples.map(({ watch, snapshot }) => [watch, snapshot]),
      );
      for (let i = 0; i < examples.length; i++)
        assert.deepEqual(actual[i], examples[i].expected, examples[i].name);
      assert.equal(
        await tab.evaluate(
          () => !window.__bad && document.body.childNodes.length === 0,
        ),
        true,
      );
      assert.deepEqual(issues, []);
      await tab.close();
    }
    console.log(
      JSON.stringify({
        chromium: browser.version(),
        timezones: 2,
        projectedBurstReads: burst.length,
        acceptedBurstCandidates: burst.filter((c) => c.expected).length,
        incompleteBurstPages: burst.filter(
          (c) => c.snapshot.rows.length !== c.snapshot.total,
        ).length,
        publicResponses: observed.length,
        markupRecognized: shape.length,
        atRead: observed.filter((c) => c.expected).length,
        lateSuppressed: observed.filter((c) => !c.expected).length,
        completeHundred: large.length,
        rejections: guards.length,
        requests: 0,
      }),
    );
  } finally {
    await browser.close();
  }
}
main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
