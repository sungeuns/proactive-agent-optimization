"use strict";
const { evaluate, validate, makeHint } = require("@sungeuns/offerwatch");
const {
  now,
  token,
  number,
  scope,
  requireValue,
  feed,
  atomic,
} = require("./state.cjs");
const { binding } = require("./binding.cjs");

function watch(db, env) {
  const { resource, subject, event: eventName } = binding(env);
  const { merchant, sku } = resource
    ? { merchant: null, sku: subject }
    : scope(env);
  const rule = env.OW_RULE ?? (resource ? "state" : "price");
  requireValue(
    resource ? rule === "state" : rule === "price" || rule === "restock",
  );
  requireValue(rule !== "restock" || env.OW_SOURCE === "woocommerce");
  const id = token(env.OW_WATCH_ID);
  const get = () => db.prepare("SELECT * FROM grants WHERE id=?").get(id);
  const receipt = () => db.prepare("SELECT * FROM inbox WHERE id=?").get(id);
  function enroll() {
    const ceiling = rule === "price" ? number(env.OW_CEILING) : null;
    const target = resource ? token(env.OW_TARGET) : null;
    requireValue(rule === "price" || env.OW_CEILING === undefined);
    requireValue(resource || env.OW_TARGET === undefined);
    const expires = number(env.OW_EXPIRES);
    return atomic(db, () => {
      requireValue(expires > now());
      db.prepare(
        "INSERT OR IGNORE INTO grants VALUES(?,?,?,?,?,0,0,'pending',?,?)",
      ).run(id, merchant, sku, ceiling, expires, rule, target);
      const w = get();
      requireValue(
        w.merchant === merchant &&
          w.sku === sku &&
          w.expires === expires &&
          w.ceiling === ceiling &&
          w.rule === rule &&
          w.target === target,
      );
      return w.status;
    });
  }
  function revoke() {
    const r = db
      .prepare(
        "UPDATE grants SET status='revoked' WHERE id=? AND status IN ('pending','active')",
      )
      .run(id);
    return r.changes === 1;
  }
  function active(w) {
    return w && ["pending", "active"].includes(w.status) && w.expires > now();
  }
  function verifiedHint(event) {
    const { name, eventId, timestamp, data } = event;
    const record = { name, eventId, timestamp, data };
    requireValue(name === eventName && typeof timestamp === "string");
    if (resource) {
      requireValue(
        eventId === "resource-" + data.version &&
          data.subject === subject &&
          Number.isSafeInteger(data.version) &&
          data.version > 0 &&
          Object.keys(data).length === 2,
      );
    } else
      requireValue(
        validate(JSON.stringify(record), "hint").decision === "valid" &&
          data.sku === sku &&
          data.merchant === merchant &&
          eventId === "ow-" + data.version,
      );
    const age = now() - Date.parse(timestamp) / 1000;
    requireValue(age >= 0 && age < 300);
    return record;
  }
  function note(event) {
    const { data } = verifiedHint(event);
    return (
      db
        .prepare(
          "UPDATE grants SET announced=? WHERE id=? AND status IN ('pending','active') AND expires>? AND seen<? AND announced<?",
        )
        .run(data.version, id, now(), data.version, data.version).changes === 1
    );
  }
  function eligibleToRead() {
    const w = get();
    return active(w);
  }
  function commit(text, event) {
    if (!resource) requireValue(validate(text, "quote").decision === "valid");
    const quote = JSON.parse(text);
    if (resource)
      requireValue(
        quote.subject === subject &&
          Number.isSafeInteger(quote.valid_until) &&
          Object.keys(quote).length === 5,
      );
    else requireValue(quote.merchant === merchant && quote.sku === sku);
    return atomic(db, () => {
      const w = get(),
        latest = feed(db),
        clock = now();
      const { version, total, stock } = quote;
      if (!active(w) || w.expires <= clock)
        return { decision: "stop", reason: "inactive" };
      const pushed = event && verifiedHint(event);
      const matches = resource
        ? latest.upstream === quote.revision && latest.status === quote.status
        : latest.total === total && latest.stock === Number(stock);
      if (
        version !== latest.rev ||
        latest.priced !== version ||
        version < w.announced ||
        !matches ||
        quote.valid_until <= clock
      )
        return { decision: "retry", reason: "behind" };
      if (w.status === "pending") {
        const satisfied = resource
          ? quote.status === w.target
          : stock && (rule === "restock" || total <= w.ceiling);
        const status = satisfied
          ? "satisfied"
          : rule === "price" && !stock
            ? "unavailable"
            : "active";
        db.prepare(
          "UPDATE grants SET status=?,seen=?,announced=? WHERE id=?",
        ).run(status, version, version, id);
        return { decision: "baseline", reason: status, version };
      }
      if (version <= w.seen)
        return { decision: "silent", reason: "duplicate", version };
      // Reconciliation can advance beyond a missed hint. Use a local observation
      // for the fresh read, never a replacement for transport authentication.
      let verdict;
      if (rule === "price") {
        const hint = pushed
          ? JSON.stringify(pushed)
          : makeHint({
              merchant,
              sku,
              version,
              eventId: "ow-" + version,
              timestamp: new Date(clock * 1000)
                .toISOString()
                .replace(".000Z", "Z"),
            });
        verdict = evaluate({
          hint,
          quote: text,
          watch: {
            merchant,
            sku,
            seen: w.seen,
            announced: Math.max(w.announced, latest.rev),
            ceiling: w.ceiling,
            expires: w.expires,
            active: true,
            completed: false,
            duplicate: false,
          },
          now: clock,
        });
      } else {
        const match = resource ? quote.status === w.target : stock;
        verdict = match
          ? { decision: "candidate", reason: "eligible" }
          : {
              decision: "silent",
              reason: resource ? "other-state" : "sold-out",
            };
      }
      requireValue(["candidate", "silent"].includes(verdict.decision));
      const send = verdict.decision === "candidate";
      db.prepare(
        "UPDATE grants SET status=?,seen=?,announced=? WHERE id=?",
      ).run(send ? "completed" : "active", version, version, id);
      if (!send) return { ...verdict, version };
      const alert = resource
        ? { kind: "state", subject, status: quote.status, version }
        : {
            merchant,
            sku,
            total,
            version,
            currency: "KRW",
            ...(rule === "restock" ? { kind: "restock" } : {}),
          };
      db.prepare("INSERT INTO inbox VALUES(?,?,?,?,?)").run(
        id,
        version,
        total ?? null,
        clock,
        JSON.stringify(alert),
      );
      return { ...verdict, version, alert };
    });
  }
  return { enroll, revoke, get, receipt, note, eligibleToRead, commit };
}
module.exports = { watch };
