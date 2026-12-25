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

function decisions(watch, now, {kind, approved, steps}) {
  check(typeof approved === "boolean" && ["price","restock"].includes(kind) &&
    Array.isArray(steps), "Invalid case");

  const expires = now + watch.ttl;
  let quote = {version:1, total:1000000, stock:kind !== "restock"};
  check(kind !== "price" || quote.total > watch.ceiling, "Price watch would already qualify");
  let active = approved;
  let seen = quote.version;
  const receipts = [];
  const pending = [];

  function dispatch() {
    for (const hint of pending) {
      if (!active || now >= expires || now - hint.at >= 300 || hint.version <= seen) continue;
      // Read the latest revision of the watched SKU. A newer update supersedes the hint.
      if (quote.version < hint.version) continue;
      seen = quote.version;
      if (quote.stock && quote.currency === watch.currency &&
          quote.total <= watch.ceiling && now < quote.validUntil) {
        receipts.push(quote.version);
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

function run({profile, clock, watch, cases}, revisions=false) {
  check(profile === "pao-offer-watch/0.2" && Array.isArray(cases) && cases.length,
    "Expected PAO Offer Watch 0.2 cases");
  const start = Date.parse(clock);
  check(Number.isFinite(start) && start >= 0 && clock.length === 20 &&
    new Date(start).toISOString().replace(".000Z","Z") === clock &&
    Number.isInteger(start / 1000), "Expected a UTC clock in whole seconds");
  check(watch?.merchant === "demo" && watch.sku === "Q" && watch.currency === "KRW" &&
    positive(watch.ceiling) && positive(watch.ttl) && watch.ttl <= 7 * 86400, "Invalid demo watch");
  const counts = new Map();
  for (const item of cases) {
    const id = item.id;
    check(typeof id === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(id) &&
      id !== "." && id !== ".." && !counts.has(id), "Invalid or duplicate case ID");
    const observed=decisions(watch,start / 1000,item);
    counts.set(id,revisions ? observed : observed.length);
  }
  return Object.fromEntries(counts);
}

module.exports = {run};

if (require.main === module) {
  try {
    const args=process.argv.slice(2);
    const revisions=args.at(-1)==="--revisions";
    if(revisions) args.pop();
    check(args.length<=1, "Usage: node examples/decision.cjs [fixture.json|-] [--revisions]");
    const input = args[0] ?? path.join(__dirname,"vectors.json");
    const data = fs.readFileSync(input === "-" ? 0 : input,"utf8");
    const fixture = JSON.parse(data);
    // JSON.parse can round a fractional price to an integer before validation.
    // Ignore quoted strings and check the original number spelling on Node 20+.
    const unquoted = data.replace(/"(?:[^"\\]|\\.)*"/g, '""');
    check(!/[0-9][.eE]/.test(unquoted), "Expected integer JSON numbers");
    console.log(JSON.stringify(run(fixture,revisions)));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
