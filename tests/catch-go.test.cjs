const assert = require("node:assert/strict");
const { execFileSync, spawnSync } = require("node:child_process");
const {
  closeSync,
  copyFileSync,
  mkdtempSync,
  openSync,
  rmSync,
  writeFileSync,
} = require("node:fs");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { describe, it, before, after } = require("node:test");

const missingGo =
  spawnSync("go", ["version"], { stdio: "ignore" }).error?.code === "ENOENT";
const watch = { series: "Store", sku: "BOOK", cap: 100, stop: 30000 };
const call = (...events) => ({ watch, events });
const body = (times, rows) =>
  JSON.stringify(["OfferWatch-Run-1", "Store", times, rows]);
const sync = (times, prices, now = times.at(-1)) => [
  "sync",
  now,
  times.at(-1),
  body(times, prices.length ? [["BOOK", prices]] : []),
];
const ok = (...results) => ({
  status: "ok",
  results: results.map((status) =>
    typeof status === "string" ? { status } : status,
  ),
});
const reject = { status: "reject" };
const first = sync([1], [120]);
const drop = sync([1, 2], [120, 100]);
const review = { status: "review", observed: 2, over_at: 1, total: 100 };

describe(
  "Go OfferWatch reader",
  { skip: missingGo && "Go is unavailable" },
  () => {
    const source = join(__dirname, "..", "tools", "catch-reader.go");
    let dir, reader, env;
    before(() => {
      dir = mkdtempSync(join(tmpdir(), "catch-go-"));
      reader = join(dir, "reader");
      env = {
        ...process.env,
        GOCACHE: process.env.GOCACHE || join(dir, "cache"),
      };
      execFileSync("go", ["build", "-o", reader, source], {
        env,
        stdio: ["ignore", "pipe", "inherit"],
      });
    });
    after(() => {
      if (dir) rmSync(dir, { recursive: true, force: true });
    });
    function run(...calls) {
      const input =
        calls
          .map((c) => (typeof c === "string" ? c : JSON.stringify(c)))
          .join("\n") + "\n";
      // A regular stdin descriptor also works where sandboxed Node cannot
      // open a writable pipe to the child.
      const path = join(dir, "input.jsonl");
      writeFileSync(path, input);
      const fd = openSync(path, "r");
      let result;
      try {
        result = execFileSync(reader, [], {
          stdio: [fd, "pipe", "inherit"],
          encoding: "utf8",
        });
      } finally {
        closeSync(fd);
      }
      assert.ok(result.endsWith("\n"));
      const lines = result.slice(0, -1).split("\n");
      assert.equal(lines.length, calls.length);
      return lines.map((line) => JSON.parse(line));
    }
    function rejects(...calls) {
      assert.deepEqual(
        run(...calls),
        calls.map(() => reject),
      );
    }

    it("preserves a review on replay and consumes it only once", () => {
      assert.deepEqual(
        run(
          call(
            first,
            drop,
            ["peek", 2, 2],
            drop,
            ["take", 3, 2],
            sync([1, 2], [120, 100], 4),
            ["take", 4, 2],
          ),
          call(drop, ["peek", 2, 2]),
          call(first, drop, sync([2, 3], [100, 90]), ["peek", 3, 3]),
        ),
        [
          ok("stored", "stored", review, "replay", review, "replay", "empty"),
          ok("stored", "empty"),
          ok("stored", "stored", "stored", "empty"),
        ],
      );
    });

    it("registers on first exact presence at host time and picks the latest eligible high", () => {
      const wait = ["sync", 1, 1, body([1], [["book", [120]]])];
      const register = sync([1, 2], [120], 10);
      const stale = sync([2, 9], [120, 90], 10);
      assert.deepEqual(
        run(
          call(
            wait,
            register,
            stale,
            ["peek", 10, 9],
            sync([9, 10, 11, 12], [90, 130, 140, 99]),
            ["take", 12, 12],
          ),
          call(first, sync([1, 2, 3, 4], [130, 90]), ["peek", 4, 4]),
          call(first, sync([2, 3], [150, 80]), ["peek", 3, 3]),
          call(first, sync([1, 2], []), sync([2, 3, 4], [130, 90]), [
            "peek",
            4,
            4,
          ]),
        ),
        [
          ok("stored", "stored", "stored", "empty", "stored", {
            status: "review",
            observed: 12,
            over_at: 11,
            total: 99,
          }),
          ok("stored", "stored", {
            status: "review",
            observed: 4,
            over_at: 3,
            total: 90,
          }),
          ok("stored", "stored", "empty"),
          ok("stored", "stored", "stored", "empty"),
        ],
      );
    });

    it("enforces exact shared times and all knowable prices", () => {
      const previous = sync([2, 4, 6], [110, 120]);
      rejects(
        ...[
          sync([1, 2, 4, 6, 7], []),
          sync([3, 4, 6, 7], []),
          sync([4, 5, 6, 7], []),
          sync([4, 7], []),
          sync([4, 6, 7], [100]),
          sync([4, 6, 7], [120, 100]),
          sync([4, 6, 7], [109, 120, 100]),
          sync([2, 4, 6, 7], [100, 110, 120, 100]),
        ].map((event) => call(previous, event)),
      );
      assert.deepEqual(
        run(call(previous, sync([4, 6, 7], [110, 120, 100]), ["peek", 7, 7])),
        [
          ok("stored", "stored", {
            status: "review",
            observed: 7,
            over_at: 6,
            total: 100,
          }),
        ],
      );
    });

    it("includes the exact three-hour boundary and expires even on replay", () => {
      assert.deepEqual(
        run(
          call(
            first,
            sync([1, 2], [120, 100], 10801),
            ["peek", 10801, 2],
            sync([1, 2], [120, 100], 10802),
            ["peek", 10802, 2],
          ),
          call(first, sync([1, 2], [120, 100], 10802), ["take", 10802, 2]),
        ),
        [
          ok("stored", "stored", review, "replay", "empty"),
          ok("stored", "stored", "empty"),
        ],
      );
    });

    it("validates unused rows and byte spelling before same-time conflict", () => {
      const unused = (...rows) => body([1], [["BOOK", [120]], ...rows]);
      const good = unused(["PEN", [1]]);
      const bad = [
        good + "\n",
        " " + good,
        good.replace("PEN", "P\\u0045N"),
        good.replace("120", "0120"),
        good.replace("120", "1.2e2"),
        good.replace("120", "120.0"),
        good.replace("Store", "store"),
        good.replace("Run-1", "Run-2"),
        good.replace("120", "9".repeat(50)),
        good.replace("120", " 120"),
        unused(["PEN", []]),
        unused(["PEN", [0]]),
        unused(["PEN", [1, 2]]),
        unused(["PEN", [1], 1]),
        unused(["PEN", [1e12]]),
        unused(["PEN", [1]], ["pen", [2]]),
        unused(["BOOK", [1]]),
        unused(["A", [1]]),
        unused(["PÉN", [1]]),
        unused(["Z".repeat(51), [1]]),
        body([1, 1], []),
        body([], []),
        body([2], []),
        body([0, 1], []),
      ];
      rejects(...bad.map((raw) => call(first, ["sync", 1, 1, raw])));
      assert.deepEqual(
        run(
          call(
            first,
            ["sync", 2, 1, good],
            ["sync", 1, 1, "?"],
            ["withdraw"],
            ["take", 1, 1],
          ),
          call(first, ["sync", 30000, 2, "?"], ["peek", 1, 1], ["withdraw"]),
        ),
        [
          ok("stored", "conflict", "conflict", "withdrawn", "withdrawn"),
          ok("stored", "expired", "expired", "withdrawn"),
        ],
      );
    });

    it("checks exact outer fields, event shapes, clocks, counts and byte limits", () => {
      const closed = (e) => call(first, ["withdraw"], e);
      rejects(
        "{",
        "",
        null,
        call(),
        call(["withdraw"]),
        call(["peek", 1, 1]),
        call(sync([1], [1], 30000)),
        { ...call(first), extra: 0 },
        { Watch: watch, events: [first] },
        ...[
          { cap: true },
          { cap: 1e12 },
          { series: "0Store" },
          { sku: "BOOK\n" },
          { stop: 1e10 },
          { unknown: 1 },
        ].map((extra) => ({ events: [first], watch: { ...watch, ...extra } })),
        call(drop, sync([1], [120], 3)),
        call(first, drop, ["peek", 2, 1]),
        call(first, drop, ["peek", 1, 1]),
        call(...Array(129).fill(first)),
        ...[
          ["withdraw", null],
          ["peek", 1, 1, null],
          ["sync", 1, 1, "x", null],
          ["take", 1, 2],
          ["take", 1e10, 1],
          ["sync", 1, 1, ""],
          ["sync", 1, 1, "é".repeat(1048577)],
          ["sync", 1, 1, {}],
          ["unknown", 1, 1],
        ].map(closed),
      );
      const rows = Array.from({ length: 2000 }, (_, i) => [
        "A" + String(i).padStart(4, "0"),
        [999999999999],
      ]);
      assert.deepEqual(
        run(
          call(["sync", 1, 1, body([1], rows)]),
          call(["sync", 1, 1, body([1], [...rows, ["Z", [1]]])]),
          call(...Array(128).fill(first)),
          " ".repeat(16 * 1024 * 1024 + 1),
          call(first),
        ),
        [
          ok("stored"),
          reject,
          ok("stored", ...Array(127).fill("replay")),
          reject,
          ok("stored"),
        ],
      );
    });

    it("round-trips private state and leaves it unchanged on a rejected incremental event", () => {
      const literal = (value) => JSON.stringify(JSON.stringify(value));
      copyFileSync(source, join(dir, "reader.go"));
      writeFileSync(
        join(dir, "reader_test.go"),
        `
package main

import ("encoding/json"; "testing"; "bytes")

func TestState(t *testing.T) {
  state,err := NewState(Watch{Series:"Store",SKU:"BOOK",Cap:100,Stop:30000})
  if err != nil { t.Fatal(err) }
  for _,raw := range []string{${literal(first)}, ${literal(drop)}} {
    state,_,err = state.Apply(json.RawMessage(raw))
    if err != nil { t.Fatal(err) }
  }
  saved,err := json.Marshal(state)
  if err != nil || bytes.Contains(saved,[]byte("OfferWatch")) { t.Fatal("unexpected state") }
  var restored State
  if err=json.Unmarshal(saved,&restored); err!=nil { t.Fatal(err) }
  unchanged,_,err := restored.Apply(json.RawMessage(${literal(["sync", 20000, 2, "bad"])}))
  after,_ := json.Marshal(unchanged)
  if err==nil || !bytes.Equal(saved,after) { t.Fatal("reject changed state") }
  replayed,reply,err := restored.Apply(json.RawMessage(${literal(drop)}))
  if err!=nil || reply.Status!="replay" { t.Fatal("lost fingerprint") }
  taken,reply,err := replayed.Apply(json.RawMessage(${literal(["take", 2, 2])}))
  if err!=nil || reply.Status!="review" || taken.Pending!=nil || restored.Pending==nil { t.Fatal("lost review") }
  cleared,_,err := taken.Apply(json.RawMessage(${literal(["withdraw"])}))
  last,_ := json.Marshal(cleared)
  if err!=nil || string(last)!=${literal({ closed: "withdrawn" })} { t.Fatal("retained state") }
}
`,
      );
      execFileSync("go", ["test", "reader.go", "reader_test.go"], {
        cwd: dir,
        env,
        stdio: ["ignore", "pipe", "inherit"],
      });
    });
  },
);
