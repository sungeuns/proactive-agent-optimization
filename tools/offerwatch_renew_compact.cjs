"use strict";
// Compact research reader. Give each verified HTTPS response its own read().
// No transport, cookies, personal choices, persistence or notifications here.
const { once } = require("node:events");
const LIMIT = 256 * 1024,
  MAX = 999999999999,
  ID = 2147483647,
  EPOCH = 4102444800;

class Reconnect extends Error {
  constructor() {
    super("Discard the previous list and reconnect for a full snapshot.");
  }
}
function requireValid(ok) {
  if (!ok) throw new Reconnect();
}
function integer(n, first, last) {
  requireValid(Number.isSafeInteger(n) && first <= n && n <= last);
  return n;
}
function list(v) {
  requireValid(Array.isArray(v) && v.length <= 1000);
  return v;
}

function merge(rows, deleted, edits, at) {
  let last = 0;
  const gone = new Set();
  for (const id of list(deleted)) {
    last = integer(id, last + 1, ID);
    requireValid(rows.delete(id));
    gone.add(id);
  }
  last = 0;
  for (const row of list(edits)) {
    requireValid(Array.isArray(row) && row.length === 9);
    const [id, sku, regular, live, fee, stock, sale, start, end] = row;
    last = integer(id, last + 1, ID);
    requireValid(!gone.has(id));
    requireValid(
      typeof sku === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/.test(sku),
    );
    integer(fee, 0, MAX);
    integer(regular, 1, MAX - fee);
    integer(sale, 1, regular - 1);
    requireValid(live === sale && typeof stock === "boolean");
    integer(start, 1, at);
    integer(end, at + 1, EPOCH);
    rows.set(id, Object.freeze(row));
  }
  requireValid(rows.size <= 1000);
  const items = [...rows.values()].sort((a, b) => a[0] - b[0]);
  const skus = new Set(items.map((row) => row[1].toLowerCase()));
  requireValid(skus.size === items.length);
  return items;
}

class Decoder {
  seq = 0;
  at = 0;
  checked = 0;
  rows = null;
  accept(frame, clock) {
    if (frame === ": keepalive") return null;
    if (frame === "event: hold\ndata: {}") {
      this.rows = null;
      return { status: "hold" };
    }
    requireValid(frame.startsWith("data: "));
    const payload = frame.slice(6);
    const message = JSON.parse(payload);
    // Canonical wire JSON rejects decimal/exponential integer aliases and rounding.
    requireValid(Array.isArray(message) && JSON.stringify(message) === payload);
    const [tag, seq, at, next] = message;
    integer(tag, 1, 2);
    integer(seq, this.seq + 1, ID);
    integer(at, Math.max(1, this.at), EPOCH);
    if (next !== null) integer(next, at + 1, EPOCH - 1);
    const full = tag === 1;
    requireValid(
      full
        ? message.length === 5
        : message.length === 7 && this.rows !== null && message[4] === this.seq,
    );
    const rows = full ? new Map() : new Map(this.rows);
    const items = merge(
      rows,
      full ? [] : message[5],
      full ? message[4] : message[6],
      at,
    );
    const now = clock();
    integer(now, Math.max(this.checked, at * 1000), at * 1000 + 3000);
    // The consumer receives a whole snapshot. Even untouched rows must still be active.
    requireValid(items.every((row) => row[8] * 1000 > now));
    this.checked = now;
    this.seq = seq;
    this.at = at;
    this.rows = rows;
    return { v: 1, at, items, next, more: false };
  }
}

// A stream is never complete. A broken or closed stream invalidates the entire cache.
// Clock injection is only for deterministic tests. CLI always uses wall time.
async function* read(source, { clock = Date.now, onFrame = () => {} } = {}) {
  const frame = Buffer.alloc(LIMIT + 8);
  const decoder = new Decoder();
  let size = 0;
  try {
    for await (const chunk of source) {
      requireValid(chunk instanceof Uint8Array);
      for (const octet of chunk) {
        requireValid(
          size < frame.length &&
            (octet === 10 || (octet >= 32 && octet <= 126)),
        );
        frame[size++] = octet;
        if (octet === 10 && size >= 2 && frame[size - 2] === 10) {
          const value = decoder.accept(
            frame.toString("latin1", 0, size - 2),
            clock,
          );
          size = 0;
          onFrame();
          if (value) yield value;
        }
      }
    }
  } catch {
    // Don't include upstream data or underlying stream exceptions in logs.
    throw new Reconnect();
  }
  throw new Reconnect();
}

async function write(stream, value) {
  if (!stream.write(JSON.stringify(value) + "\n")) await once(stream, "drain");
}

async function main(args) {
  if (args.length === 1 && args[0] === "--help") {
    console.log(
      "node offerwatch_renew_compact.cjs [demo]\nPipe verified HTTPS Compact SSE into stdin. Read snapshots on stdout. Discard previous data on stderr hold or exit 2.",
    );
    return;
  }
  const demo = args.length === 1 && args[0] === "demo";
  requireValid(demo || !args.length);
  let input = process.stdin;
  if (demo) {
    const at = Math.floor(Date.now() / 1000);
    const row = [1, "CL-01", 120000, 95000, 5000, true, 95000, at, at + 300];
    const data = [
      [1, 1, at, null, []],
      [2, 3, at, null, 1, [], [row]],
      [2, 4, at, null, 3, [1], []],
    ];
    input = [
      Buffer.from(
        data.map((msg) => "data: " + JSON.stringify(msg) + "\n\n").join(""),
      ),
    ];
  }
  const timer = demo
    ? null
    : setTimeout(() => input.destroy(new Reconnect()), 35000);
  let count = 0;
  try {
    for await (const value of read(input, {
      onFrame: () => timer?.refresh(),
    })) {
      await write(value.status ? process.stderr : process.stdout, value);
      count++;
    }
  } catch (error) {
    if (!demo || count !== 3 || !(error instanceof Reconnect)) throw error;
  } finally {
    clearTimeout(timer);
  }
}

module.exports = { read, Reconnect };
if (require.main === module) {
  process.stdout.on("error", () => process.exit(2));
  process.stderr.on("error", () => process.exit(2));
  main(process.argv.slice(2)).catch(() => {
    process.stderr.write('{"status":"reconnect"}\n');
    process.exitCode = 2;
  });
}
