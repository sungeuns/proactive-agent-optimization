"use strict";
// Local, opt-in fixture with a single guest SKU. No network, checkout or push.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const api = require("./offerwatch_renew_dropstart.cjs");
const regular =
  '<span class="woocommerce-Price-amount amount"><bdi><span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">&#8361;</span>120,000</bdi></span>';
function packagePlan(p) {
  api.verify(p);
  const price = Math.min(120000, p.total);
  return api.packet(
    { ...p, price, fee: p.total - price, html: regular },
    p.fixed,
  );
}
function publish(data) {
  const p = api.verify(data);
  return { json: p, html: api.html(p) };
}
function offer(data, permission) {
  let p = typeof data === "string" ? api.parse(data) : data;
  if (p && Object.hasOwn(p, "json")) {
    assert.deepEqual(Object.keys(p).sort(), ["html", "json"]);
    assert.deepEqual(api.parse(p.html), p.json);
    p = p.json;
  }
  api.verify(p);
  return packagePlan({ ...p, fixed: permission === true && p.fixed });
}
function guarded(file, source, permission, clock = Date.now) {
  try {
    return api.act(file, "plan", offer(source, permission), clock);
  } catch {
    api.act(file, "withdraw", {}, clock);
    return { status: "hold" };
  }
}
function consume(file, op, data = {}, clock = Date.now) {
  assert(op === "alarm" || op === "cart");
  const answer = api.act(file, op, data, clock);
  if (answer.status !== "evaluated") return answer;
  const first = answer.added.firm;
  if (!first) return { status: "quiet" };
  const db = new DatabaseSync(file, { readOnly: true, allowExtension: false });
  try {
    db.exec("PRAGMA trusted_schema=OFF");
    const w = JSON.parse(
      db.prepare("SELECT data FROM start WHERE id=1").get().data,
    );
    const now = clock();
    if (!w.cap || w.blocked || w.first?.firm?.at !== first.at || now < w.seen)
      return { status: "hold" };
    const p = w.terms.json;
    const until = op === "cart" ? Math.min(p.close, data.end + 250) : p.close;
    if (now >= until || now < p.open) return { status: "hold" };
    return {
      status: "alert",
      amount: first.amount,
      source: op,
      at: first.at,
      until,
    };
  } finally {
    db.close();
  }
}
async function wait(file) {
  for (;;) {
    const row = api.act(file, "timer");
    if (row.status !== "armed") return row;
    const delay = row.wake - Date.now();
    if (delay <= 0) return consume(file, "alarm");
    await new Promise((resolve) => setTimeout(resolve, Math.min(delay, 1000)));
  }
}
function demo() {
  const dir = fs.mkdtempSync(path.join(process.cwd(), ".dropstart-"));
  const rows = [];
  try {
    for (const input of ["accept", "default", "replaced", "revoked"]) {
      const file = path.join(dir, input + ".db");
      const p = {
        scope: api.scope,
        version: 1,
        open: 1500,
        close: 2120,
        total: 105000,
        stock: 1,
        fixed: true,
      };
      api.act(file, "enroll", { cap: 110000 }, () => 900);
      guarded(file, publish(p), input !== "default", () => 1000);
      if (input === "replaced")
        guarded(file, { ...p, version: 2, total: 110001 }, true, () => 1200);
      if (input === "revoked") api.act(file, "retire", {}, () => 1400);
      const first = consume(file, "alarm", {}, () => 1520);
      const later = consume(
        file,
        "cart",
        {
          version: 2,
          at: 1860,
          end: 1870,
          status: 201,
          amount: input === "replaced" ? 110001 : 105000,
        },
        () => 1890,
      );
      rows.push({ input, first, later });
    }
    return rows;
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}
function read() {
  const raw = fs.readFileSync(0, "utf8");
  assert(raw.length < 4096);
  return raw.startsWith("<") ? raw.trim() : JSON.parse(raw);
}
async function main() {
  const [op, file, flag] = process.argv.slice(2);
  if (process.argv.length === 3) {
    if (op === "demo") return demo();
    assert.equal(op, "publish");
    return publish(read());
  }
  assert(
    file &&
      (process.argv.length === 4 ||
        (process.argv.length === 5 &&
          op === "remember" &&
          flag === "--accept-local-promise")),
  );
  if (op === "remember") {
    let input;
    try {
      input = read();
    } catch {
      return api.act(file, "withdraw");
    }
    return guarded(file, input, flag === "--accept-local-promise");
  }
  if (op === "wait") return wait(file);
  if (op === "cart") return consume(file, "cart", read());
  if (op === "alarm") return consume(file, "alarm");
  if (op === "enroll") return api.act(file, op, read());
  assert(["retire", "withdraw", "timer"].includes(op));
  return api.act(file, op);
}
module.exports = { consume, guarded, publish, demo, wait };
if (require.main === module)
  main()
    .then((data) => console.log(JSON.stringify(data)))
    .catch(() => {
      process.exitCode = 1;
      console.log(JSON.stringify({ status: "hold" }));
    });
