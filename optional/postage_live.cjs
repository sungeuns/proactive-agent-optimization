"use strict";

// One fixed synthetic shop. Check the ordinary price fragments without any
// shipping policy, then repeat with identical terms in prose and in a TSV.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { performance } = require("node:perf_hooks");
const { start } = require("../tools/twin_agent.cjs");
const { products, html } = require("./patience_rank.cjs");
const { pixels } = require("./windowcap_check.cjs");
const source = path.resolve(__dirname, "../results/measured/postage-store.json");
const file = path.resolve(__dirname, "../results/postage-live.json");
const pin = "b460645a8fb681885119b1d67095a4a4279d062980c64d1bdc988378fee8dc98";
const scope = { store: "isolated", currency: "KRW", country: "KR" };
const policies = ["priceHtml", "priceTsv", "termsHtml", "termsTsv", "oldRate", "missing"];
const permutations = ["123", "132", "213", "231", "312", "321"].map((x) => [...x].map(Number));
const money = (n) => n.toLocaleString("en-US");
const label = (id, total) => id + "   " + money(total) + " KRW";
const palette = [
  "",
  ...[10, 11, 12].flatMap((id) => [98000, 99000, 99500, 100000].map((n) => label(id, n))),
];
const blank = () => Array(120).fill("");
const bytes = (s) => Buffer.byteLength(s);
const digest = (x) => createHash("sha256").update(x).digest("hex");
const heading = "id\tprice\tavailability";
const delivery = "\tshipping\tfree_shipping_threshold";
function policiesFor(s) {
  assert.equal(s.zones.length, 1);
  assert.deepEqual(s.locations, [{ code: "KR", type: "country" }]);
  const methods = new Map(s.methods.filter((m) => m.enabled).map((m) => [m.method_id, m.settings]));
  assert.equal(methods.size, 2);
  const f = methods.get("flat_rate"),
    free = methods.get("free_shipping");
  assert.equal(f.tax_status.value, "none");
  assert.equal(f.type.value, "class");
  assert.equal(free.requires.value, "min_amount");
  assert.equal(s.hide.value, "yes");
  const won = (raw) => {
    assert.match(raw, /^(0|[1-9]\d{0,9})$/);
    return Number(raw);
  };
  return s.products.map((p) => {
    const id = p.shipping_class_id;
    const fee = won(f.cost.value) + won(f[id ? "class_cost_" + id : "no_class_cost"].value);
    const threshold = won(free.min_amount.value);
    return { sku: p.sku, price: won(p.price), threshold, fee };
  });
}
function publish(snapshot) {
  const conditions = policiesFor(snapshot.local.settings);
  const table = [heading],
    combined = [heading + delivery],
    prose = [];
  const plain = snapshot.html.join("\n");
  for (const [i, [, sku, price]] of snapshot.api.entries()) {
    const c = conditions[i];
    assert.deepEqual([sku, price], [c.sku, c.price]);
    const product = sku + "\t" + price + " KRW\tin_stock";
    table.push(product);
    combined.push(product + "\tKR:::" + c.fee + " KRW\tKR:" + c.threshold + " KRW");
    prose.push(
      snapshot.html[i].replace(
        "</article>",
        "<p>전국 배송비 " + money(c.fee) + "원, " + money(c.threshold) + "원 이상 무료</p></article>",
      ),
    );
  }
  return { plain, table: table.join("\n"), prose: prose.join("\n"), combined: combined.join("\n") };
}
function parse(text, format) {
  const array = text.split("\n"),
    rows = [],
    terms = [];
  if (format === "html") {
    for (const item of array) {
      const line = /<p>전국 배송비 ([0-9,]+)원, ([0-9,]+)원 이상 무료<\/p>(?=<\/article>$)/;
      const m = line.exec(item);
      const [sku, price] = html(item.replace(line, ""), true);
      rows.push([10 + rows.length, sku, price]);
      if (m) {
        const [fee, min] = m.slice(1).map((v) => Number(v.replaceAll(",", "")));
        terms.push({
          before: rows.length,
          price: String(price),
          minFee: String(price >= min ? 0 : fee),
        });
      }
    }
  } else {
    const first = array.shift();
    assert.ok([heading, heading + delivery].includes(first));
    for (const item of array) {
      const [sku, price, stock] = item.split("\t");
      assert.equal(stock, "in_stock");
      assert.match(price, /^[1-9]\d+ KRW$/);
      rows.push([10 + rows.length, sku, Number(price.split(" ")[0])]);
    }
  }
  // Synthetic constant option and stock fields, same for all paths.
  return { current: products({ api: rows }, "api", true), terms };
}
function register(baseline, prior) {
  const before = products(baseline, "html", false);
  assert.equal(before, products(baseline, "api", false));
  const old = publish(prior);
  const { current } = parse(old.table, "tsv");
  return policies.flatMap((policy) =>
    permutations.map((approved) => {
      const config = {
        ...scope,
        baseline: before,
        registeredAt: 0,
        expiresAt: 100,
        maxAge: 15,
        approved,
        priority: "unseen",
        budget: { ceiling: "100000" },
      };
      const watch = start(config);
      const initial = watch.plan({
        ...scope,
        current,
        observedAt: 1,
        now: 1,
        limit: 1,
        postage: { ...scope, kind: "tsv", confirmed: true, observedAt: 1, text: old.combined },
      });
      assert.deepEqual(initial, []);
      const state = JSON.parse(JSON.stringify(watch.checkpoint()));
      watch.stop();
      return { policy, old, session: start(config, state) };
    }),
  );
}
function select(group, snapshot) {
  const data = publish(snapshot);
  const sizes = {};
  const tasks = group.map((x) => {
    const { policy, old, session } = x;
    const isHtml = policy.endsWith("Html");
    const payload =
      policy === "priceHtml"
        ? data.plain
        : policy === "termsHtml"
          ? data.prose
          : policy === "termsTsv"
            ? data.combined
            : data.table;
    sizes[policy] = bytes(payload);
    const { current, terms } = parse(payload, isHtml ? "html" : "tsv");
    const envelope = { ...scope, observedAt: 2, confirmed: true };
    const input = { ...scope, current, observedAt: 2, now: 2, limit: 1 };
    if (policy === "termsHtml") {
      assert.equal(terms.length, 3);
      input.fees = { ...envelope, rows: terms };
    }
    if (policy === "termsTsv") input.postage = { ...envelope, kind: "tsv", text: payload };
    if (policy === "oldRate") {
      const cached = parse(old.prose, "html");
      assert.equal(cached.current, current);
      input.fees = { ...envelope, rows: cached.terms };
    }
    const [task] = session.plan(input);
    x.task = task;
    x.input = input;
    return task?.before ?? null;
  });
  return { tasks, sizes };
}
function settle(group, carts) {
  const values = blank();
  for (const [i, { session, task, input }] of group.entries()) {
    if (task) {
      const r = carts[task.before - 1];
      const quote = {
        ...scope,
        before: task.before,
        observedAt: 3,
        price: String(r.unit),
        quantity: 1,
        extra: String(r.shipping),
        total: String(r.total),
        available: r.calculated && r.rates.length === 1 && r.rates[0][2],
      };
      if (session.accepts(task, quote, 3)) {
        values[i] = label(r.item, r.total);
        assert.ok(session.remove(task.before));
        assert.equal(session.accepts(task, quote, 3), false);
      }
    }
    assert.deepEqual(session.plan({ ...input, now: 3 }), []);
    session.stop();
  }
  return values;
}

async function lab({
  register: initialize = register,
  select: choose = select,
  settle: confirm = settle,
  palette: colors = palette,
} = {}) {
  const chromium = require("playwright").chromium;
  const browser = await chromium.launch({ headless: true });
  try {
    const ctx = await browser.newContext({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 800, height: 672 },
      deviceScaleFactor: 1,
    });
    let requests = 0;
    await ctx.route("**/*", (route) => {
      requests++;
      return route.abort();
    });
    const page = await ctx.newPage();
    await page.setContent(
      '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><style>body{margin:0;display:grid;grid-template-columns:repeat(5,160px)}div{background:#f3f7fc;color:#163042;text-align:center;white-space:pre;font:14px/28px monospace;height:28px;box-shadow:inset 0 0 0 1px #b8cbdb}</style>' +
        '<div role="status"></div>'.repeat(120),
    );
    await page.evaluate(() => document.fonts.ready.then(() => true));
    async function paint(values) {
      await page.evaluate(
        (values) =>
          new Promise((resolve) => {
            document.querySelectorAll("div").forEach((v, i) => {
              v.textContent = values[i];
            });
            requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
          }),
        values,
      );
    }
    const png = async () => (await page.screenshot({ type: "png" })).toString("base64");
    const emit = (data) => process.stdout.write(JSON.stringify(data) + "\n");
    let baseline, group, ttl;
    for await (const raw of require("node:readline").createInterface({ input: process.stdin })) {
      const x = JSON.parse(raw);
      if (x.op === "open") {
        ({ baseline, ttl } = x);
        await paint(blank().map((_, i) => colors[i % colors.length]));
        emit({ version: browser.version(), calibration: await png() });
      } else if (x.op === "register") {
        await paint(blank());
        group = initialize(baseline, x.prior);
        emit(true);
      } else if (x.op === "plan") {
        emit(choose(group, x.current));
      } else if (x.op === "show") {
        const begin = performance.now();
        const now = () => Math.floor(performance.now() - begin) + x.elapsed;
        async function capture() {
          const start = now(),
            image = await png();
          return { start, image, finish: now() };
        }
        const values = confirm(group, x.carts);
        await paint(now() >= ttl ? blank() : values);
        const first = await capture();
        await new Promise((resolve) => setTimeout(resolve, 510));
        if (now() >= ttl) await paint(blank());
        const second = await capture();
        await paint(blank());
        const cleared = await capture();
        emit({ first, second, cleared });
      } else if (x.op === "finish") {
        emit(requests);
        break;
      } else throw Error("unknown operation");
    }
  } finally {
    await browser.close();
  }
}
if (require.main === module && process.argv[2] === "--lab")
  lab().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });

// Independently decode the captured pixels. Never count an unobserved success.
function decoder(image, colors = palette) {
  const map = new Map();
  for (const [i, token] of pixels(image).entries()) {
    const value = colors[i % colors.length];
    if (map.has(token)) assert.equal(map.get(token), value);
    map.set(token, value);
  }
  assert.equal(map.size, colors.length);
  return (image) =>
    pixels(image).map((token) => {
      assert.ok(map.has(token));
      return map.get(token);
    });
}
function read() {
  const raw = fs.readFileSync(source);
  assert.equal(digest(raw), pin);
  return JSON.parse(raw);
}
function audit(data) {
  assert.equal(data.ttl, 5000);
  assert.equal(Object.keys(data.scenes).length, 8);
  const decode = decoder(data.screen.calibration);
  const tally = Object.fromEntries(
    policies.map((m) => [
      m,
      { attempts: 0, eligible: 0, confirmed: 0, observed: 0, wrong: 0, publicBytes: 0, cartBytes: 0 },
    ]),
  );
  const details = {};
  let sellerBytes = 0;
  let minGap = Infinity,
    maxShown = 0;
  const clear = blank();
  for (const [name, r] of Object.entries(data.scenes)) {
    const group = register(data.baseline, r.prior);
    const decision = select(group, r.now);
    assert.deepEqual(decision, r.decision);
    assert.deepEqual(r.prior.api, r.now.api);
    assert.deepEqual(r.prior.html, r.now.html);
    assert.deepEqual(r.after, r.prior);
    assert.equal(r.restored.length, 3);
    assert.ok(r.restored.every((q) => q.total > 100000));
    const { first, second, cleared } = r.screen;
    const gap = second.start - first.finish;
    assert.ok(gap >= 500);
    minGap = Math.min(minGap, gap);
    assert.ok(
      r.readMs <= r.planMs &&
        r.planMs <= r.cartsMs &&
        r.cartsMs <= first.start &&
        first.start <= first.finish &&
        second.start <= second.finish &&
        second.finish <= cleared.start &&
        cleared.start <= cleared.finish &&
        cleared.finish <= r.paintMs &&
        r.paintMs <= r.closeMs,
    );
    maxShown = Math.max(maxShown, second.finish);
    const once = decode(first.image),
      twice = decode(second.image);
    assert.deepEqual(decode(cleared.image), clear);
    const candidates = settle(group, r.carts);
    const valid = r.carts.map((q, i) => {
      assert.equal(q.item, i + 10);
      assert.equal(q.unit, r.now.api[i][2]);
      assert.equal(q.total, q.shown);
      assert.equal(q.total, q.unit + q.shipping);
      assert.ok(
        q.calculated &&
          q.rates.length === 1 &&
          q.rates[0][1] === q.shipping &&
          q.rates[0][2] === true,
      );
      return q.total <= 100000 ? label(i + 10, q.total) : "";
    });
    sellerBytes += r.now.local.bytes;
    const good = valid.some(Boolean);
    const counts = {};
    for (const [i, { policy }] of group.entries()) {
      const task = decision.tasks[i];
      const right = task ? valid[task - 1] : "";
      assert.equal(candidates[i], right);
      const result = tally[policy];
      result.publicBytes += decision.sizes[policy];
      if (task) {
        result.attempts++;
        result.cartBytes += r.carts[task - 1].bytes;
      }
      if (good) result.eligible++;
      if (right) result.confirmed++;
      const displayed =
        right !== "" &&
        once[i] === right &&
        twice[i] === right &&
        second.finish < data.ttl &&
        r.paintMs < data.ttl;
      if (displayed) result.observed++;
      if ((once[i] && once[i] !== right) || (twice[i] && twice[i] !== right)) result.wrong++;
      counts[policy] = (counts[policy] || 0) + Number(displayed);
    }
    assert.ok(
      once.slice(group.length).every((x) => !x) && twice.slice(group.length).every((x) => !x),
    );
    details[name] = {
      counts,
      readMs: r.readMs,
      cartMs: r.cartsMs - r.planMs,
      secondMs: second.finish,
      clearMs: r.paintMs,
      restoreMs: r.closeMs,
    };
  }
  for (const item of Object.values(tally)) item.totalBytes = item.cartBytes + item.publicBytes;
  return {
    pin,
    ttl: data.ttl,
    version: data.screen.version,
    orders: 6,
    activeCarts: 24,
    restoredCarts: 24,
    sellerBytesPerEightUpdates: sellerBytes,
    minGap,
    maxShown,
    tally,
    details,
  };
}
if (require.main === module && process.argv[2] !== "--lab") {
  const report = audit(read());
  if (process.argv[2] === "--record") fs.writeFileSync(file, JSON.stringify(report, null, 2) + "\n");
  else {
    assert.equal(process.argv.length, 2);
    assert.deepEqual(report, JSON.parse(fs.readFileSync(file)));
  }
  console.table(report.tally);
  console.log(report.minGap, report.maxShown, report.sellerBytesPerEightUpdates);
}
module.exports = { lab, register, select, settle, audit, decoder, read, publish, parse };
