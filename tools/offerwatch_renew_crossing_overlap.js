"use strict";
// Offline diagnostic for one merchant's independent, successful quote timings.
// Half-open windows use each leader's observed completion, never a follower's.
const QuoteOverlap = (() => {
  const header = "sku,zone,revision,begin_ms,end_ms,terms";
  const sample =
    header +
    "\n" +
    [
      "A,04524,1,0,60,public",
      "A,04524,1,12,85,public",
      "A,04524,1,25,80,private",
      "A,63122,1,27,78,public",
      "A,04524,1,59,100,public",
      "A,04524,1,60,130,public",
      "A,04524,2,70,135,public",
      "A,04524,2,89,149,public",
    ].join("\n") +
    "\n";
  function requireValue(ok) {
    if (!ok) throw Error("hold");
  }
  function integer(v) {
    requireValue(/^(0|[1-9][0-9]{0,15})$/.test(v));
    const num = Number(v);
    requireValue(Number.isSafeInteger(num));
    return num;
  }
  function audit(text, confirmed) {
    requireValue(
      confirmed === true && typeof text === "string" && text.length <= 1048576,
    );
    const lines = text.replaceAll("\r\n", "\n").split("\n");
    if (lines.at(-1) === "") lines.pop();
    requireValue(
      lines.shift() === header && lines.length >= 1 && lines.length <= 10000,
    );
    let previous = 0,
      shared = 0,
      preserved = 0,
      largest = 1;
    const byKey = new Map(),
      aliases = new Map(),
      revisions = new Map();
    for (const line of lines) {
      const cells = line.split(",");
      requireValue(cells.length === 6);
      const [sku, zone, rev, b, e, terms] = cells;
      requireValue(
        /^[A-Za-z][A-Za-z0-9_-]{0,31}$/.test(sku) && /^\d{5}$/.test(zone),
      );
      const label = sku.toLowerCase();
      requireValue(!aliases.has(label) || aliases.get(label) === sku);
      aliases.set(label, sku);
      const revision = integer(rev),
        begin = integer(b),
        end = integer(e);
      requireValue(
        revision > 0 &&
          begin >= previous &&
          end > begin &&
          end - begin <= 25000,
      );
      previous = begin;
      if (terms === "private") {
        preserved++;
        continue;
      }
      requireValue(terms === "public");
      const item = sku + "," + zone;
      requireValue((revisions.get(item) || 0) <= revision);
      revisions.set(item, revision);
      const key = item + "," + rev;
      const lead = byKey.get(key);
      if (lead && begin < lead.end) {
        shared++;
        lead.count++;
        largest = Math.max(largest, lead.count);
      } else byKey.set(key, { end, count: 1 });
    }
    return {
      requests: lines.length,
      calls: lines.length - shared,
      shared,
      private: preserved,
      largest,
    };
  }
  return { sample, audit };
})();
if (typeof module !== "undefined") module.exports = QuoteOverlap;
