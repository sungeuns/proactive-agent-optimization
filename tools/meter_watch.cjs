"use strict";
// One machine, one trusted merchant and a protected POSIX directory.
// WP-CLI is a local executable chosen by the operator. No shell or web route.
const fs = require("node:fs"),
  path = require("node:path"),
  { spawnSync } = require("node:child_process");
const { createHash } = require("node:crypto"),
  M = require("./meter.cjs"),
  L = require("./launch.js");
const check = (x) => {
  if (!x) throw Error("저장 위치, 매장 설정, 실행 권한과 발행 시각을 확인하세요.");
};
const digest = (s) => createHash("sha256").update(s).digest("hex");
const fileName = "merchant.sqlite";
const max = 4 * 1024 * 1024;
function directory(s) {
  const dir = path.resolve(s),
    stat = fs.lstatSync(dir);
  check(dir === fs.realpathSync(dir) && stat.isDirectory());
  return dir;
}
function protect(file, isFolder) {
  const st = fs.lstatSync(file);
  check(file === fs.realpathSync(file) && st.uid === process.getuid() && !(st.mode & 0o077));
  check(isFolder ? st.isDirectory() : st.isFile() && st.nlink === 1);
}
function localRead(root, script, argument) {
  const { status, error, signal, stdout } = spawnSync(
    "wp",
    ["--skip-packages", "eval-file", path.join(__dirname, script), argument],
    { cwd: directory(root), stdio: ["ignore", "pipe", "pipe"], timeout: 30000, maxBuffer: max },
  );
  check(!error && !signal && status === 0 && stdout.length > 0 && stdout.length <= max);
  return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(stdout);
}
function delivery(root) {
  return localRead(root, "fare.php", "shipping");
}
function snapshot(root, ids) {
  return localRead(root, "meter.php", ids.join(","));
}
function parse(raw) {
  check(typeof raw === "string" && Buffer.byteLength(raw) <= max);
  const response = JSON.parse(raw);
  check(response && Object.keys(response).length === 3 && Array.isArray(response.products));
  // Reject repeated keys, including escape-equivalent names.
  const [item] = L.merchant('{"products":[' + raw + "]}", "json");
  check(JSON.stringify(item) === JSON.stringify(response));
  return item;
}
function connect(folder, fresh) {
  const dir = directory(folder);
  protect(dir, true);
  const file = path.join(dir, fileName);
  const entries = fs.readdirSync(dir);
  check(entries.every((n) => n === fileName || n === fileName + "-journal"));
  if (fresh) {
    const fd = fs.openSync(file, "wx", 0o600);
    fs.closeSync(fd);
  }
  protect(file, false);
  const journal = file + "-journal";
  if (fs.existsSync(journal)) protect(journal, false);
  const db = new (require("node:sqlite").DatabaseSync)(file, {
    allowExtension: false,
    timeout: 3000,
  });
  try {
    db.exec("PRAGMA trusted_schema=OFF; PRAGMA synchronous=FULL;");
    if (fresh)
      db.exec(
        "CREATE TABLE latest(id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL, tag TEXT NOT NULL) STRICT",
      );
    return db;
  } catch (error) {
    db.close();
    throw error;
  }
}
function load(db) {
  const row = db.prepare("SELECT value, tag FROM latest WHERE id=1").get();
  check(row && digest(row.value) === row.tag);
  const record = JSON.parse(row.value);
  check(record.version === 1 && typeof record.stopped === "boolean");
  M.validate(record.state);
  return { record, expected: row.tag };
}
function save(db, record, expected) {
  const body = JSON.stringify(record),
    tag = digest(body);
  const saved = expected
    ? db.prepare("UPDATE latest SET value=?,tag=? WHERE id=1 AND tag=?").run(body, tag, expected)
    : db.prepare("INSERT INTO latest VALUES(1,?,?)").run(body, tag);
  check(saved.changes === 1);
}
function read(folder) {
  const db = connect(folder, false);
  try {
    return load(db);
  } finally {
    db.close();
  }
}
function current(record, t) {
  const { state, file } = record;
  check(
    !record.stopped &&
      Number.isSafeInteger(t) &&
      t >= state.validUntil - state.duration &&
      t < state.validUntil,
  );
  return file;
}
function parseConfig(args) {
  const rejoin = args.length === 8 && args[6] === "--rejoin";
  if (rejoin) args = [...args.slice(0, 6), args[7]];
  const [root, store, edition, list, interval, depth, approve] = args;
  check(
    args.length === 7 &&
      approve === "--approve" &&
      /^[1-9][0-9]{0,4}$/.test(interval) &&
      ["1", "2"].includes(depth),
  );
  const pairs = list
    .split(",")
    .map((pair) => {
      const [id, sku, ...rest] = pair.split("=");
      check(rest.length === 0 && /^[1-9]\d{0,15}$/.test(id));
      return [Number(id), sku];
    })
    .sort((a, b) => a[0] - b[0]);
  return {
    version: 1,
    root: directory(root),
    ...(rejoin ? { rejoin: true } : {}),
    stopped: false,
    file: null,
    state: M.start({
      scope: { store, country: "KR", currency: "KRW", edition },
      pairs,
      approved: true,
      depth: Number(depth),
      duration: Number(interval) * 1000,
    }),
  };
}
function run(args, collect = snapshot, clock = Date.now, readDelivery = delivery) {
  const [cmd, folder, ...extra] = args;
  check(
    typeof process.getuid === "function" &&
      ["start", "poll", "current", "stop", "status"].includes(cmd) &&
      folder,
  );
  const fresh = cmd === "start";
  const refresh = cmd === "poll" && extra.length === 1 && extra[0] === "--check-shipping";
  check(fresh ? !fs.existsSync(folder) : refresh || !extra.length);
  const { record, expected } = fresh ? { record: parseConfig(extra) } : read(folder);
  if (cmd === "status") {
    const { step, kept, validUntil, pairs } = record.state;
    return {
      file: null,
      step,
      validUntil,
      stopped: record.stopped,
      products: pairs.length,
      kept: kept.reduce((n, values) => n + values.length, 0),
    };
  }
  if (cmd === "stop") {
    if (!record.stopped) {
      const db = connect(folder, false);
      try {
        // A simultaneous observation may finish first. Stop the latest committed step.
        db.exec("BEGIN IMMEDIATE");
        const state = load(db);
        if (!state.record.stopped)
          save(db, { ...state.record, stopped: true, file: null, view: undefined }, state.expected);
        db.exec("COMMIT");
      } finally {
        db.close();
      }
    }
    return { file: null, stopped: true };
  }
  check(!record.stopped);
  const now = clock();
  if (cmd === "current") {
    const latest = read(folder);
    check(latest.expected === expected);
    return { file: current(latest.record, now), step: record.state.step };
  }
  check(Number.isSafeInteger(now) && now >= record.state.validUntil);
  const raw = collect(
    record.root,
    record.state.pairs.map((pair) => pair[0]),
  );
  let parsed = parse(raw);
  if (refresh) {
    const fare = require("./fare.cjs");
    parsed = fare.revise(parsed, fare.policy(readDelivery(record.root)));
  }
  const next = M.observe(record.state, parsed, now);
  const replacement = { ...record, state: next.state, file: next.file };
  if (record.rejoin === true) replacement.view = require("./rejoin.cjs").view(next.state, parsed);
  const after = clock();
  current(replacement, after);
  if (fresh) fs.mkdirSync(folder, { mode: 0o700 });
  const db = connect(folder, fresh);
  try {
    save(db, replacement, expected);
    const final = clock();
    check(final >= after);
    const stored = load(db).record;
    check(stored.state.binding === next.state.binding);
    return { file: current(stored, final), step: stored.state.step, changed: next.changed };
  } finally {
    db.close();
  }
}
if (require.main === module) {
  try {
    const { file, ...status } = run(process.argv.slice(2));
    console.error(JSON.stringify(status));
    if (file) process.stdout.write(file);
  } catch {
    console.error(
      "중단했습니다. WP-CLI, 매장·배송 조건, 전용 폴더 및 간격을 확인하세요. pilot/meter.ko.md 참고",
    );
    process.exitCode = 1;
  }
}
module.exports = { run, parse, read };
