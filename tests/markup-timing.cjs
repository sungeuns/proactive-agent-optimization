"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const os = require("node:os");
const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
const src = path.resolve(__dirname, "../docs/downloads/offerwatch_compare.js");
const api = require(src);
const { audit } = api;
const { ledger, reads } = api.example();
const legacy = fs.readFileSync(
  path.resolve(__dirname, "../pilot/sample-ab.csv"),
  "utf8",
);
const demo = audit(ledger, reads);
assert.equal(demo.status, "partial");
assert.equal(demo.all.one_valid_only.complete_pairs, 7);
assert.equal(demo.all.one_valid_only.delta_pp, 42.857);
assert.equal(demo.aligned.one_valid_only.delta_pp, 0);
assert.deepEqual(demo.aligned.one_valid_only.missingness_bounds_pp, [0, 20]);
assert.equal(demo.control.unknown, 1);
assert.equal(demo.issues.time, 1);
assert.equal(demo.issues.source, 1);
assert.equal(demo.issues.missing, 1);
assert.equal(demo.treatment.duplicate, 1);
assert.equal(demo.treatment.expired, 1);
assert.equal(demo.equal_starts, 6);
assert.equal(demo.matched, 5);
assert.equal(demo.max_finish_skew_us, 50000);
assert.deepEqual(audit(ledger).all, demo.all);
assert.equal(audit(ledger).aligned.one_valid_only.delta_pp, null);
assert.equal(audit(ledger).status, "descriptive");
const known = audit(legacy);
assert.equal(known.eligible, 4);
assert.equal(known.negative, 1);
assert.equal(known.matched, 0);
assert.equal(known.issues.missing, 4);
assert.equal(known.all.before_expiry.delta_pp, 33.333);
assert.deepEqual(known.all.before_expiry.missingness_bounds_pp, [25, 50]);
assert.deepEqual(known.all.one_valid_only.missingness_bounds_pp, [0, 25]);
assert.deepEqual(
  audit("\ufeff" + ledger.replaceAll("\n", "\r\n"), "\ufeff" + reads),
  demo,
);
function sample(csv) {
  return csv.trimEnd().split("\n").slice(0, 3).join("\n") + "\n";
}
const l = sample(ledger),
  t = sample(reads);
function edit(csv, n, fields) {
  const lines = csv.trimEnd().split("\n"),
    header = lines[0].split(",");
  for (const i of Array.isArray(n) ? n : [n]) {
    const row = lines[i].split(",");
    for (const [k, v] of Object.entries(fields)) {
      assert(header.includes(k));
      row[header.indexOf(k)] = v;
    }
    lines[i] = row.join(",");
  }
  return lines.join("\n") + "\n";
}
function invalid(f, code) {
  assert.throws(f, (e) => e.code === code && !String(e).includes("private"));
}
function issue(name, input = l, trace = t) {
  const result = audit(input, trace);
  assert.equal(result.matched, 0, name);
  assert.equal(result.issues[name], 1, name);
  assert.equal(result.all.pairs, 1, name);
}

const base = audit(l, t);
assert.equal(base.status, "aligned");
assert.equal(base.equal_starts, 1);
assert.equal(base.matched, 1);
assert.equal(base.aligned.one_valid_only.both, 1);
assert.deepEqual(audit(l, t.replaceAll("Z", "+00:00")), base);
const time = (s) => "2030-02-01T03:00:" + s + "Z";
const different = edit(t, 2, { requested_at_utc: time("00.300001") });
issue("time", l, different);
assert.equal(audit(l, different).equal_starts, 0);
issue("count", edit(l, 1, { read_count: 0, read_at_utc: "" }));
issue("missing", edit(l, 2, { read_count: "" }));
issue("ordinal", l, edit(t, 2, { ordinal: 2, attempts: 2, read_limit: 2 }));
issue("limit", l, edit(t, 1, { read_limit: 7 }));
issue("source", l, edit(t, 1, { visible_key: "alternate" }));
issue("source", l, edit(t, 1, { revision: "different" }));
issue("surface", l, edit(t, 1, { surface: "jsonld" }));
issue("publication", edit(l, 1, { visible_at_utc: "" }));
issue("publication", edit(l, 1, { feed_at_utc: time("00.000") }));
issue("unconfirmed", l, edit(t, 1, { responded_at_utc: "" }));
issue("chronology", l, edit(t, 1, { responded_at_utc: time("00.850001") }));
issue("chronology", edit(l, 2, { read_at_utc: time("00.500") }));
const late = edit(l, 2, { received_at_utc: time("03.0") });
assert.equal(audit(late, t).aligned.one_valid_only.control_only, 1);
assert.deepEqual(audit(late, t).aligned.expired_receipts, {
  control: 0,
  treatment: 1,
});
assert.equal(
  audit(edit(l, 2, { received_at_utc: time("02.999999") }), t).aligned
    .one_valid_only.both,
  1,
);
const slower = edit(t, 2, { responded_at_utc: time("00.849999") });
assert.equal(audit(l, slower).max_finish_skew_us, 349999);
const crossing =
  t
    .trimEnd()
    .split("\n")
    .slice(1)
    .map(
      (x) =>
        x.split(",")[0] +
        ",1,2,2,2030-02-01T02:59:59.900Z," +
        time("00.02") +
        ",reg,old-key," +
        (x.startsWith("t1A") ? "html" : "jsonld"),
    )
    .join("\n") + "\n";
const two =
  edit(t, [1, 2], { ordinal: 2, attempts: 2, read_limit: 2 }) + crossing;
assert.equal(audit(l, two).matched, 1);
for (const read_at_utc of ["", "2030-02-01T02:59:59.900Z"]) {
  const early = edit(l, 1, {
    read_at_utc,
    sent_at_utc: time("00.021"),
    received_at_utc: time("00.022"),
  });
  issue("chronology", early, two);
  assert.equal(audit(early, two).all.one_valid_only.both, 1);
}
assert.equal(audit(edit(l, 1, { read_at_utc: "" }), two).matched, 1);
issue("ordinal", l, two.trimEnd().split("\n").slice(0, -1).join("\n"));
issue("count", edit(l, 1, { read_count: 2 }), two);
invalid(() => audit(l, edit(t, 1, { run_id: "private" })), "join");
invalid(
  () => audit(l, edit(t, 1, { responded_at_utc: time("00.299") })),
  "trace",
);
invalid(() => audit(l, t + t.split("\n")[1]), "trace");
invalid(() => audit(legacy, reads), "join");
invalid(() => audit(edit(l, 2, { expected_total_krw: 1 })), "ledger");
invalid(() => audit(l.trim().split("\n").slice(0, -1).join("\n")), "ledger");
invalid(() => audit(l, reads.replace("ordinal", "wrong")), "trace");
invalid(() => audit(l, "x".repeat(2 * 1024 * 1024 + 1)), "limit");
const unknown = {
  received_at_utc: "",
  observed_sku: "",
  observed_total_krw: "",
  evidence_status: "unknown",
};
const revoked = edit(l, [1, 2], {
  ...unknown,
  consent_mode: "revoked",
  revoked_at_utc: time("00"),
});
const stopped = edit(revoked, 2, {
  sent_at_utc: "",
  evidence_status: "unsupported",
});
const warning = audit(stopped, t);
const crossingRevocation = edit(l, [1, 2], {
  consent_mode: "revoked",
  revoked_at_utc: time("00"),
  read_at_utc: "",
  sent_at_utc: "2030-02-01T02:59:59.999999Z",
});
const inFlight = audit(crossingRevocation);
assert.equal(inFlight.status, "stop");
assert.equal(inFlight.unauthorized_sends, 0);
assert.equal(inFlight.unauthorized_receipts, 2);
assert.equal(
  audit(edit(crossingRevocation, 1, { sent_at_utc: time("00") }))
    .unauthorized_sends,
  1,
);
assert.equal(warning.status, "stop");
assert.equal(warning.unauthorized_sends, 1);
assert.equal(warning.unauthorized_receipts, 0);
assert.equal(warning.unsupported, 1);
assert.equal(warning.control.unknown, 1);
assert.equal(warning.all.pairs, 0);
assert.equal(
  audit(
    edit(l, [1, 2], {
      ...unknown,
      evidence_status: "unsupported",
      sent_at_utc: "",
    }),
  ).unsupported,
  1,
);
const browse = audit(
  edit(l, [1, 2], { intent: "browse", consent_mode: "browse" }),
  t,
);
assert.equal(browse.unauthorized_receipts, 2);
assert.equal(browse.unauthorized_sends, 2);
assert.equal(browse.status, "stop");
assert.equal(browse.negative, 1);
assert.equal(browse.control_receipts, 2);
const u = audit(edit(l, [1, 2], unknown), t);
assert.equal(u.matched, 1);
assert.equal(u.aligned.one_valid_only.complete_pairs, 0);
assert.equal(u.aligned.one_valid_only.delta_pp, null);
assert.deepEqual(u.aligned.one_valid_only.missingness_bounds_pp, [-100, 100]);
const privateLedger = l
  .replaceAll("Q", "private")
  .replaceAll("t1", "quoted")
  .replaceAll("example", '"private, ""quote"""');
assert(
  !/private|quoted|2030|100000/.test(
    JSON.stringify(audit(privateLedger, t.replaceAll("t1", "quoted"))),
  ),
);
const trial = {};
require("node:vm").runInNewContext(
  fs.readFileSync(path.resolve(__dirname, "../docs/markup-trial.js"), "utf8"),
  { window: trial },
);
for (const policy of ["adaptive", "visible"]) {
  const input = trial.MarkupTrial[policy],
    r = audit(input.ledger, input.reads);
  assert.deepEqual(
    [
      r.pairs,
      r.eligible,
      r.equal_starts,
      r.matched,
      r.negative,
      r.control_receipts,
    ],
    [14, 12, 10, 8, 2, 2],
  );
  assert.equal(r.issues.source, 2);
  assert.equal(r.issues.time, 2);
  assert.deepEqual(r.aligned.expired_receipts, {
    control: policy === "adaptive" ? 2 : 4,
    treatment: 4,
  });
  assert.deepEqual(r.all.expired_receipts, {
    control: policy === "adaptive" ? 3 : 5,
    treatment: 5,
  });
  assert.equal(
    r.aligned.one_valid_only.delta_pp,
    policy === "adaptive" ? 25 : 0,
  );
}
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "offerwatch-private-"));
try {
  const bin = path.join(dir, "tool.js");
  fs.copyFileSync(src, bin);
  const call = (...args) =>
    spawnSync(process.execPath, [bin, ...args], { cwd: dir, encoding: "utf8" });
  const send = (content) =>
    fs.writeFileSync(path.join(dir, "private.csv"), content);
  const cmd = () => call("private.csv");
  assert.deepEqual(JSON.parse(call("--demo").stdout), demo);
  send(stopped);
  const stop = cmd();
  assert.equal(stop.status, 3);
  assert.equal(JSON.parse(stop.stdout).status, "stop");
  for (const data of [
    "private",
    Buffer.from([255, 254]),
    Buffer.alloc(2097153),
  ]) {
    send(data);
    const result = cmd();
    assert.equal(result.status, 2);
    assert.equal(result.stdout, "");
    assert(!result.stderr.includes("private"));
  }
  send(ledger);
  fs.writeFileSync(path.join(dir, "trace.csv"), reads);
  const ok = call("private.csv", "trace.csv");
  assert.equal(ok.status, 0);
  assert.deepEqual(JSON.parse(ok.stdout), demo);
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}
console.log(
  "Paired timing audit verified clocks, evidence, consent, cohorts and standalone CLI.",
);
