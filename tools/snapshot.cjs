"use strict";
// One operator-selected public catalog. The calling agent supplies no path.
const fs = require("node:fs");
const path = require("node:path");
const {limit, input} = require("../docs/audit-core.js");
const reader = require("../docs/offer.js");
const lifetime = 60;

function source(file) {
  const {O_RDONLY, O_NONBLOCK, O_NOFOLLOW} = fs.constants;
  if (!O_NONBLOCK || !O_NOFOLLOW) throw new Error("Unsupported host");
  const fd = fs.openSync(file, O_RDONLY | O_NONBLOCK | O_NOFOLLOW);
  try {
    const before = fs.fstatSync(fd, {bigint:true});
    if (!before.isFile() || before.size < 1n || before.size > BigInt(limit)) throw new Error();
    const bytes = Buffer.alloc(Number(before.size)+1);
    let got = 0;
    while (got < bytes.length) {
      const count = fs.readSync(fd, bytes, got, bytes.length-got, null);
      if (!count) break;
      got += count;
    }
    const after = fs.fstatSync(fd, {bigint:true});
    if (got !== bytes.length-1 || before.size !== after.size ||
        before.mtimeNs !== after.mtimeNs || before.ctimeNs !== after.ctimeNs) throw new Error();
    return bytes.subarray(0,got);
  } finally {
    fs.closeSync(fd);
  }
}

function openCatalog(file, clock = () => Math.floor(Date.now()/1000)) {
  if (typeof file !== "string" || !path.isAbsolute(file) || typeof clock !== "function")
    throw new Error("Supply an absolute catalog filename");
  let current = null, conflict = false;
  return function lookup(sku, currency) {
    if (!input.token(sku) || !["KRW","USD"].includes(currency)) throw new Error("Invalid lookup scope");
    const empty = {sku, currency, version:null, observed_at:null, valid_until:null, total:null};
    try {
      const data = source(file);
      if (!current || !data.equals(current.data)) {
        const doc = reader.parse(new TextDecoder("utf-8",{fatal:true}).decode(data));
        if (!input.object(doc,["version","observedAt","scope","blocks"]) ||
            !input.positive(doc.version) || !Array.isArray(doc.blocks) || doc.blocks.length > 32 ||
            !["KRW-KR-all-in","USD-US-all-in"].includes(doc.scope)) throw new Error();
        const observed = reader.instant(doc.observedAt);
        if (!input.positive(observed)) throw new Error();
        if (current) {
          if (doc.version === current.doc.version) conflict = true;
          if (doc.version <= current.doc.version || observed < current.observed ||
              doc.scope !== current.doc.scope) throw new Error();
        }
        current = {doc, observed, data};
        conflict = false;
      }
      const {doc, observed} = current;
      if (conflict || !doc.scope.startsWith(currency+"-")) throw new Error();
      const info = {...empty, version:doc.version, observed_at:observed};
      const now = clock();
      if (!input.positive(now) || now < observed || now >= observed + lifetime)
        return {...info, status:"stale"};
      const {quote,end} = reader.inspect(doc.blocks, sku, doc.observedAt, currency);
      const last = clock();
      if (!input.positive(last) || last < now || last >= observed + lifetime)
        return {...info, status:"stale"};
      if (quote === "unreadable" || quote.total === null || !input.positive(end))
        return {...info, status:"unknown"};
      if (quote.currency !== currency || quote.sku !== sku || !input.positive(quote.total))
        return {...empty, status:"invalid"};
      const valid_until = Math.min(end, observed + lifetime);
      if (last >= end) return {...info, valid_until, status:"expired"};
      if (!quote.stock) return {...info, valid_until, status:"sold_out"};
      return {...info, valid_until, total:quote.total, status:"ready"};
    } catch (error) {
      if (error.code === "variant") return {...empty, status:"unknown"};
      return {...empty, status:"invalid"};
    }
  };
}
module.exports = {openCatalog, lifetime};
