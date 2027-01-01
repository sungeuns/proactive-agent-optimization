"use strict";

// Inspect a trusted, already extracted publication. This checks consistency,
// not the identity of the publisher. No network, checkout or notifications.
const fs = require("node:fs");
const { resolve, join } = require("node:path");
const { inflateRawSync } = require("node:zlib");
const A = require("./aisle.js");
const agent = require("./aisle_agent.cjs");

const limit = 16 * 1024 * 1024;
const check = (ok) => {
  if (!ok) throw Error("폴더, 회차 또는 가격 파일을 확인하세요.");
};
const stat = (path) => fs.lstatSync(path, { bigint: true });
const same = (a, b) => ["dev", "ino", "size", "mtimeNs", "ctimeNs"].every((key) => a[key] === b[key]);

function read(path, max, records) {
  const before = stat(path);
  check(before.isFile() && before.nlink === 1n && before.size > 0 && before.size <= max);
  const { O_RDONLY, O_NOFOLLOW, O_NONBLOCK } = fs.constants;
  const fd = fs.openSync(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  try {
    check(same(before, fs.fstatSync(fd, { bigint: true })));
    const buffer = Buffer.alloc(Number(before.size));
    let done = 0;
    while (done < buffer.length) {
      const count = fs.readSync(fd, buffer, done, buffer.length - done, null);
      check(count > 0);
      done += count;
    }
    check(same(before, fs.fstatSync(fd, { bigint: true })));
    records.set(path, before);
    return buffer;
  } finally {
    fs.closeSync(fd);
  }
}

function exact(obj, keys) {
  check(obj && Object.keys(obj).length === keys.length && keys.every((k) => Object.hasOwn(obj, k)));
}
function catalog(buffer) {
  const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(buffer);
  const spec = JSON.parse(text);
  exact(spec, ["v", "scope", "step", "observedAt", "validUntil", "parts"]);
  exact(spec.scope, ["store", "country", "currency", "edition"]);
  // All legal keys and values are plain ASCII without whitespace. This also
  // rejects duplicate keys (including different spellings of the same key).
  check(JSON.stringify(spec) === text.replace(/[ \t\r\n]/g, ""));
  check(spec.v === 1 && spec.step === spec.observedAt);
  A.name(spec.parts, 0);
  return spec;
}
function fresh({ observedAt, validUntil }) {
  const now = Math.floor(Date.now() / 1000);
  check(Number.isSafeInteger(observedAt) && observedAt >= 0 && observedAt <= now);
  check(Number.isSafeInteger(validUntil) && now < validUntil);
}

function inspect(folder, items = []) {
  check(typeof folder === "string" && folder.length && Array.isArray(items));
  const root = resolve(folder);
  const directory = stat(root);
  check(directory.isDirectory() && fs.realpathSync.native(root) === root);
  const records = new Map([[root, directory]]);
  const spec = catalog(read(join(root, "catalog.json"), 4096, records));
  fresh(spec);
  const selected = items.length > 0;
  const names = Array.from({ length: spec.parts }, (_, i) => A.name(spec.parts, i));
  const allowed = new Set(["catalog.json", ...names]);
  const requested = new Set(selected ? agent.files(spec, items, true) : names);
  for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
    check(allowed.has(entry.name) && entry.isFile());
  }

  const replies = new Map();
  const prices = new Map();
  const codes = new Set();
  let remaining = limit,
    compressed = limit;
  for (const [index, name] of names.entries()) {
    if (!requested.has(name)) continue;
    const body = read(join(root, name), compressed, records);
    compressed -= body.length;
    // The exporter emits one gzip member without optional header fields.
    // Check the exact deflate boundary, even for trailing NULs/empty members.
    // agent.unpack below independently verifies gzip framing and CRC.
    check(body.length > 18 && body[3] === 0 && remaining > 0);
    const { buffer, engine } = inflateRawSync(body.subarray(10), {
      maxOutputLength: remaining,
      info: true,
    });
    check(engine.bytesWritten + 18 === body.length);
    remaining -= buffer.length;
    const rows = A.piece(spec, index, buffer.toString("utf8"));
    check(prices.size + rows.length <= 50000);
    for (const [sku, price] of rows) {
      check(!codes.has(sku.toLowerCase()));
      codes.add(sku.toLowerCase());
      prices.set(sku, price);
    }
    replies.set(name, body);
  }
  const unique = selected ? [...new Set(items)] : [...prices.keys()];
  // An entirely empty table still requires validation of every group.
  const view = agent.unpack(spec, unique.length ? unique : ["0"], selected, replies);
  for (const [path, before] of records) check(same(before, stat(path)));
  fresh(spec);
  const { scope, step, observedAt, validUntil, parts } = spec;
  const base = { scope, step, observedAt, validUntil, parts, checked: replies.size };
  if (!selected) return { ...base, products: prices.size };
  const candidates = unique.filter((sku) => prices.has(sku)).map((sku) => [sku, prices.get(sku)]);
  check(view.matched === candidates.length);
  return { ...base, requested: unique.length, candidates };
}

if (require.main === module) {
  const [, , action, folder, ...items] = process.argv;
  if (action !== "check" || !folder) {
    console.error("node tools/aisle_folder.cjs check <폴더> [SKU...]");
    process.exitCode = 1;
  } else {
    if (items.length)
      console.error(
        "SKU는 셸 기록과 프로세스 목록에 남을 수 있습니다. 가격은 알림 후보이며 구매 조건은 별도로 확인하세요.",
      );
    try {
      console.log(JSON.stringify(inspect(folder, items)));
    } catch {
      console.error("검증 실패. 원본 폴더, 상품 코드, 회차와 유효 시간을 확인하세요.");
      process.exitCode = 1;
    }
  }
}
module.exports = { inspect };
