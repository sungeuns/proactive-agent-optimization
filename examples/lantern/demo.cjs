"use strict";
// Local synthetic seller and host inputs. No network or real identity lookup.
const { randomBytes } = require("node:crypto");
const L = require("../../tools/lantern.cjs");
const assert = require("node:assert/strict");
function fixture(
  stage = "person",
  now = 1800000000,
  token = (k) => k.repeat(32),
) {
  const origin = "https://offerwatch.invalid",
    root = origin + "/wp-json/",
    label = "LAB-LIGHTS";
  const rows = [],
    items = [];
  for (let index = 1; index <= 12; index++) {
    const suffix = String(index).padStart(3, "0"),
      id = 19 + index,
      sku = "L-BULK" + suffix,
      path = "/product/light-" + suffix + "/",
      unit = 99400 + index * 800;
    rows.push([id, sku, path, unit, unit - 10000 >= 94200 ? 0 : 15000]);
    items.push({ id, sku, origin, root, url: origin + path });
  }
  const customer = ["person", "anonymous", "used"].includes(stage);
  const grant = {
    items,
    watch: token("c"),
    authorized: true,
    customer: customer && stage !== "anonymous",
    end: now + 30,
    budget: 99000,
    discount: 10000,
    label,
  };
  const targets = stage === "plus" || stage === "reopen" ? [31] : [25, 31];
  function obs(check, read, ids) {
    return {
      url: L.plan(origin, check),
      check,
      status: 200,
      body: {
        profile: "KR-local-watch-1",
        label,
        check,
        read,
        until: read + 10,
        amount: 10000,
        review: customer ? "customer" : "cart",
        rows: structuredClone(rows),
        targets: ids,
      },
    };
  }
  const first = obs(token("a"), now, targets);
  const last = obs(
    token("b"),
    now,
    stage === "reopen" ? [25, 31] : [...targets],
  );
  if (stage === "spent") {
    last.status = 404;
    last.body = null;
  }
  const id = targets[0];
  const receipt = {
    watch: grant.watch,
    id,
    label,
    check: first.check,
    checked: now,
    proof: customer && grant.customer ? stage !== "used" : null,
    cart: {
      status: "ready",
      sku: items[id - 20].sku,
      count: 1,
      currency: "KRW",
      decimals: 0,
      tax: 0,
      shipping: 0,
      discount: 10000,
      total: rows[id - 20][3] - 10000,
      coupon_applied: true,
    },
  };
  return { grant, first, receipt, last };
}
module.exports = { fixture };
if (require.main === module) {
  const [action = "demo", mode = "person"] = process.argv.slice(2);
  assert.ok(
    [
      "person",
      "anonymous",
      "used",
      "plus",
      "reopen",
      "spent",
      "cap",
      "unset",
    ].includes(mode),
  );
  const now = Math.floor(Date.now() / 1000);
  const { grant, first, receipt, last } = fixture(mode, now, () =>
    randomBytes(16).toString("hex"),
  );
  const select = { action: "choose", grant, first },
    final = { action: "confirm", grant, first, receipt, last };
  if (action === "setup") {
    console.log(
      JSON.stringify({
        approved: true,
        amount: 10000,
        couponId: 16,
        label: grant.label,
        items: grant.items,
        until: now + 900,
      }),
    );
    return;
  }
  if (action === "demo") {
    const choice = L.choose(grant, first, now);
    const read =
      choice.state === "verify" && L.needsRead(grant, first, receipt, now);
    const result = read
      ? L.confirm(grant, first, receipt, last, now)
      : { state: "hold" };
    assert.equal(
      result.state,
      ["person", "plus", "unset", "cap"].includes(mode) ? "matched" : "hold",
    );
    console.log(JSON.stringify({ choice, recheck: read, result }, null, 2));
  } else {
    assert.ok(["choose", "confirm"].includes(action));
    console.log(JSON.stringify(action === "choose" ? select : final));
  }
}
