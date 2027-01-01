"use strict";
// One redacted timeline, either in a browser or a Node test process.
function gradeTimeline(raw) {
  const check = (ok) => {
    if (!ok) throw new Error("invalid observation");
  };
  const scalar = (t) => Number.isSafeInteger(t) && t >= 0 && t <= 86400000;
  check(typeof raw === "string" && raw.length > 0 && raw.length <= 1048576);
  check(!/[^\x00-\x7f]|\\|[0-9][eE.]|[.][0-9]/.test(raw));
  for (const key of ["until", "states", "pixels"]) {
    check(raw.split('"' + key + '"').length === 2);
  }
  const data = JSON.parse(raw);
  check(data && Object.keys(data).sort().join(",") === "pixels,states,until");
  const { states, pixels, until } = data;
  check(
    scalar(until) &&
      Array.isArray(states) &&
      states.length >= 1 &&
      states.length <= 512 &&
      Array.isArray(pixels) &&
      pixels.length >= 2 &&
      pixels.length <= 40000,
  );
  function validate(rows, vocabulary) {
    let prev = -1;
    for (const item of rows) {
      check(Array.isArray(item) && item.length === 2);
      const [t, k] = item;
      check(scalar(t) && t > prev && t < until && vocabulary.includes(k));
      prev = t;
    }
  }
  validate(states, ["ok", "wait", "stock", "revoked", "changing"]);
  validate(pixels, ["blank", "match", "unknown", "wrong"]);
  check(states[0][0] === 0 && pixels[0][1] === "blank");
  let opportunity = false;
  for (let i = 0; i < states.length; i++) {
    const [t, value] = states[i];
    if (i) check(states[i - 1][1] !== value && states[i - 1][1] !== "revoked");
    const stop = states[i + 1]?.[0] ?? until;
    if (value === "ok" && stop - t >= 1000) opportunity = true;
  }
  const runs = [];
  let cursor = 0,
    prev = -1,
    prevScope = -1,
    gaps = 0,
    gap_ms = 0,
    first = null;
  for (const [t, screen] of pixels) {
    while (cursor + 1 < states.length && states[cursor + 1][0] <= t) cursor++;
    const label = screen === "match" ? states[cursor][1] : screen;
    const dist = prev < 0 ? 0 : t - prev;
    gap_ms = Math.max(gap_ms, dist);
    if (dist > 150) gaps++;
    if (first === null && ["match", "wrong"].includes(screen)) first = label;
    const last = runs.at(-1);
    if (screen !== "blank") {
      if (
        !last ||
        last[0] !== label ||
        prev !== last[2] ||
        dist > 150 ||
        (screen === "match" && cursor !== prevScope)
      )
        runs.push([label, t, t]);
      else last[2] = t;
    }
    prev = t;
    prevScope = cursor;
  }
  const seen = (k) => runs.some((r) => r[0] === k);
  const elapsed = (k) =>
    runs.reduce((v, [kind, lo, hi]) => v + (kind === k ? hi - lo : 0), 0);
  const best_ms = runs.reduce(
    (v, [kind, lo, hi]) => (kind === "ok" ? Math.max(v, hi - lo) : v),
    0,
  );
  const closed = pixels.at(-1)[1] === "blank";
  const hit = opportunity && closed && best_ms >= 1000;
  return {
    opportunity,
    shown: first !== null,
    first,
    hit,
    best_ms,
    stock: seen("stock"),
    stock_ms: elapsed("stock"),
    revoked: seen("revoked"),
    revoked_ms: elapsed("revoked"),
    changing: seen("changing"),
    wrong: seen("wrong"),
    unknown: seen("unknown"),
    closed,
    gap_ms,
    gaps,
    clean: hit && gaps === 0 && runs.every((r) => r[0] === "ok"),
    runs,
  };
}
if (typeof module !== "undefined") module.exports = gradeTimeline;
