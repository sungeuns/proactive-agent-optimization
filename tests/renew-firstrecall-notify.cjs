"use strict";
// Mocked worker registry. The separate live harness tests a real browser worker.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = fs.readFileSync(
  path.join(__dirname, "../optional/catch_renew_firstrecall_notify.js"),
  "utf8",
);

function model() {
  let t = 1000;
  const saved = new Map(),
    cards = new Map(),
    pending = new Map();
  const permission = { permission: "granted" };
  const logs = [];
  const host = {
    Notification: permission,
    caches: {
      open: async () => ({
        match: async (key) => saved.get(key.href)?.clone(),
        put: async (key, response) => saved.set(key.href, response),
      }),
    },
    navigator: {
      locks: {
        request: (k, fn) => {
          const p = (pending.get(k) || Promise.resolve()).then(fn);
          pending.set(
            k,
            p.catch(() => {}),
          );
          return p;
        },
      },
    },
    Response,
    URL,
    Date: { now: () => t },
    self: {
      location: { origin: "https://test.invalid" },
      registration: {
        getNotifications: async ({ tag }) =>
          cards.has(tag) ? [cards.get(tag)] : [],
        showNotification: async (title, opts) => {
          logs.push(opts.data.seq);
          const card = {
            title,
            ...opts,
            close() {
              if (cards.get(opts.tag) === card) cards.delete(opts.tag);
            },
          };
          cards.set(opts.tag, card);
        },
      },
    },
  };
  const apply = vm.runInNewContext(source + "\napplyFirstRecall", host);
  return { saved, cards, logs, apply, permission, set: (n) => (t = n) };
}

function sample() {
  return JSON.parse(
    fs.readFileSync(
      path.join(
        __dirname,
        "../results/measured/catch-renew-firstrecall-notify-cache.json",
      ),
      "utf8",
    ),
  );
}

function approved(b, now, policy, sent) {
  const recall = require("../tools/offerwatch_renew_firstrecall.js");
  if (policy === "consent") return true;
  if (policy === "missing") return false;
  const agent = recall.create({ ...b, clock: () => now, fresh: 500 });
  const packet = policy === "old" ? b.before : b.after;
  if (agent.receive(packet).state !== "taken") return false;
  return policy !== "record" || !sent.has(b.ticket);
}

async function replay(rows, storage, policy) {
  const recall = require("../tools/offerwatch_renew_firstrecall.js");
  const profile = model();
  const yes = () => true;
  const grant = (b) => ({ seq: 1, until: b.end, krw: 110000 });
  const sent = new Set();
  for (const b of rows) {
    const r = await profile.apply(b.ticket, grant(b), yes);
    assert(r.requested);
    sent.add(b.ticket);
  }
  profile.set(1150);
  for (const b of rows) {
    const agent = recall.create({ ...b, clock: () => 1150 });
    if (agent.receive(b.after).state === "revoked")
      await profile.apply(b.ticket, { seq: 2, krw: null, until: b.end }, yes);
  }
  assert.equal(profile.cards.size, 2);
  if (storage !== "kept") profile.saved.clear();
  if (storage === "lost") profile.cards.clear();
  const now = policy === "late" ? 1700 : 1150;
  profile.set(now);
  const counts = { revoked: 0, alreadyShown: 0, remaining: 0 };
  for (const [i, b] of rows.entries()) {
    const allow = () => approved(b, now, policy, sent);
    const reply = await profile.apply(b.ticket, grant(b), allow);
    if (reply.requested) counts[i < 2 ? "alreadyShown" : "revoked"]++;
  }
  counts.remaining = profile.cards.size;
  return counts;
}

async function cacheReport() {
  const fixture = sample();
  const result = {};
  for (const fmt of ["html", "json"]) {
    const rows = fixture[fmt];
    const oneSeen = new Set(["R0"]);
    assert.deepEqual(
      rows.map((b) => approved(b, 1150, "record", oneSeen)),
      [false, true, false, false],
    );
    assert(
      !approved({ ...rows[1], after: rows[0].after }, 1150, "record", oneSeen),
    );
    assert(!approved(rows[1], 1650, "record", oneSeen));
    assert.deepEqual(
      rows.map((r) => r.ticket),
      ["R0", "R1", "R2", "R3"],
    );
    const output = {};
    for (const storage of ["kept", "registry", "lost"]) {
      for (const policy of [
        "consent",
        "old",
        "current",
        "missing",
        "late",
        "record",
      ]) {
        const r = await replay(rows, storage, policy);
        const count =
          storage === "kept"
            ? 0
            : ["consent", "old"].includes(policy)
              ? 4
              : policy === "current"
                ? 2
                : 0;
        const n = storage !== "lost" ? Math.max(2, count) : count;
        assert.deepEqual(r, {
          revoked: Math.max(0, count - 2),
          alreadyShown: Math.min(count, 2),
          remaining: n,
        });
        output[storage + "/" + policy] = r;
      }
    }
    result[fmt] = output;
  }
  assert.deepEqual(result.html, result.json);
  return result;
}

async function main() {
  const report = await cacheReport();
  if (process.argv[2] === "--observed") {
    console.log(JSON.stringify(report, null, 2));
    return;
  }
  assert.deepEqual(
    report,
    JSON.parse(
      fs.readFileSync(
        path.join(
          __dirname,
          "../results/catch-renew-firstrecall-notify-cache.json",
        ),
        "utf8",
      ),
    ),
  );
  const h = model(),
    yes = () => true,
    event = (seq, krw = 87000, until = 1500) => ({ seq, krw, until });
  for (const slot of [
    "",
    "x/y",
    "x\n",
    ".".repeat(2),
    true,
    "x".repeat(65),
    null,
  ]) {
    await assert.rejects(h.apply(slot, event(1), yes), /slot/);
  }
  for (const e of [
    false,
    undefined,
    {},
    [],
    event(true),
    event(1, 0),
    event(0),
    event(1, Infinity),
    event(2, 1, -1),
    event(1, Number.MAX_SAFE_INTEGER + 1),
    { ...event(1), url: "x" },
  ]) {
    await assert.rejects(h.apply("S", e, yes), /decision/);
  }
  assert.equal(h.saved.size, 0);
  const show = await h.apply("S", event(1), yes);
  assert.equal(show.status, "listed");
  assert.equal((await h.apply("S", event(1), yes)).action, "repeat");
  const conflict = await h.apply("S", event(1, 86000), yes);
  assert.equal(conflict.action, "conflict");
  assert.equal(h.cards.size, 0);
  assert.equal((await h.apply("S", event(1), yes)).requested, false);
  await h.apply("S", event(2), yes);
  await h.apply("B", event(1), yes);
  h.permission.permission = "denied";
  assert.equal((await h.apply("S", event(3, null), yes)).status, "unavailable");
  assert.equal(h.cards.size, 2);
  h.permission.permission = "granted";
  assert.equal((await h.apply("S", null, yes)).closed, 1);
  assert.equal(h.cards.size, 1);
  assert.equal((await h.apply("S", event(2), yes)).action, "old");
  assert.equal((await h.apply("S", event(4), () => 1)).requested, false);
  assert.equal(
    (
      await h.apply("S", event(5), () => {
        h.set(1500);
        return true;
      })
    ).requested,
    false,
  );
  assert.equal((await h.apply("B", null, yes)).closed, 1);
  assert.deepEqual(h.logs, [1, 2, 1]);
  const stale = model();
  stale.saved.set(
    "https://test.invalid/.offerwatch/recall/A",
    new Response("{}"),
  );
  await assert.rejects(stale.apply("A", event(1), yes), /decision/);
  assert.equal(stale.cards.size, 0);
  let runs = 0;
  async function permute(prefix, left) {
    if (left.length) {
      for (const [i, n] of left.entries())
        await permute(
          [...prefix, n],
          left.filter((_, k) => i !== k),
        );
      return;
    }
    const trial = model();
    await Promise.all(
      prefix.map((n) =>
        trial.apply("A", event(n, n % 2 === 0 ? null : 88000), yes),
      ),
    );
    assert.equal(trial.cards.size, 0);
    assert.equal((await trial.apply("A", event(5), yes)).action, "old");
    assert.deepEqual(
      trial.logs,
      trial.logs.filter((v, i, a) => !i || a[i - 1] < v),
    );
    runs++;
  }
  await permute([], [1, 2, 3, 4, 5, 6]);
  assert.equal(runs, 720);
  console.log(
    "FirstRecall notification helper passed",
    runs,
    "arrival permutations, validation, conflicting updates, consent, permission, damaged state and expiration",
  );
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
