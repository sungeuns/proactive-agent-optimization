"use strict";
// For a single local SQLite writer and a new registration namespace only.
// Never merge cart charges, confirmations or subsequent revisions. A conflicting
// insert rolls back the pending group. No work is retried automatically.
function newHolds(db) {
  const insert = db.prepare("INSERT INTO states (k, record) VALUES (?, ?)");
  let pending = [];
  function flush() {
    const batch = pending;
    pending = [];
    const live = [];
    for (const job of batch) {
      if (job.signal.aborted) job.reject(job.signal.reason);
      else live.push(job);
    }
    if (!live.length) return;
    let own = false;
    try {
      if (db.isTransaction) throw Error("Expected exclusive writer");
      db.exec("BEGIN IMMEDIATE");
      own = true;
      for (const { key, body } of live) insert.run(key, body);
      db.exec("COMMIT");
      own = false;
    } catch (e) {
      if (own && db.isTransaction) {
        try {
          db.exec("ROLLBACK");
        } catch {
          /* caller must discard the failed writer */
        }
      }
      for (const job of live) job.reject(e);
      return;
    }
    // One positive count per commit for local accounting.
    for (const [i, job] of live.entries()) job.resolve(i === 0 ? live.length : 0);
  }
  return async (key, snapshot, signal) => {
    const state = snapshot?.state;
    if (!(
      typeof key === "string" &&
      key.length > 0 &&
      state?.spent === 0 &&
      state.done === false &&
      state.memory &&
      typeof snapshot.binding === "string" &&
      signal instanceof AbortSignal &&
      pending.length < 32
    ))
      throw Error("Only an unspent first hold can use this queue");
    signal.throwIfAborted();
    const body = JSON.stringify(snapshot);
    return new Promise((resolve, reject) => {
      if (!pending.length) setImmediate(flush);
      pending.push({ key, body, signal, resolve, reject });
    });
  };
}
module.exports = { newHolds };
