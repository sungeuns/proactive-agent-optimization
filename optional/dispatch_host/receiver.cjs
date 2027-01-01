"use strict";
// Single writer, trusted local SQLite and authenticated, current Rung input.
// Only the public offer is shared. Each grant has a separate, one-use cart.
const { createHash } = require("node:crypto");
const assert = require("node:assert/strict");
const { watch, prepare } = require("../../tools/stamp_agent.cjs");
const method = "rung-1/totalJSON/500";

function receiver({
  db,
  campaign,
  durable,
  immediate = false,
  cart,
  afterSave = () => {},
}) {
  assert(
    typeof durable === "boolean" &&
      typeof immediate === "boolean" &&
      !(immediate && durable) &&
      typeof cart === "function",
  );
  const write = db.prepare(
    "UPDATE grants SET checkpoint=?, pending=? WHERE id=? AND revoked=0",
  );
  const list = db.prepare("SELECT * FROM grants WHERE campaign=? ORDER BY id");
  const allowed = db.prepare("SELECT revoked FROM grants WHERE id=?");
  const cancel = db.prepare("UPDATE grants SET pending=NULL WHERE id=?");
  const post = db.prepare("INSERT INTO inbox VALUES (?,?,?,?,?)");
  const active = (id) => allowed.get(id).revoked === 0;
  const current = (s, c, now) =>
    now >= s.last &&
    now < Math.min(c.until, s.memory.end, s.memory.at + c.maxAge);
  let busy = false;

  return async function receive(text) {
    assert(!busy);
    busy = true;
    try {
      const offer = prepare(text, method);
      const digest = createHash("sha256").update(text).digest("hex");
      const result = { counts: {}, delivered: 0, dropped: 0 };
      const queue = new Map();
      for (const g of list.all(campaign)) {
        const id = g.id;
        if (!active(id)) {
          if (g.pending) {
            cancel.run(id);
            result.dropped++;
          }
          continue;
        }
        const c = JSON.parse(g.policy);
        assert(
          c.localId === id && c.market[1] === campaign && c.method === method,
        );
        const saved = g.checkpoint ? JSON.parse(g.checkpoint) : undefined;
        const agent = watch(c, saved);
        if (g.pending) {
          assert(durable && saved.state.done);
          if (digest === g.pending && current(saved.state, c, Date.now())) {
            queue.set(id, [c, saved.state]);
          } else {
            cancel.run(id);
            result.dropped++;
          }
        }
        const status = await agent.accept({
          offer,
          signal: new AbortController().signal,
          save(snapshot) {
            const pending = durable && snapshot.state.done ? digest : null;
            assert.equal(
              write.run(JSON.stringify(snapshot), pending, id).changes,
              1,
            );
            afterSave(id, snapshot.state.done);
          },
          quote(request, signal) {
            signal.throwIfAborted();
            assert(active(id) && Date.now() < request.before);
            return cart(id, request, signal);
          },
          report(notice, signal) {
            signal.throwIfAborted();
            const s = agent.snapshot().state;
            assert(
              s.done &&
                notice.localId === id &&
                notice.total === s.memory.unit + s.memory.fee,
            );
            if (immediate) {
              const now = Date.now();
              if (active(id) && current(s, c, now)) {
                post.run(id, c.item, notice.total, now, notice.before);
                result.delivered++;
              } else result.dropped++;
            } else queue.set(id, [c, s]);
          },
        });
        result.counts[status] = (result.counts[status] ?? 0) + 1;
      }
      // A retried identical offer may release pending work. Clearing the mark
      // and inserting the private local inbox row must be a single operation.
      db.exec("BEGIN IMMEDIATE");
      try {
        for (const [id, [c, s]] of queue) {
          const now = Date.now();
          if (active(id) && current(s, c, now)) {
            const m = s.memory;
            post.run(
              id,
              c.item,
              m.unit + m.fee,
              now,
              Math.min(c.until, m.end, m.at + c.maxAge),
            );
            result.delivered++;
          } else result.dropped++;
          cancel.run(id);
        }
        db.exec("COMMIT");
      } catch (err) {
        if (db.isTransaction) db.exec("ROLLBACK");
        throw err;
      }
      return result;
    } finally {
      busy = false;
    }
  };
}
module.exports = { receiver };
