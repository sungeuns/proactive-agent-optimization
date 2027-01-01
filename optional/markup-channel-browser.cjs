// Reuse the measured store, one deadline, persistent browser, real guest carts and inbox.
"use strict";
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const {
  gate,
  gateway,
  runStore,
  shopSession,
  digest,
  limit,
  end,
  presets,
} = require("./markup-live-browser.cjs");
const { parity } = require("./markup-shipping-browser.cjs");
const { runPhase } = require("./markup-channel-agent.cjs");
const arms = ["A", "B", "C"];
const methods = ["css", "line", "markdown", "text"].flatMap((reader) =>
  arms.map((v) => reader + v),
);
const layouts = ["normal", "renamed", "long", "lead"];
const plans = Object.fromEntries(
  layouts.flatMap((key) => [
    [key + "-late", "HHL"],
    [key + "-brief", "HLH"],
  ]),
);
Object.assign(plans, {
  never: "HHH",
  revoke: "HHL",
  expiry: "HHL",
  stale: "HHL",
});
const byArm = (fn, keys = arms) =>
  Object.fromEntries(keys.map((k) => [k, fn(k)]));

async function withReader(use, expected = 210, reader = "openclaw") {
  assert(["openclaw", "hermes"].includes(reader));
  const [moduleName, version] =
    reader === "openclaw"
      ? ["optional.markup_channel_openclaw", "2026.12.12"]
      : [
          "optional.markup_theme_hermes",
          "3158e0779add50282a6fa69e16e4eb2a26a9a623",
        ];
  const worker = spawn("python3", ["-B", "-S", "-m", moduleName], {
    cwd: require("node:path").resolve(__dirname, ".."),
    stdio: ["pipe", "pipe", "inherit"],
  });
  const done = once(worker, "exit");
  const lines = createInterface({ input: worker.stdout, crlfDelay: Infinity })[
    Symbol.asyncIterator
  ]();
  const receive = async () => {
    const line = await lines.next();
    assert(!line.done, reader + " worker ended unexpectedly");
    return JSON.parse(line.value);
  };
  let queue = Promise.resolve();
  const request = (command) => {
    queue = queue.then(async () => {
      if (!worker.stdin.write(JSON.stringify(command) + "\n"))
        await once(worker.stdin, "drain");
      return receive();
    });
    return queue;
  };
  try {
    const hello = await receive();
    assert.deepEqual(hello, { ready: true, version });
    const data = await use(request);
    const { gets, stopped } = await request({ stop: true });
    assert.equal(stopped, true);
    assert.equal(gets, expected);
    worker.stdin.end();
    assert.deepEqual(await done, [0, null]);
    return { ...data, [reader]: { version, gets } };
  } finally {
    worker.stdin.destroy();
    if (worker.exitCode === null && worker.signalCode === null) worker.kill();
    await done;
  }
}

const copy = [
  "책상 위에서 조명 갓을 움직일 공간을 먼저 확인해 주세요. 갓을 아래로 기울이면 책 위에 빛이 모이고, 위로 돌리면 벽을 비춥니다.",
  "받침 아래의 홈에 전선을 끼우고 원하는 방향으로 빼낼 수 있습니다. 벽에 책상을 붙이기 전에 여유 길이를 확인하세요.",
  "받침 뒤쪽 스위치로 밝기를 세 단계로 조절할 수 있습니다. 다시 켜면 직전에 쓰던 밝기로 돌아갑니다.",
  "포장 상자에는 받침과 갓이 따로 들어 있습니다. 부품을 모두 꺼낸 뒤 그림 설명서의 순서에 따라 조립해 주세요.",
];
const description = (length) =>
  Array.from(
    { length },
    (_, i) => "<p>안내 " + (i + 1) + ". " + copy[i % copy.length] + "</p>",
  ).join("\n");
function prepare({ pages, unit, shipping }, layout, stale, length = 80) {
  assert(layouts.includes(layout) || layout === "tail");
  assert(Number.isInteger(length) && length >= 1 && length <= 512);
  assert([96000, 97500].includes(unit));
  assert([2500, 4000].includes(shipping));
  const sentence =
    "LEAD-B 국내 비회원 단품 가격 " +
    unit.toLocaleString("en-US") +
    "원 배송비 " +
    shipping.toLocaleString("en-US") +
    "원";
  const line =
    '<p class="' +
    (layout === "normal" ? "ow-quote" : "ow-detail") +
    '">' +
    sentence +
    "</p>";
  const article = ["long", "lead", "tail"].includes(layout)
    ? "<article><h2>상품 설명</h2>" +
      (layout === "lead" ? line : "") +
      description(length) +
      (layout === "tail" ? line : "") +
      "</article>"
    : "";
  const html = byArm((k) => {
    const source = pages[k];
    assert(!source.includes(sentence) && !source.includes("data-shipping="));
    const forms = [
      ...source.matchAll(/<form\b[^>]*class="[^"]*\bcart\b[^"]*"/g),
    ];
    assert.equal(forms.length, 1);
    const pos = forms[0].index;
    const close = source.indexOf("</form>", pos);
    assert(close > pos && close < source.indexOf("</main>"));
    const cut = close + 7;
    return (
      source.slice(0, pos) +
      (layout === "lead" || layout === "tail" ? "" : line) +
      source.slice(pos, cut) +
      article +
      source.slice(cut)
    );
  });
  const rx = /<script type="application\/ld\+json">([\s\S]*?)<\/script>/g;
  function graph(k) {
    const scripts = [...html[k].matchAll(rx)];
    assert.equal(scripts.length, 1);
    assert(html[k].replace(rx, "") === html.A.replace(rx, ""));
    return JSON.parse(scripts[0][1]);
  }
  const a = graph("A"),
    b = graph("B");
  const [trail, product] = b["@graph"];
  assert.equal(b["@graph"].length, 2);
  assert.equal(trail["@type"], "BreadcrumbList");
  assert.deepEqual(a, { ...b, "@graph": [trail] });
  assert.equal(product["@type"], "Product");
  assert.equal(product.sku, "LEAD-B");
  const [offer] = product.offers;
  assert.equal(offer.price, String(unit));
  assert.equal(offer.priceCurrency, "KRW");
  assert.equal(offer.availability, "https://schema.org/InStock");
  const [detail] = offer.shippingDetails;
  assert.deepEqual(detail, {
    "@type": "OfferShippingDetails",
    shippingDestination: [{ "@type": "DefinedRegion", addressCountry: "KR" }],
  });
  const amount = (value) => ({
    "@type": "MonetaryAmount",
    value,
    currency: "KRW",
  });
  const field = (value) => ',"shippingRate":' + JSON.stringify(amount(value));
  assert(html.C.replace(field(shipping), "") === html.B);
  if (stale) {
    assert.equal(shipping, 2500);
    html.C = html.C.replace(field(shipping), field(4000));
  }
  detail.shippingRate = amount(stale ? 4000 : shipping);
  assert.deepEqual(graph("C"), b);
  return { pages: html, sentence };
}
async function observeText(extract, html, mode, sentence) {
  const { text, ...meta } = await extract({ html, mode });
  return {
    text,
    meta: {
      ...meta,
      sha256: digest(text),
      bytes: Buffer.byteLength(text),
      quotes: text.replace(/\s+/g, " ").split(sentence).length - 1,
      ld: text.includes("shippingRate"),
    },
  };
}
async function phase(
  extract,
  ask,
  observe,
  page,
  { name, step, preset, order },
  study = null,
) {
  const [unit, shipping, fee] = presets[preset];
  const configured = await ask({ op: "set", unit, shipping, fee });
  assert.deepEqual(
    [configured.unit, configured.shipping, configured.fee],
    [unit, shipping, 0],
  );
  const listing = await ask({ op: "page" });
  for (const k of ["unit", "shipping", "version", "allVersion"])
    assert.equal(listing[k], configured[k]);
  const layout = name.includes("-") ? name.split("-")[0] : "renamed";
  const { pages, sentence, notice } = study
    ? await study.publish(listing, name, step, extract)
    : prepare(listing, layout, name === "stale" && step === 2);
  if (study) {
    // The separate summary intentionally has no theme, description or cart form.
    const { D, ...full } = pages;
    assert(await page.evaluate(parity, { pages: full, sentence }));
    assert(
      await page.evaluate(parity, { pages: { notice: D }, sentence: notice }),
    );
  } else assert(await page.evaluate(parity, { pages, sentence }));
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
    hashes: byArm((k) => digest(pages[k]), Object.keys(pages)),
    bytes: byArm((k) => Buffer.byteLength(pages[k]), Object.keys(pages)),
    paired: true,
    sameText: true,
    requested: {},
    extract: {},
  };
  async function read(id) {
    const mode = id.slice(0, -1);
    const html = pages[id.at(-1)];
    if (mode === "css" || mode === "line") return html;
    const { text, meta } = await observeText(
      extract,
      html,
      mode,
      id.endsWith("D") ? notice : sentence,
    );
    out.extract[id] = meta;
    return study && meta.truncated ? "" : text;
  }
  const handle = gate({
    ask,
    out,
    pages: read,
    step,
    methods: study?.methods ?? methods,
    hold: name === "expiry" && step === 2,
  });
  const { base, value } = await observe(handle, (base) =>
    page.evaluate(runPhase, {
      base,
      step,
      order,
      revoked,
      limit,
      end,
      shape: !!study,
      themed: !!study?.themed,
    }),
  );
  assert(Number.isSafeInteger(out.ack));
  assert.deepEqual(
    await page.evaluate(() => JSON.parse(localStorage.getItem("channel"))),
    value.state,
  );
  return { base, record: { ...out, ...value } };
}
async function main() {
  const run = process.argv[2];
  assert(["first", "repeat"].includes(run) && process.argv.length === 3);
  const data = await withReader((extract) =>
    shopSession((ask) =>
      gateway((home, observe) =>
        runStore(run, ask, home, observe, {
          methods,
          plans,
          observePhase: phase.bind(null, extract),
          key: "channel",
          planPath: "research/markup-channel-plan.ko.md",
        }),
      ),
    ),
  );
  console.log(JSON.stringify(data));
}
if (require.main === module)
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
module.exports = { prepare, withReader, phase, observeText };
