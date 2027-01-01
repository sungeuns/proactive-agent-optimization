"use strict";

const PairFit = (() => {
  function need(ok) {
    if (!ok) throw new Error("Invalid interval data");
  }
  function integer(s) {
    need(/^(0|[1-9][0-9]{0,11})$/.test(s));
    const value = Number(s);
    need(value <= 604800000);
    return value;
  }
  function read(s) {
    need(typeof s === "string" && s.length <= 2097152);
    const body = s.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
    need(!/[^\n\x20-\x7e]/.test(body));
    const lines = body.replace(/\n$/, "").split("\n");
    need(
      lines.length >= 2 &&
        lines.length <= 50001 &&
        lines[0] === "kind,start_ms,end_ms",
    );
    const groups = { DEAL: [], PRIMARY: [], BACKUP: [] };
    for (const line of lines.slice(1)) {
      const parts = line.split(",");
      need(parts.length === 3 && Object.hasOwn(groups, parts[0]));
      const [kind, a, b] = parts;
      const start = integer(a),
        end = integer(b);
      need(start < end);
      const group = groups[kind],
        prev = group.at(-1);
      need(!prev || prev[1] <= start);
      if (kind !== "DEAL" && prev && prev[1] === start) prev[1] = end;
      else group.push([start, end]);
    }
    need(groups.DEAL.length > 0);
    return groups;
  }
  function arrivals(offers, intervals) {
    let index = 0;
    return offers.map(([entry, end]) => {
      const stop = Math.min(entry + 10800000, end);
      while (index < intervals.length) {
        const [from, until] = intervals[index],
          start = Math.max(entry, from);
        if (start + 4630 < until) return start + 4630 < stop ? start : null;
        index++;
      }
      return null;
    });
  }
  function audit(s) {
    const { DEAL, PRIMARY, BACKUP } = read(s);
    const a = arrivals(DEAL, PRIMARY),
      b = arrivals(DEAL, BACKUP);
    const n = a.length,
      primary = a.filter((v) => v !== null).length,
      backup = b.filter((v) => v !== null).length;
    let both = 0,
      first = 0;
    for (let i = 0; i < n; i++) {
      if (a[i] !== null && b[i] !== null) both++;
      if (b[i] !== null && (a[i] === null || b[i] < a[i])) first++;
    }
    const either = primary + backup - both;
    return {
      mode: "capacity",
      sent: false,
      opportunities: n,
      primary,
      backup,
      both,
      either,
      added: either - primary,
      unreachable: n - either,
      too_short: DEAL.filter(([a, b]) => b - a <= 4630).length,
      first_primary: either - first,
      first_backup: first,
      possible_95: either * 100 >= 95 * n,
    };
  }
  return { audit };
})();
if (typeof module !== "undefined") module.exports = PairFit;
