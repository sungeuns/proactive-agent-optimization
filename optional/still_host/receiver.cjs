"use strict";
// Private SQLite, authenticated latest publication, fixed one-unit guest terms.
// The caller must discard any prior view on missing input, errors or rollback.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const R = require("../../tools/rung.js");
const { watch } = require("../../tools/stamp_agent.cjs");
const digest = (s) => createHash("sha256").update(s).digest("hex");
const equal = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const method = "rung-1/totalJSON/500";
const opt = R.parse(method);

function parse(text) {
  assert(typeof text === "string" && text.length <= 500000);
  const d = JSON.parse(text);
  const { nonce, complete, offer, changed } = d;
  assert(JSON.stringify({ nonce, complete, offer, changed }) === text);
  assert(
    typeof nonce === "string" &&
      /^[a-f0-9]{32}$/.test(nonce) &&
      typeof complete === "boolean",
  );
  const [, , market, rev, at, end, rows] = R.decode(offer, opt);
  assert(
    Array.isArray(changed) &&
      changed.length === rows.length &&
      changed.every((n) => Number.isSafeInteger(n) && n >= 1 && n <= rev),
  );
  return { nonce, complete, offer, changed, market, rev, at, end, rows };
}

function follows(prev, now) {
  if (
    !now.complete ||
    prev.nonce !== now.nonce ||
    !equal(prev.market, now.market) ||
    now.end !== prev.end ||
    now.at > Date.now() ||
    prev.rows.length !== now.rows.length
  )
    return false;
  if (now.rev === prev.rev) return equal(prev, now);
  return (
    now.rev > prev.rev &&
    now.at > prev.at &&
    prev.rows.every(
      (row, i) =>
        row[0] === now.rows[i][0] &&
        (now.changed[i] > prev.rev ||
          (prev.changed[i] === now.changed[i] && equal(row, now.rows[i]))),
    )
  );
}

function processLocal(db, text, mode) {
  const latest = parse(text);
  db.exec("BEGIN IMMEDIATE");
  try {
    const anchor = db.prepare("SELECT * FROM edition WHERE slot=1").get();
    const original = parse(anchor.original);
    const last = parse(anchor.head);
    // This is a separate, current seller assertion. A persisted high-water mark
    // alone cannot rule out an update the host has never seen.
    const authority = db.prepare("SELECT revision FROM authority WHERE slot=1");
    const live = () => authority.get()?.revision === latest.rev;
    const ok =
      original.complete &&
      live() &&
      follows(original, latest) &&
      follows(last, latest);
    const byItem = new Map(original.rows.map(([sku], i) => [sku, i]));
    if (ok) db.prepare("UPDATE edition SET head=? WHERE slot=1").run(text);
    const finish = db.prepare(
      "UPDATE grants SET pending=NULL WHERE id=? AND pending=?",
    );
    const put = db.prepare("INSERT INTO inbox VALUES (?,?,?,?,?)");
    const list = db.prepare(
      `SELECT g.*,r.nonce,r.receipt,r.config,r.saved FROM grants g
       JOIN receipts r USING(id) ORDER BY g.id`,
    );
    // Validate the actual grant, completion, original offer and issue token
    // even after consuming the queue entry. An inbox row alone is not a grant.
    function current(g, now) {
      if (
        !ok ||
        g.revoked !== 0 ||
        g.nonce !== original.nonce ||
        g.receipt !== digest(original.offer) ||
        g.policy !== g.config ||
        g.checkpoint !== g.saved
      )
        return null;
      const c = JSON.parse(g.policy);
      const { state: s } = watch(c, JSON.parse(g.checkpoint)).snapshot();
      const m = s.memory,
        i = byItem.get(c.item);
      if (
        c.localId !== g.id ||
        c.method !== method ||
        !equal(c.market, original.market) ||
        g.campaign !== c.market[1] ||
        !s.done ||
        s.spent !== 1 ||
        !m ||
        i === undefined ||
        m.rev !== original.rev ||
        m.at !== original.at ||
        m.end !== original.end ||
        m.fingerprint !== digest(JSON.stringify(original.offer)) ||
        m.unit !== original.rows[i][1] ||
        !R.matches(opt, original.rows[i], m.unit + m.fee) ||
        m.feeAt < m.at ||
        (latest.rev > m.rev && latest.at < m.feeAt) ||
        now < s.last
      )
        return null;
      const deadline = Math.min(
        c.until,
        m.end,
        m.at + c.maxAge,
        m.feeAt + c.feeAge,
      );
      if (now >= deadline || !equal(latest.rows[i], original.rows[i]))
        return null;
      if (mode === "whole" && latest.offer !== original.offer) return null;
      if (mode === "continuous" && latest.changed[i] > m.rev) return null;
      return [g.id, c.item, m.unit + m.fee, now, deadline];
    }
    let added = 0,
      dropped = 0;
    for (const g of list.all()) {
      if (g.pending === null) continue;
      const candidate = g.pending === g.receipt && current(g, Date.now());
      if (candidate) {
        put.run(...candidate);
        added++;
      } else dropped++;
      assert.equal(finish.run(g.id, g.pending).changes, 1);
    }
    db.exec("COMMIT");
    // Check any already delivered rows, too. Keep old rows private if the
    // publication or approval changed while the host was down.
    const readAt = Date.now(),
      visible = [];
    const privateRows = new Map(
      db
        .prepare("SELECT * FROM inbox")
        .all()
        .map((r) => [r.id, r]),
    );
    for (const g of live() ? list.all() : []) {
      const kept = privateRows.get(g.id);
      if (!kept || kept.accepted > readAt) continue;
      const valid = current(g, readAt);
      if (
        valid &&
        kept.item === valid[1] &&
        kept.total === valid[2] &&
        kept.deadline === valid[4]
      )
        visible.push(g.id);
    }
    return { ok, added, dropped, readAt, visible };
  } catch (e) {
    if (db.isTransaction) db.exec("ROLLBACK");
    throw e;
  }
}
function recover(db, text) {
  return processLocal(db, text, "continuous");
}
function controlForLab(db, text, mode) {
  assert(["whole", "rounded"].includes(mode) && process.cwd() === "/tmp/lab");
  return processLocal(db, text, mode);
}
module.exports = { recover, controlForLab };
