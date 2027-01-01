"use strict";
// POSIX SQLite fixture. All store reads and clocks are injected in process.
const test = require("node:test"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { DatabaseSync } = require("node:sqlite");
const { run, read, parse } = require("../tools/meter_watch.cjs");
const at = (i) => 1800000000000 + i * 1000;
const clock = (i) => () => at(i);
const product = (id, sku, price) => ({
  id,
  sku,
  type: "simple",
  prices: { price: String(price), currency_code: "KRW", currency_minor_unit: 0, price_range: null },
  is_in_stock: true,
  on_sale: price < 110000,
  is_purchasable: true,
  is_on_backorder: false,
  has_options: false,
});
const frame = (price = 110000, fee = 6000, threshold = 100000) =>
  JSON.stringify({ fee, threshold, products: [product(10, "A0", price), product(11, "A1", 110000)] });
function fixture(t) {
  const root = fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), "meter-watch-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const dir = path.join(root, "seller"),
    db = path.join(dir, "merchant.sqlite");
  const args = ["start", dir, root, "shop", "winter", "11=A1,10=A0", "1", "2", "--approve"];
  function snapshot(p, fee, threshold) {
    return (cwd, ids) => {
      assert.equal(cwd, root);
      assert.deepEqual(ids, [10, 11]);
      return frame(p, fee, threshold);
    };
  }
  function local(cmd, i = 0) {
    let called = false;
    try {
      return run(
        [cmd, dir],
        () => {
          called = true;
          throw Error("local command tried to collect");
        },
        clock(i),
      );
    } finally {
      assert(!called);
    }
  }
  return {
    root,
    dir,
    db,
    args,
    snapshot,
    local,
    enroll: () => run(args, snapshot(), clock(0)),
    poll: (i, p, fee, threshold) => run(["poll", dir], snapshot(p, fee, threshold), clock(i)),
  };
}

test("Repeated invocations keep one private SQLite row, preserve enrollment and detect a shipping-only change at step 129", (t) => {
  const f = fixture(t);
  assert.deepEqual(f.enroll(), { file: null, step: 0, changed: false });
  assert.equal(fs.statSync(f.dir).mode & 0o077, 0);
  assert.equal(fs.statSync(f.db).mode & 0o077, 0);
  const delivered = [];
  for (let i = 1; i <= 132; i++) {
    const result = f.poll(i, 97000, i < 129 ? 6000 : 3000);
    assert.equal(result.step, i);
    assert.equal(result.changed, i === 129);
    if (result.file) {
      const [, market, registered, step, start, end, depth, rows] = JSON.parse(result.file);
      assert.deepEqual(market, ["shop", "KR", "KRW", "winter"]);
      assert.deepEqual([registered, step, start, end, depth], [0, i, at(i), at(i + 1), 2]);
      assert.deepEqual(rows, [["A0", "97000", i < 129 ? "103000" : "100000"]]);
      delivered.push(i);
    }
    assert.deepEqual(f.local("current", i), { file: result.file, step: i });
  }
  assert.deepEqual(delivered, [1, 2, 129, 130]);
  assert.deepEqual(f.local("status"), {
    file: null,
    step: 132,
    validUntil: at(133),
    stopped: false,
    products: 2,
    kept: 2,
  });
  const db = new DatabaseSync(f.db, { readOnly: true });
  try {
    assert.equal(db.prepare("SELECT COUNT(*) AS n FROM latest").get().n, 1);
  } finally {
    db.close();
  }
  assert.deepEqual(fs.readdirSync(f.dir), ["merchant.sqlite"]);
  assert.throws(() => f.enroll());
  assert.equal(f.local("stop").stopped, true);
  assert.equal(f.local("stop").stopped, true);
  assert.equal(read(f.dir).record.file, null);
  assert.throws(() => f.local("current", 132));
  assert.throws(() => f.local("poll", 133));
});

test("A rejected startup never creates state or contacts an unapproved store", (t) => {
  const f = fixture(t);
  for (const [index, value] of [
    [0, "push"],
    [3, "bad/store"],
    [4, ""],
    [5, "0=A"],
    [5, "10=A,10=B"],
    [5, "10=A,11=a"],
    [5, "10=A=1"],
    [6, "00"],
    [6, "86401"],
    [7, "3"],
    [8, "yes"],
  ]) {
    const args = f.args.slice();
    args[index] = value;
    let calls = 0;
    assert.throws(() =>
      run(
        args,
        () => {
          calls++;
          return frame();
        },
        clock(0),
      ),
    );
    assert.equal(calls, 0);
  }
  for (const body of [
    frame().replace('"A0"', '"A9"'),
    frame().replace('"is_in_stock":true', '"is_in_stock":false'),
    "{}",
    null,
  ]) {
    assert.throws(() => run(f.args, () => body, clock(0)));
  }
  assert(!fs.existsSync(f.dir));
});

test("Parse a clean single CLI payload only, with bounded bytes and no repeated keys", () => {
  const source = frame();
  assert.equal(JSON.stringify(parse(source + "\n")), source);
  const prefix = '{"fee":6000,';
  for (const broken of [
    source + source,
    "warning\n" + source,
    "",
    Buffer.from(source),
    " ".repeat(4 * 1024 * 1024) + source,
    source.replace(prefix, prefix + '"fee":2000,'),
    source.replace(prefix, prefix + '"f\\u0065e":6000,'),
    source.replace('"sku":"A0"', '"sku":"OLD","sku":"A0"'),
    source.replace('"id":10', '"id":10.0'),
    source.replace('"fee":6000', '"fee":6000,"private":1'),
  ])
    assert.throws(() => parse(broken));
});

test("Out-of-order, incomplete or expired reads preserve the old timing and pending output", (t) => {
  const f = fixture(t);
  f.enroll();
  const ok = f.poll(1, 97000);
  const stored = read(f.dir);
  assert.throws(() => f.local("poll", 1));
  assert.throws(() => f.local("current", 0));
  assert.throws(() => f.local("current", 2));
  for (const end of [at(2) - 1, at(3), at(3) + 1, at(2) + 0.1, NaN]) {
    let i = 0;
    assert.throws(() => run(["poll", f.dir], f.snapshot(95000), () => (i++ ? end : at(2))));
  }
  for (const source of [
    frame().replace('"A0"', '"B0"'),
    frame().replace("6000", "-1"),
    frame().slice(0, -1),
  ]) {
    assert.throws(() => run(["poll", f.dir], () => source, clock(2)));
  }
  assert.throws(() =>
    run(
      ["poll", f.dir],
      () => {
        throw Error("Interrupted worker");
      },
      clock(2),
    ),
  );
  assert.deepEqual(read(f.dir), stored);
  assert.equal(f.local("current", 1).file, ok.file);
  const next = f.poll(2, 97000, 6000, 97000);
  assert.equal(next.changed, true);
  assert.deepEqual(JSON.parse(next.file)[7], [["A0", "97000", "97000"]]);
});

test("A simultaneous seller reading the same slot can never overwrite the committed winner", (t) => {
  const f = fixture(t);
  f.enroll();
  let winner;
  assert.throws(() =>
    run(
      ["poll", f.dir],
      () => {
        winner = f.poll(1, 96000, 2000);
        return frame(97000);
      },
      clock(1),
    ),
  );
  assert.equal(f.local("current", 1).file, winner.file);
  assert.deepEqual(JSON.parse(winner.file)[7], [["A0", "96000", "98000"]]);
  assert.equal(f.local("status").step, 1);
});

test("Stop wins while WP is still running and prevents later reuse", (t) => {
  const f = fixture(t);
  f.enroll();
  assert.throws(() =>
    run(
      ["poll", f.dir],
      () => {
        f.local("stop");
        return frame(97000);
      },
      clock(1),
    ),
  );
  assert.equal(f.local("status").step, 0);
  assert.equal(f.local("status").stopped, true);
  assert.throws(() => f.local("current", 0));
  assert.throws(() => f.local("poll", 1));
});

test("Stop before the final output check cancels a committed packet or current replay", (t) => {
  for (const cmd of ["current", "poll"]) {
    const f = fixture(t);
    f.enroll();
    if (cmd === "current") f.poll(1, 97000);
    let stopped = false;
    assert.throws(() =>
      run([cmd, f.dir], f.snapshot(97000), () => {
        if (!stopped && f.local("status").step === 1) {
          f.local("stop");
          stopped = true;
        }
        return at(1);
      }),
    );
    assert(stopped);
    assert.equal(f.local("status").stopped, true);
    assert.throws(() => f.local("current", 1));
  }
});

test("Unsafe folder permissions, alias paths, extra files or multiply linked databases block reads", (t) => {
  const f = fixture(t);
  f.enroll();
  const alias = path.join(f.root, "alias");
  fs.symlinkSync(f.dir, alias);
  assert.throws(() => run(["status", alias], f.snapshot(), clock(0)));
  fs.chmodSync(f.dir, 0o750);
  assert.throws(() => f.local("status"));
  fs.chmodSync(f.dir, 0o700);
  fs.chmodSync(f.db, 0o644);
  assert.throws(() => f.local("status"));
  fs.chmodSync(f.db, 0o600);
  const extra = path.join(f.dir, "other");
  fs.writeFileSync(extra, "not expected");
  assert.throws(() => f.local("status"));
  fs.unlinkSync(extra);
  fs.linkSync(f.db, path.join(f.root, "link"));
  assert.throws(() => f.local("status"));
});

test("A damaged singleton or digest prevents replay, collection and publication", (t) => {
  for (const sql of [
    "DELETE FROM latest",
    "UPDATE latest SET value='{}'",
    "UPDATE latest SET tag=''",
  ]) {
    const f = fixture(t);
    f.enroll();
    f.poll(1, 97000);
    const db = new DatabaseSync(f.db);
    try {
      db.exec(sql);
    } finally {
      db.close();
    }
    for (const cmd of ["current", "poll", "status"])
      assert.throws(() => f.local(cmd, cmd === "poll" ? 2 : 1));
  }
});

test("A commit crossing the deadline cannot emit or replay the expired file, but depth two can still recover", (t) => {
  const f = fixture(t);
  f.enroll();
  let late = false;
  assert.throws(() =>
    run(["poll", f.dir], f.snapshot(97000, 3000), () => {
      if (f.local("status").step === 1) late = true;
      return at(late ? 2 : 1);
    }),
  );
  assert(late);
  assert.equal(f.local("status").step, 1);
  assert.throws(() => f.local("current", 2));
  const recovered = f.poll(2, 97000, 3000);
  assert.deepEqual(JSON.parse(recovered.file)[7], [["A0", "97000", "100000"]]);
  assert.equal(f.poll(3, 97000, 3000).file, null);
});
