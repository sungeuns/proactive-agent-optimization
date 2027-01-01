'use strict';

const { createHash } = require('node:crypto');

const WEEK = 604800000;
const WINDOW = 10800000;
const MAX_TOTAL = 999999999999;
const MAX_PACKET = 12582912;
const CALL_KEYS = [
  'series', 'epoch', 'catalog', 'width', 'scope', 'sku', 'cap',
  'start', 'stop', 'now', 'prior', 'pin', 'packet',
];
const PACKET_KEYS = [
  'at', 'catalog', 'epoch', 'firm', 'format', 'rows', 'sale', 'scope', 'series', 'width',
];

function check(valid) {
  if (!valid) throw new TypeError('Invalid resume call');
}

function record(value, keys) {
  check(value !== null && typeof value === 'object' && !Array.isArray(value));
  check(Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key)));
}

function integer(value, min, max) {
  check(Number.isSafeInteger(value) && !Object.is(value, -0) && value >= min && value <= max);
}

function triple(value) {
  check(Array.isArray(value) && value.length === 3);
  return value;
}

function sha256(text) {
  return createHash('sha256').update(text).digest('hex');
}

function validateCall(call) {
  record(call, CALL_KEYS);
  const { series, epoch, catalog, width, scope, sku, cap, start, stop, now } = call;
  check(typeof series === 'string' && /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(series));
  integer(epoch, 1, 253402300799999 - WEEK);
  integer(start, epoch, epoch + WEEK);
  integer(stop, start + 1, epoch + WEEK);
  integer(now, start, stop - 1);

  check(Array.isArray(catalog) && catalog.length >= 1 && catalog.length <= 100);
  check([1, 5, 10, 20, 100].includes(width));
  const groups = Math.max(1, Math.floor(catalog.length / width));
  integer(scope, 0, groups - 1);
  const known = new Set();
  const selected = [];
  for (let i = 0; i < catalog.length; i++) {
    const [id, low, high] = triple(catalog[i]);
    check(typeof id === 'string' && /^[A-Z][A-Z0-9_]{0,31}$/.test(id) && !known.has(id));
    known.add(id);
    integer(low, 1, MAX_TOTAL);
    integer(high, low, MAX_TOTAL);
    if (Math.floor(i * groups / catalog.length) === scope) selected.push(catalog[i]);
  }
  const watched = selected.find(([id]) => id === sku);
  check(watched);
  integer(cap, watched[1], watched[2]);
  return selected;
}

function readPacket(call, selected) {
  const { packet: raw, pin, epoch, catalog, scope, series, width, start, now } = call;
  check(typeof raw === 'string' && raw.length <= MAX_PACKET && !/[^\x20-\x7e]/.test(raw));
  check(pin === sha256(raw));
  const packet = JSON.parse(raw);
  record(packet, PACKET_KEYS);
  check(packet.format === 'OfferWatch-Resume-preview-1');
  check(packet.epoch === epoch && packet.series === series && packet.width === width);
  check(packet.scope === scope && packet.catalog === sha256(JSON.stringify(catalog)));
  const { at, firm, sale, rows } = packet;
  integer(at, start, now);
  integer(firm, at + 1, Math.min(epoch + WEEK, at + 5000));
  integer(sale, at + 1, epoch + WEEK);
  check(Array.isArray(rows) && rows.length === selected.length);

  let count = 0;
  let total;
  let entry = null;
  const earliest = Math.max(epoch, at - WINDOW) + 1;
  for (let i = 0; i < rows.length; i++) {
    const [sku, low, high] = selected[i];
    const [id, price, intervals] = triple(rows[i]);
    check(id === sku && Array.isArray(intervals));
    integer(price, 1, MAX_TOTAL);
    count += intervals.length;
    check(count <= 150000);
    if (sku === call.sku) total = price;
    let next = Math.max(low, price);
    let latest = at;
    for (const interval of intervals) {
      const [left, right, time] = triple(interval);
      integer(left, next, next);
      integer(right, left, high);
      integer(time, earliest, latest);
      next = right + 1;
      latest = time - 1;
      if (sku === call.sku && left <= call.cap && call.cap <= right) entry = time;
    }
  }

  // All values now have restricted types and alphabets. Re-encoding in key
  // order also detects duplicate keys, escapes and noncanonical number forms.
  check(raw === JSON.stringify(packet, PACKET_KEYS));
  return { at, firm, sale, total, entry };
}

function inspect(call) {
  try {
    const selected = validateCall(call);
    const { at, firm, sale, total, entry } = readPacket(call, selected);
    const { epoch, start, stop, now, prior, sku } = call;
    let effectiveSale = sale;
    let claimed = 0;
    if (prior !== null) {
      record(prior, ['at', 'seen', 'sale', 'claimed']);
      integer(prior.at, start, at - 1);
      integer(prior.sale, epoch + 1, epoch + WEEK);
      if (prior.seen !== null) {
        integer(prior.seen, Math.max(epoch, prior.at - WINDOW) + 1, prior.at);
      }
      claimed = prior.claimed;
      if (!Object.is(claimed, 0)) integer(claimed, start + 1, prior.at);
      if (entry !== null && entry <= prior.at) {
        check(entry === prior.seen);
        effectiveSale = Math.min(prior.sale, sale);
      }
    }
    if (entry === null || entry <= start || entry <= claimed) {
      return { status: 'empty', pending: null };
    }
    const until = Math.min(firm, effectiveSale, entry + WINDOW, stop);
    if (now + 3630 >= until) return { status: 'expired', pending: null };
    return { status: 'pending', pending: { sku, total, origin: entry, at, until } };
  } catch {
    return { status: 'reject' };
  }
}

module.exports = { inspect };

if (require.main === module) {
  const lines = require('node:readline').createInterface({ input: process.stdin, crlfDelay: Infinity });
  lines.on('line', line => {
    let result;
    try {
      check(Buffer.byteLength(line) <= 32 * 1024 * 1024);
      result = inspect(JSON.parse(line));
    } catch {
      result = { status: 'reject' };
    }
    process.stdout.write(JSON.stringify(result) + '\n');
  });
}
