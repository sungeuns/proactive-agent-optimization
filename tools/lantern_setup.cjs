"use strict";
// Print only a fixed-format local wp-config fragment. No file or network writes.
const B = require("./bookmark.cjs");
function ensure(value) {
  if (!value) throw Error("Unsupported merchant settings");
}
function build(raw, now = Math.floor(Date.now() / 1000)) {
  const p = B.parse(raw);
  ensure(
    Object.keys(p).sort().join(",") ===
      "amount,approved,couponId,items,label,until",
  );
  ensure(
    p.approved === true &&
      Number.isSafeInteger(now) &&
      now > 0 &&
      Number.isSafeInteger(p.until) &&
      now < p.until &&
      p.until <= now + 86400,
  );
  ensure(
    typeof p.label === "string" && /^[A-Z][A-Z0-9_-]{2,31}$/.test(p.label),
  );
  ensure(
    Number.isSafeInteger(p.couponId) && p.couponId > 0 && p.couponId < 1e12,
  );
  ensure(
    Number.isSafeInteger(p.amount) && p.amount > 0 && p.amount <= 999999999,
  );
  ensure(
    B.plan(p.items) &&
      p.items.every(
        (x) => x.root === x.origin + "/wp-json/" && x.id !== p.couponId,
      ),
  );
  const approved = p.items.map(({ id, sku }) => {
    ensure(/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/.test(sku));
    return "        " + id + " => '" + sku + "',";
  });
  return [
    "define( 'OFFERWATCH_LANTERN', [",
    "    'profile' => 'KR-local-watch-1', 'approved' => true,",
    "    'until' => " + p.until + ", 'coupon_id' => " + p.couponId + ",",
    "    'amount' => " + p.amount + ", 'label' => '" + p.label + "',",
    "    'items' => [",
    ...approved,
    "    ],",
    "] );",
  ].join("\n");
}
module.exports = { build };
if (require.main === module)
  (async () => {
    try {
      const chunks = [];
      let size = 0;
      for await (const c of process.stdin) {
        ensure((size += c.length) <= 2000000);
        chunks.push(c);
      }
      console.log(
        build(
          new TextDecoder("utf-8", { fatal: true }).decode(
            Buffer.concat(chunks),
          ),
        ),
      );
    } catch {
      process.stderr.write(
        "Review local approval, fixed deadline, coupon ID and product identities.\n",
      );
      process.exitCode = 1;
    }
  })();
