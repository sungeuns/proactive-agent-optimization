// Follow up on extraction loss in long descriptions. Never attempts a cart.
"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { shopSession, digest } = require("./markup-live-browser.cjs");
const { withReader, prepare } = require("./markup-channel-browser.cjs");

async function listings(ask) {
  const offers = [];
  for (const shipping of [4000, 2500]) {
    await ask({ op: "set", unit: 97500, shipping, fee: 0 });
    const data = await ask({ op: "page" });
    assert.equal(data.shipping, shipping);
    offers.push(data);
  }
  const counts = await ask({ op: "stop" });
  assert.deepEqual(counts, { orders: 0, cartCount: 0 });
  return { offers, counts };
}

async function main() {
  const plan_sha256 = digest(
    readFileSync(
      path.resolve(__dirname, "../research/markup-depth-plan.ko.md"),
    ),
  );
  const { offers, counts } = await shopSession(listings);
  let seq = 0;
  const { openclaw, rows } = await withReader(async (extract) => {
    const rows = [];
    for (const length of [1, 2, 4, 8, 16, 32, 64, 80, 128, 512]) {
      for (const placement of ["summary", "lead", "tail"]) {
        for (const offer of offers) {
          const { pages, sentence } = prepare(
            offer,
            placement === "summary" ? "long" : placement,
            false,
            length,
          );
          for (const mode of ["markdown", "text"]) {
            const arms = {};
            for (const [k, html] of Object.entries(pages)) {
              assert.equal(html.split(sentence).length, 2);
              const own = "?sample=" + String(seq++).padStart(6, "0");
              const { text, ...meta } = await extract({ html, mode });
              arms[k] = {
                ...meta,
                input: Buffer.byteLength(html),
                sha256: digest(text),
                bytes: Buffer.byteLength(text),
                normalized: digest(text.replaceAll(own, "?sample=sample")),
                standalone: text
                  .split(/\r\n?|\n/)
                  .some((s) => s.trim().replace(/\s+/g, " ") === sentence),
                quotes: text.replace(/\s+/g, " ").split(sentence).length - 1,
                ld: text.includes("shippingRate"),
              };
            }
            rows.push({
              length,
              placement,
              shipping: offer.shipping,
              mode,
              arms,
            });
          }
        }
      }
    }
    return { rows };
  }, 360);
  console.log(JSON.stringify({ plan_sha256, ...openclaw, ...counts, rows }));
}
if (require.main === module)
  main().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
