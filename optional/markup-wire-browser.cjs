"use strict";

// Separate HTTP responses per lane, with stable read-only URLs and rotating
// cart and receipt routes. Prices are configured before opening the batch.
const assert = require("node:assert/strict");
const { randomBytes } = require("node:crypto");
const { gzipSync } = require("node:zlib");
const {
  gateway,
  gate,
  runStore,
  shopSession,
  digest,
  presets,
  limit,
  end,
} = require("./markup-live-browser.cjs");
const { parity } = require("./markup-shipping-browser.cjs");
const { variants } = require("./markup-shape-browser.cjs");
const { runPhase } = require("./markup-channel-agent.cjs");
const { installWire } = require("./markup-wire-agent.cjs");
const { send } = require("./markup-wire-http.cjs");

const methods = ["full", "tag", "link", "fresh", "confirm"];
const plans = {
  late: "HHL",
  unit: "HHP",
  brief: "HLH",
  long: "H".repeat(24) + "P",
  noise: "H".repeat(24) + "P",
  old: "HHL",
  missing: "HHP",
  never: "HHH",
  revoke: "HHL",
  expiry: "HHL",
  restamp: "HHL",
  just: "HHL",
  phantom: "HHL",
  wrong: "HHL",
  unsafe: "HHL",
  future: "HHL",
};
function compact(name, step, listing) {
  let { unit, shipping } = listing;
  let asOf = step * 60,
    sku = "LEAD-B";
  if (step === 2) {
    if (name === "missing") return { status: 404, body: "missing" };
    if (["old", "restamp", "just", "future"].includes(name)) {
      [unit, shipping] = presets.H;
      asOf = { old: 60, restamp: 120, just: 61, future: 121 }[name];
    }
    if (name === "wrong") sku = "OTHER";
  }
  if (name === "phantom" && step === 1) [unit, shipping] = presets.L;
  return { status: 200, body: JSON.stringify({ sku, unit, shipping, asOf }) };
}
function publication(listing, link, step, noise) {
  const { pages, sentence } = variants(listing, "p37-late", 0, 37);
  const url = link ?? "https://example.invalid/not-local.json";
  const marker =
    '<link rel="describedby" type="application/json" href="' + url + '">';
  assert.equal(pages.F.split("</head>").length, 2);
  const body =
    pages.F.replace("</head>", marker + "</head>") +
    (noise ? "<!-- revision " + step + " -->" : "");
  return { body, sentence };
}
async function experiment(run, study = null) {
  assert(["first", "repeat"].includes(run));
  const lanes = study?.methods ?? methods;
  let link, products;
  async function phase(ask, observe, page, { step, name, preset, order }) {
    if (step === 0) {
      link =
        name === "unsafe"
          ? null
          : "notice-" + randomBytes(8).toString("hex") + ".json";
      products = new Map();
    }
    const [unit, shipping, fee] = presets[preset];
    const configured = await ask({ op: "set", unit, shipping, fee });
    assert.deepEqual(
      [configured.unit, configured.shipping, configured.fee],
      [unit, shipping, 0],
    );
    // Hold the rendered response fixed until this price changes, giving
    // conditional GET a genuinely stable document, even across restarts.
    if (!products.has(preset)) {
      const listing = await ask({ op: "page" });
      for (const k of ["unit", "shipping", "version", "allVersion"])
        assert.equal(listing[k], configured[k]);
      products.set(preset, listing);
    }
    const listing = products.get(
      study?.productCode(name, step, preset) ?? preset,
    );
    const { body, sentence } = publication(
      listing,
      link,
      step,
      name === "noise",
    );
    assert(await page.evaluate(parity, { pages: { full: body }, sentence }));
    await page.evaluate(installWire, study?.methods ?? null);
    const {
      first,
      carts: [probe],
    } = await ask({ op: "cart", n: 1 });
    assert.deepEqual(probe, {
      sku: "LEAD-B",
      unit,
      shipping,
      fee,
      total: unit + shipping,
    });
    const revoked = name === "revoke" && step === 2;
    const out = {
      order,
      revoked,
      first,
      probe,
      link,
      product: {
        sha: digest(body),
        raw: Buffer.byteLength(body),
        zip: gzipSync(body).length,
      },
      requested: {},
      requests: {},
    };
    const handle = gate({
      ask,
      out,
      step,
      methods: lanes,
      hold: name === "expiry" && step === 2,
      pages: () => assert.fail("Wrong product route"),
    });
    if (study) {
      out.queries = {};
      handle.serve = study.reader({
        ask,
        handle,
        out,
        body,
        listing,
        name,
        step,
      });
    } else {
      const notice = compact(name, step, listing);
      handle.serve = ({ req, res, route }) => {
        assert(!revoked);
        const at = handle.elapsed();
        const parts = route.split("/");
        const [_, id, leaf] = parts;
        assert(
          parts.length === 3 &&
            methods.includes(id) &&
            (leaf === "product" || leaf === link),
        );
        const product = leaf === "product";
        const kind = product ? "product" : "notice";
        out.requested[id] ??= at;
        const history = (out.requests[id] ??= []);
        assert(
          history.length === 0 ||
            (history.length === 1 && history[0].kind === "notice" && product),
        );
        const measurement = send(
          { req, res },
          product ? 200 : notice.status,
          kind,
          product ? body : notice.body,
          id === "tag",
        );
        history.push({ kind, ...measurement });
      };
    }
    const { base, value } = await observe(handle, (base) =>
      page.evaluate(runPhase, {
        base,
        step,
        order,
        revoked,
        limit,
        end,
        wire: true,
      }),
    );
    assert(Number.isSafeInteger(out.ack));
    assert.deepEqual(
      await page.evaluate(() => JSON.parse(localStorage.getItem("wire"))),
      value.state,
    );
    return { base, record: { ...out, ...value } };
  }
  return shopSession((ask) =>
    gateway(
      (home, observe) =>
        runStore(run, ask, home, observe, {
          methods: lanes,
          plans: study?.plans ?? plans,
          observePhase: phase,
          planPath: study?.planPath ?? "research/markup-wire-plan.ko.md",
          key: "wire",
        }),
      { measureRequests: !!study },
    ),
  );
}
if (require.main === module) {
  assert.equal(process.argv.length, 3);
  experiment(process.argv[2])
    .then((result) => console.log(JSON.stringify(result)))
    .catch((err) => {
      console.error(err);
      process.exitCode = 1;
    });
}
module.exports = { compact, publication, plans, methods, experiment };
