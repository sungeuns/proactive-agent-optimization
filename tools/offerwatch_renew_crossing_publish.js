"use strict";
// Offline example for pre-approved public catalog and cart checks. No order API.
const codec = require("./offerwatch_renew_crossing.js");

const PRICES =
  "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms";
const RECEIPTS =
  "shop,sku,zone,revision,quantity,currency,status,total_krw,checked_ms,terms";
const LIMIT = 262144;

function must(ok) {
  if (!ok) throw Error("hold");
}
function integer(cell) {
  must(/^(0|[1-9][0-9]{0,15})$/.test(cell));
  const value = Number(cell);
  must(Number.isSafeInteger(value));
  return value;
}
function rows(text, header, max) {
  must(text.endsWith("\n") && !/[^\x21-\x7e\n]/.test(text));
  const [first, ...lines] = text.slice(0, -1).split("\n");
  must(first === header && lines.length > 0 && lines.length <= max);
  const width = header.split(",").length;
  return lines.map((line) => {
    const cells = line.split(",");
    must(cells.length === width);
    return cells;
  });
}

function publish(pricesCsv, receiptsCsv, scope) {
  must(
    typeof pricesCsv === "string" &&
      typeof receiptsCsv === "string" &&
      pricesCsv.length + receiptsCsv.length <= LIMIT,
  );
  must(
    scope &&
      Object.keys(scope).sort().join(",") ===
        "issued,now,revision,shop,until,zone",
  );
  const { shop, zone, revision, issued, until, now } = scope;
  must(
    typeof shop === "string" &&
      typeof zone === "string" &&
      [revision, issued, until, now].every(Number.isSafeInteger),
  );
  const table = [["OfferWatch1", shop, zone, revision, issued, until]];
  for (const [store, sku, area, version, ...fields] of rows(
    pricesCsv,
    PRICES,
    256,
  )) {
    const rev = integer(version);
    must(
      store === shop &&
        area === zone &&
        (rev === revision || rev === revision - 1),
    );
    const price = fields.map(integer);
    must(price[0] >= issued - 30000);
    table.push(["P", sku, rev, ...price]);
  }
  for (const [
    store,
    sku,
    area,
    version,
    quantity,
    currency,
    status,
    total,
    checked,
    terms,
  ] of rows(receiptsCsv, RECEIPTS, 128)) {
    must(
      store === shop &&
        area === zone &&
        integer(version) === revision &&
        quantity === "1" &&
        currency === "KRW" &&
        terms === "public",
    );
    // Keep refusals and disagreements. Never infer a successful check from a price.
    table.push(["Q", sku, integer(status), integer(total), integer(checked)]);
  }
  const text = JSON.stringify(table);
  codec.parse(text, false, { shop, zone }, now);
  return text;
}

async function convert(args, stream) {
  must(
    Array.isArray(args) &&
      args.length === 6 &&
      args.every((x) => typeof x === "string"),
  );
  const [shop, zone, ...values] = args;
  const [revision, issued, until, now] = values.map(integer);
  const chunks = [];
  let size = 0;
  for await (const chunk of stream) {
    must(Buffer.isBuffer(chunk));
    size += chunk.length;
    must(size <= LIMIT);
    chunks.push(chunk);
  }
  const input = Buffer.concat(chunks).toString("utf8");
  const cut = input.indexOf("\n" + RECEIPTS + "\n") + 1;
  must(cut > 0);
  return publish(input.slice(0, cut), input.slice(cut), {
    shop,
    zone,
    revision,
    issued,
    until,
    now,
  });
}

module.exports = { publish, convert };
if (require.main === module) {
  convert(process.argv.slice(2), process.stdin)
    .then((text) => process.stdout.write(text))
    .catch(() => {
      process.stderr.write("hold\n");
      process.exitCode = 1;
    });
}
