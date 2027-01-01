"use strict";

/**
 * Local, synchronous scheduling for one consenting user, shop, currency and
 * delivery scope. Input order breaks ties. The host supplies the clock (0..67)
 * and checks consent, identity and freshness again before quoting or displaying.
 *
 * const b = create([{id: "A", cap: 10000}], "fresh8");
 * const ids = b.select(0);  // one public read, at most 16 IDs
 * const jobs = b.choose(0, [{id:"A", unit:9000, low:9200, revision:"v1"}]);
 * const matches = b.accept(0, [{id:"A", total:9600}]); // private, no sending
 * b.withdraw("A"); b.stats();
 *
 * Select once per elapsed clock tick. Stop on an empty selection. One new
 * quote token arrives per tick, including tick 0. Limits on unspent tokens:
 * one = 1, burst4 = 4, burst8 = fresh8 = 8. fresh8 prioritizes new/lower
 * floors, then larger headroom. Other modes rotate in enrollment order.
 *
 * low is a guaranteed lower bound on delivered total, in integer minor units.
 * revision (string, nonnegative integer or [epoch, boolean]) guarantees an
 * immutable additive fee for this item and scope. Only failed quotes teach it.
 * Use a distinct revision if that guarantee ends. No hidden totals in choose.
 * Missing rows are unknown. Pass [] to choose or accept on a missing reply.
 * A malformed receipt rejects that batch. A withdrawn watch never matches.
 * Reservations are charged before I/O. Missing receipts never refund a token.
 * Skipped clock ticks earn tokens without rotating the unread public queue.
 * No network, durable state, checkout or display. Never serialize user caps
 * to the shop. Run only one instance per scope for this 68-tick experiment.
 */
(() => {
  const capacities = Object.freeze({ one: 1, burst4: 4, burst8: 8, fresh8: 8 });
  const valid = (ok) => {
    if (!ok) throw new TypeError("Invalid Doorway input or step");
  };
  const amount = (x) => Number.isSafeInteger(x) && x >= 0 && !Object.is(x, -0);
  const label = (id) =>
    amount(id) || (typeof id === "string" && id.length > 0 && id.length <= 128);
  function version(v) {
    valid(
      label(v) ||
        (Array.isArray(v) &&
          v.length === 2 &&
          amount(v[0]) &&
          typeof v[1] === "boolean"),
    );
    return Array.isArray(v) ? JSON.stringify([v[0], v[1]]) : JSON.stringify(v);
  }
  function fields(obj, names) {
    valid(
      obj &&
        Object.getPrototypeOf(obj) === Object.prototype &&
        Reflect.ownKeys(obj).length === names.length &&
        names.every(
          (k) => Object.getOwnPropertyDescriptor(obj, k)?.value !== undefined,
        ),
    );
  }
  function create(watches, mode = "one") {
    valid(typeof mode === "string" && Object.hasOwn(capacities, mode));
    valid(Array.isArray(watches) && watches.length > 0);
    const n = watches.length,
      items = new Map();
    for (const w of watches) {
      fields(w, ["id", "cap"]);
      const { id, cap } = w;
      valid(label(id) && amount(cap) && !items.has(id));
      items.set(id, {
        id,
        cap,
        index: items.size,
        fees: new Map(),
        previous: new Map(),
      });
    }
    const ring = [...items.keys()];
    let tick = -1,
      reads = 0,
      carts = 0,
      peak = 0,
      tokens = 0,
      first = 0,
      nextQuote = 0;
    let selected = null,
      reserved = null;
    function select(t) {
      valid(
        amount(t) &&
          t > tick &&
          t < 68 &&
          selected === null &&
          reserved === null,
      );
      tokens = Math.min(capacities[mode], tokens + t - tick, 68 - carts);
      tick = t;
      if (!items.size || carts === 68) return [];
      selected = new Set();
      for (let i = 0; i < n && selected.size < 16; i++) {
        const index = (first + i) % n;
        if (items.has(ring[index])) selected.add(ring[index]);
      }
      first = (items.get([...selected].at(-1)).index + 1) % n;
      reads++;
      return [...selected];
    }
    function choose(t, rows) {
      valid(
        t === tick &&
          selected !== null &&
          Array.isArray(rows) &&
          rows.length <= selected.size,
      );
      const seen = new Set(),
        candidates = [],
        observed = [];
      for (const row of rows) {
        fields(row, ["id", "unit", "low", "revision"]);
        const { id, unit, low, revision } = row;
        valid(
          selected.has(id) &&
            !seen.has(id) &&
            amount(unit) &&
            amount(low) &&
            low >= unit,
        );
        seen.add(id);
        const item = items.get(id);
        if (!item) continue;
        const key = version(revision);
        const fee = item.fees.get(key);
        const floor = fee === undefined ? low : unit + fee;
        valid(amount(floor) && floor >= low);
        const prior = item.previous.get(key);
        observed.push({ item, key, floor });
        if (floor <= item.cap) {
          candidates.push({
            item,
            key,
            unit,
            floor,
            fresh: prior === undefined || floor < prior,
            slack: item.cap - floor,
            rank: (item.index - nextQuote + n) % n,
          });
        }
      }
      for (const { item, key, floor } of observed)
        item.previous.set(key, floor);
      candidates.sort((a, b) => {
        if (mode === "fresh8") {
          if (a.fresh !== b.fresh) return a.fresh ? -1 : 1;
          if (a.slack !== b.slack) return b.slack - a.slack;
        }
        return a.rank - b.rank;
      });
      selected = null;
      reserved = new Map();
      for (const job of candidates.slice(0, tokens)) {
        const { id, index } = job.item;
        reserved.set(id, job);
        nextQuote = (index + 1) % n;
      }
      carts += reserved.size;
      tokens -= reserved.size;
      peak = Math.max(peak, reserved.size);
      return [...reserved.keys()];
    }
    function accept(t, receipts) {
      valid(t === tick && reserved !== null);
      const batch = reserved;
      // Consume the entire response opportunity, including malformed batches.
      reserved = null;
      valid(Array.isArray(receipts) && receipts.length <= batch.size);
      const totals = new Map();
      for (const receipt of receipts) {
        fields(receipt, ["id", "total"]);
        const { id, total } = receipt;
        valid(batch.has(id) && !totals.has(id) && amount(total));
        const { floor, item, key, unit } = batch.get(id);
        valid(
          total >= floor &&
            (!item.fees.has(key) || total - unit === item.fees.get(key)),
        );
        totals.set(id, total);
      }
      const matches = [];
      for (const [id, { item, key, unit }] of batch) {
        if (!items.has(id) || !totals.has(id)) continue;
        const total = totals.get(id);
        if (total <= item.cap) {
          items.delete(id);
          matches.push({ id, total, tick });
        } else item.fees.set(key, total - unit);
      }
      return matches;
    }
    function withdraw(id) {
      const removed = items.delete(id);
      if (removed && reserved?.has(id)) {
        // A late reply is consumed but cannot re-activate this watch.
        const { item } = reserved.get(id);
        item.fees.clear();
        item.previous.clear();
      }
      return removed;
    }
    const stats = () => ({
      tick,
      reads,
      carts,
      tokens,
      peak,
      pending: items.size,
    });
    return Object.freeze({ select, choose, accept, withdraw, stats });
  }
  const api = Object.freeze({ create });
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else globalThis.DoorwayBudget = api;
})();
