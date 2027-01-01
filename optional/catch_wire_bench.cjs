"use strict";

const assert = require("node:assert/strict");
const { hrtime } = require("node:process");
const { parse, step } = require("../docs/catch-reader.js");
const { publish } = require("../docs/catch-seller.js");

const series = "Store";
const warmups = 2;
const samples = 7;

function fixture(products) {
  const skus = Array.from(
    { length: products },
    (_, i) => "SKU" + String(i + 1).padStart(4, "0"),
  );
  const tables = [99_000, 120_000, 99_000].map((amount, i) => [
    i + 1,
    Object.fromEntries(skus.map((sku) => [sku, amount])),
  ]);
  const first = publish({ series, tables: tables.slice(0, 1) });
  const last = publish({ series, tables });
  return {
    products,
    bytes: Buffer.byteLength(first) + Buffer.byteLength(last),
    skus,
    events: [
      ["sync", 1, 1, first],
      ["sync", 3, 3, last],
      ["take", 3, 3],
    ],
  };
}

function measure(events, watches, shared) {
  const start = hrtime.bigint();
  const history = [];
  for (const event of events) {
    const packet =
      shared && event[0] === "sync"
        ? parse(event[3], series, event[2])
        : undefined;
    const prior = history.at(-1);
    history.push(
      watches.map((watch, i) =>
        step(prior ? prior[i].state : null, watch, event, packet),
      ),
    );
  }
  const us = Math.round(Number(hrtime.bigint() - start) / 1_000);
  return { us, history };
}

function benchmark({ products, bytes, skus, events }, count) {
  const watches = skus.slice(0, count).map((sku, i) => ({
    series,
    sku,
    cap: i % 2 === 0 ? 100_000 : 125_000,
    stop: 120,
  }));
  const per_watch_us = [];
  const shared_us = [];
  let reviews;
  for (let round = 0; round < warmups + samples; round++) {
    const sharedFirst = round % 2 === 1;
    const a = measure(events, watches, sharedFirst);
    const b = measure(events, watches, !sharedFirst);
    // Compare every intermediate state and reply outside both timed intervals.
    assert.deepEqual(a.history, b.history);
    reviews = a.history
      .at(-1)
      .filter(({ reply }) => reply.status === "review").length;
    assert.equal(reviews, Math.ceil(count / 2));
    if (round >= warmups) {
      per_watch_us.push(sharedFirst ? b.us : a.us);
      shared_us.push(sharedFirst ? a.us : b.us);
    }
  }
  return { products, watches: count, bytes, reviews, per_watch_us, shared_us };
}

if (require.main === module) {
  const rows = [];
  for (const products of [200, 2000]) {
    const data = fixture(products);
    for (const count of [1, 8, 32, 128]) rows.push(benchmark(data, count));
  }
  process.stdout.write(JSON.stringify({ node: process.version, rows }) + "\n");
}
