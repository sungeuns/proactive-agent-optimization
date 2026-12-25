"use strict";
// Offline PAO 0.2 teaching runner. Each case starts with a new in-memory watch.
// The fixture models trusted changes. This example has no network or device sender.
const fs = require("node:fs");
const path = require("node:path");

function check(ok, reason) {
  if (!ok) throw new TypeError(reason);
}
const positive = value => Number.isSafeInteger(value) && value > 0;
const updates = new Set(["price","restock","queue","expired","usd","sibling","sold"]);

function count(watch, now, {kind, approved, steps}) {
  check(typeof approved === "boolean" && ["price","restock"].includes(kind) &&
    Array.isArray(steps), "Invalid case");

  const expires = now + watch.ttl;
  let quote = {version:1, total:1000000, stock:kind !== "restock"};
  let active = approved && (kind === "price" ? quote.total > watch.ceiling : !quote.stock);
  let seen = quote.version;
  let receipts = 0;
  const pending = [];

  function dispatch() {
    for (const hint of pending) {
      if (!active || now >= expires || now - hint.at >= 300 || hint.version <= seen) continue;
      // Read the latest revision of the watched SKU. A newer update supersedes the hint.
      if (quote.version < hint.version) continue;
      seen = quote.version;
      if (quote.stock && quote.currency === watch.currency &&
          quote.total <= watch.ceiling && now < quote.validUntil) {
        receipts++;
        active = false;
      }
    }
    pending.length = 0;
  }

  for (const [index,step] of steps.entries()) {
    check(Array.isArray(step), "Invalid step");
    const [action,value] = step;
    if (action === "advance") {
      check(step.length === 2 && Number.isSafeInteger(value) && value >= 0 &&
        Number.isSafeInteger(now + value + 600), "Invalid clock advance");
      now += value;
    } else if (action === "revoke" || action === "flush") {
      check(step.length === 1, "Unexpected step argument");
      if (action === "revoke") active = false;
      else dispatch();
    } else {
      check(updates.has(action) && step.length === 2 && positive(value), "Invalid offer update");
      const sku = action === "sibling" ? "S" : watch.sku;
      if (sku === watch.sku) {
        quote = {
          version:index + 2, total:value, stock:action !== "sold",
          currency:action === "usd" ? "USD" : watch.currency,
          validUntil:now + (action === "expired" ? 0 : 600)
        };
        if (active && now < expires) pending.push({version:quote.version, at:now});
      }
      if (action !== "queue") dispatch();
    }
  }
  dispatch();
  return receipts;
}

function run({profile, clock, watch, cases}) {
  check(profile === "pao-offer-watch/0.2" && Array.isArray(cases) && cases.length,
    "Expected PAO Offer Watch 0.2 cases");
  const start = Date.parse(clock);
  check(Number.isFinite(start) && new Date(start).toISOString().replace(".000Z","Z") === clock &&
    Number.isInteger(start / 1000), "Expected a UTC clock in whole seconds");
  check(watch?.merchant === "demo" && watch.sku === "Q" && watch.currency === "KRW" &&
    positive(watch.ceiling) && positive(watch.ttl) && watch.ttl <= 7 * 86400, "Invalid demo watch");
  const counts = new Map();
  for (const item of cases) {
    const id = item.id;
    check(typeof id === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(id) &&
      id !== "." && id !== ".." && !counts.has(id), "Invalid or duplicate case ID");
    counts.set(id,count(watch,start / 1000,item));
  }
  return Object.fromEntries(counts);
}

module.exports = {run};

if (require.main === module) {
  try {
    check(process.argv.length <= 3, "Usage: node examples/decision.cjs [fixture.json|-]");
    const input = process.argv[2] ?? path.join(__dirname,"vectors.json");
    const data = fs.readFileSync(input === "-" ? 0 : input,"utf8");
    console.log(JSON.stringify(run(JSON.parse(data))));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
