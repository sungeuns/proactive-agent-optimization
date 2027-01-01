"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const inbox = require("../tools/offerwatch_renew_inbox.js");

const file = (name) => path.join(__dirname, "../examples/renew-inbox", name);
const read = (name) => fs.readFileSync(file(name), "utf8");
const shop = read("shop.csv");
const privateCsv = read("watch.csv");
const publicText = read("public.json");
const [page, patch] = JSON.parse(publicText);
const now = 1767571205000,
  revision = 1767571200100,
  until = 1767657600000;
const pending = ["WX-103", "WX-104", "WX-105", "WX-107", "WX-108"];
const picks = ["WX-105", "WX-104", "WX-103", "WX-102", "WX-101"];
const cli = path.join(__dirname, "../tools/offerwatch_renew_inbox.cjs");
const publish = ["publish", String(until), ...pending];
const review = [
  "review",
  file("public.json"),
  String(now),
  "5",
  "amend",
  "--allow-local",
];
const editReview = (index, replacement) =>
  review.map((value, i) => (i === index ? replacement : value));
let calls = 0;
function run(argv, input, fail = false) {
  // File descriptors reproduce redirected CLI input even in hosts without IPC sockets.
  const dir = fs.mkdtempSync(
    path.join(require("node:os").tmpdir(), "offerwatch-test-"),
  );
  const files = ["in", "out", "err"].map((name) => path.join(dir, name));
  const stdio = [];
  let result;
  try {
    fs.writeFileSync(files[0], input);
    for (const [i, name] of files.entries())
      stdio.push(fs.openSync(name, i ? "w" : "r"));
    result = spawnSync(process.execPath, [cli, ...argv], {
      stdio,
      timeout: 5000,
    });
    assert.ifError(result.error);
    result.stdout = fs.readFileSync(files[1], "utf8");
    result.stderr = fs.readFileSync(files[2], "utf8");
  } finally {
    for (const fd of stdio) fs.closeSync(fd);
    for (const name of files) fs.rmSync(name, { force: true });
    fs.rmdirSync(dir);
  }
  calls++;
  assert.equal(result.status, fail ? 2 : 0);
  if (fail) {
    assert.equal(result.stdout, "");
    assert.match(result.stderr, /^보류[^\n]*\n$/);
    assert.doesNotMatch(
      result.stderr,
      /WX-|1767|100000|private|\.csv|\.json|@/,
    );
  } else assert.equal(result.stderr, "");
  return result.stdout;
}

assert.equal(run(publish, shop), publicText);
assert.deepEqual(inbox.publish(shop, until, pending), { page, patch });
assert.deepEqual(
  inbox.publish("\ufeff" + shop.replaceAll("\n", "\r\n"), until, pending),
  { page, patch },
);
const lines = shop.trimEnd().split("\n");
assert.deepEqual(
  inbox.publish(
    [lines[0], ...lines.slice(1).reverse()].join("\n"),
    until,
    pending,
  ),
  { page, patch },
);
const local = (
  at = now,
  limit = 5,
  input = privateCsv,
  change = patch,
  base = page,
  consent = true,
) => inbox.review(base, change, input, at, limit, consent);
const amended = local(),
  waiting = local(now, 5, privateCsv, null);
assert.deepEqual(amended, {
  check: picks,
  decisions: [
    ["WX-101", "verify", 95000],
    ["WX-102", "verify", 94900],
    ["WX-103", "verify", 94800],
    ["WX-104", "verify", 94700],
    ["WX-105", "verify", 94600],
    ["WX-106", "duplicate", 94500],
    ["WX-107", "duplicate", 94400],
    ["WX-108", "unknown", 94300],
  ],
  revision,
  until,
  sent: 0,
  orders: 0,
});
assert.deepEqual(waiting, {
  ...amended,
  check: picks.slice(3),
  decisions: amended.decisions.map(([key, reason, unit]) => [
    key,
    pending.includes(key) ? "waiting" : reason,
    unit,
  ]),
});
for (const [mode, expected] of [
  ["wait", waiting],
  ["amend", amended],
]) {
  const stdout = run(editReview(4, mode), privateCsv);
  assert.equal(stdout, JSON.stringify(expected) + "\n");
  // Output is a private report containing the local SKUs, never a public upload.
  assert.doesNotMatch(
    stdout,
    /1767225600250|1767398405000|100000|cap_krw|last_alert_ms/,
  );
}
assert.doesNotMatch(
  publicText,
  /1767225600250|1767398405000|100000|cap_krw|last_alert_ms/,
);

const full = inbox.publish(shop, until);
assert.equal(full.patch, null);
assert.deepEqual(local(now, 5, privateCsv, null, full.page), amended);
for (const at of [revision, until - 1]) assert.deepEqual(local(at), amended);
for (const at of [
  revision - 1,
  until,
  until + 1,
  NaN,
  true,
  String(now),
  now + 0.5,
])
  assert.throws(() => local(at));
for (const denied of [0, 1, "true", null, false, {}])
  assert.throws(() => local(now, 5, privateCsv, patch, page, denied));
for (const bad of [0, -1, 1.1, 6, Infinity, true, "2"])
  assert.throws(() => local(now, bad));
for (let limit = 1; limit <= 5; limit++) {
  const result = local(now, limit);
  assert.deepEqual(result.check, picks.slice(0, limit));
  assert.equal(
    result.decisions.filter(([, why]) => why === "limit").length,
    5 - limit,
  );
  assert.equal(result.orders + result.sent, 0);
}

const header = privateCsv.split("\n")[0];
const first = privateCsv.split("\n")[1];
const one = (sku, since, cap, alert = 0) =>
  [header, [sku, since, cap, alert].join(",")].join("\n");
const stamp = 1767484800000;
for (const [line, reason] of [
  [one("WX-101", stamp, 95000), "early"],
  [one("WX-101", stamp - 1, 95000), "verify"],
  [one("WX-101", stamp - 1, 94999), "budget"],
  [one("WX-101", stamp - 1, 95000, stamp), "duplicate"],
  [one("WX-101", stamp - 1, 95000, stamp - 1), "verify"],
  [one("WX-108", stamp - 1, 95000), "unknown"],
  [one("WX-999", stamp - 1, 95000), "absent"],
]) {
  const result = local(now, 5, line);
  assert.equal(result.decisions[0][1], reason);
  assert.deepEqual(result.check, reason === "verify" ? ["WX-101"] : []);
  if (reason === "absent") assert.equal(result.decisions[0][2], null);
}
const cheaperPast = structuredClone(page);
cheaperPast[4][0][4] = 95000;
assert.equal(
  local(now, 5, privateCsv, patch, cheaperPast).decisions[0][1],
  "price",
);

// Both patch and page must match the expected revision and pending sequence.
for (const edit of [
  (b) => b[1]--,
  (b) => b[2]--,
  (b) => b[3].push("DUMMY"),
  (b) => b[4].pop(),
  (b) => b[4].push(b[4][0]),
  (b) => b[4][0][2]--,
  (b) => (b[4][2][0] = "OTHER"),
  (b) => (b[4][0][3] = revision + 1),
  (_, a) => (a[0] = "amend2"),
  (_, a) => a[1]++,
  (_, a) => a[2]++,
  (_, a) => a[3].pop(),
  (_, a) => a[3].reverse(),
  (_, a) => (a[3][1][0] = "OTHER"),
  (_, a) => (a[3][0][1] = revision + 1),
  (_, a) => (a[3][0][2] = 0),
  (_, a) => a[3][0].push("extra"),
]) {
  const [b, a] = structuredClone([page, patch]);
  edit(b, a);
  assert.throws(() => local(now, 5, privateCsv, a, b));
}
assert.throws(() => local(now, 5, privateCsv, patch, full.page));
const digest = require("node:crypto")
  .createHash("sha256")
  .update(JSON.stringify([page, patch]))
  .digest("hex");
assert.equal(publicText, JSON.stringify([page, patch, digest]) + "\n");
const foreign = inbox.publish(
  shop
    .replaceAll("WX-101", "OTHER")
    .replace(
      "WX-108,1767484800000,1767484800100,120000,94300",
      "WX-108,1767484800000,1767484800100,120000,120000",
    ),
  until,
  pending,
);
assert.notDeepEqual(foreign.patch, patch);
const tmp = fs.mkdtempSync(
  path.join(require("node:os").tmpdir(), "inbox-mismatch-"),
);
const mixed = path.join(tmp, "mixed.json");
try {
  for (const bad of [
    [page, foreign.patch, digest],
    [foreign.page, patch, digest],
    [page, patch],
    [page, patch, digest.slice(0, -1)],
  ]) {
    fs.writeFileSync(mixed, JSON.stringify(bad));
    run(editReview(1, mixed), privateCsv, true);
  }
} finally {
  fs.rmSync(mixed, { force: true });
  fs.rmdirSync(tmp);
}

for (const input of [
  "",
  privateCsv,
  lines.slice(0, 9).join("\n"),
  lines.slice(0, -1).join("\n"),
  [...lines, lines[1]].join("\n"),
  shop.replace("WX-101", "ALT"),
  shop.replace("120000,95000", "94999,95000"),
  shop.replace("95000", "0"),
  shop.replace("1767225600100", "1767225599999"),
  shop.replaceAll("1767225600100", "1767312000000"),
  shop.replace("WX-101", "user@example.invalid"),
  shop.replace("95000", "095000"),
])
  assert.throws(() => inbox.publish(input, until));
for (const keys of [["OTHER"], [pending[0], pending[0]], null, ["wx-103"]])
  assert.throws(() => inbox.publish(shop, until, keys));
assert.throws(() => inbox.publish(shop, revision));
for (const input of [
  "",
  shop,
  privateCsv.trimEnd() + "\n" + first,
  one("user@example.invalid", 1, 1),
  one("A", now, 1),
  one("A", 1, 0),
  one("A", 1, 100000000000),
  one("A", 1, "1.5"),
  one("A", 1, "0001"),
  one("A", 3, 1, 2),
  one("A", 1, 1, now),
  [header, ...Array.from({ length: 101 }, (_, i) => "K" + i + ",1,1,0")].join(
    "\n",
  ),
])
  assert.throws(() => local(now, 5, input));

for (const argv of [
  review.slice(0, -1),
  editReview(5, "--deny"),
  editReview(4, "send"),
  editReview(1, file("shop.csv")),
  editReview(1, file("missing.json")),
  editReview(2, String(until)),
  editReview(2, String(revision - 1)),
  editReview(2, "+" + now),
  editReview(3, "6"),
  editReview(3, "01"),
  [...review, "another"],
  ["publish", String(until)],
])
  run(argv, privateCsv, true);
for (const input of [
  "",
  one("private@example.invalid", 1, 1),
  Buffer.from([0x80]),
  Buffer.alloc(524289, 65),
])
  run(review, input, true);
run([...publish, pending[0]], shop, true);
console.log(
  "PASS inbox public fixture, private wait/amend, consent, timing, budget, duplicates, catalog mismatch and malformed inputs (" +
    calls +
    " CLI runs)",
);
