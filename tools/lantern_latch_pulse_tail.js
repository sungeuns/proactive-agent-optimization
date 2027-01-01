"use strict";

// Offline replay only. Public byte lengths use the same ordered SKU positions as
// the Python channel. Device caps affect matches, never the size of a frame.
const TailLab = (() => {
  const node = typeof module !== "undefined" && module.exports;
  const plan = node ? require("./lantern_latch_pulse_pool.js") : PoolPlan;
  const feed = node ? require("./lantern_latch_feed.js") : LatchFeed;
  const csv = node ? require("./twin.js") : Twin;
  const dates = node ? require("./launch.js") : Launch;
  const depths = [2, 4, 8, 32];
  const modes = ["current", "direct", ...depths.map((k) => "tail" + k), "auto"];

  function check(
    ok,
    message = "가격표와 예산, 누락한 관측 번호를 확인하세요.",
  ) {
    if (!ok) throw new Error(message);
  }

  function fromTexts(texts) {
    // PoolPlan checks the entire catalog, not just the first row used to sort.
    const summary = plan.analyze(texts);
    const sheets = texts.map((text) => {
      const first = text.match(/^[^\r\n]*/)[0];
      const iter = csv.records(text, first.includes("\t") ? "\t" : ",");
      const index = iter.next().value.indexOf("observed_at");
      return { text, at: dates.time(iter.next().value[index]) };
    });
    sheets.sort((a, b) => a.at - b.at);
    const items = feed.read(sheets.map((s) => s.text));
    for (const item of items) check(!item.reason, feed.reasons[item.reason]);
    items.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
    return Array.from({ length: summary.observations }, (_, i) =>
      items.map((item) => item.totals[i]),
    );
  }

  function positive(value) {
    return Number.isSafeInteger(value) && value > 0 && value < 1e12;
  }

  function validate(rows, caps, skip) {
    check(Array.isArray(rows) && rows.length >= 2 && rows.length <= 33);
    check(Array.isArray(caps) && caps.length >= 1 && caps.length <= 2000);
    for (const cap of caps) check(cap === null || positive(cap));
    check(caps.some((cap) => cap !== null));
    for (const values of rows) {
      check(Array.isArray(values) && values.length === caps.length);
      for (const value of values) check(positive(value));
    }
    check(Array.isArray(skip) && skip.length < rows.length);
    const missing = new Set();
    for (const seq of skip) {
      check(
        Number.isInteger(seq) &&
          seq >= 2 &&
          seq <= rows.length &&
          !missing.has(seq),
        "누락 번호는 2번부터 마지막 관측 사이에서 한 번씩만 지정하세요.",
      );
      missing.add(seq);
    }
    return missing;
  }

  // Unsigned LEB128. JS bitwise shifts would truncate large KRW totals.
  function size(n) {
    let length = 1;
    while (n >= 128) {
      n = Math.floor(n / 128);
      length++;
    }
    return length;
  }

  function currentFrame(rows, seq, caps, after) {
    const values = rows[seq - 1],
      previous = rows[after - 1],
      hits = [];
    let bytes = 1 + size(seq);
    values.forEach((value, i) => {
      bytes += size(value);
      const cap = caps[i];
      if (cap !== null && value <= cap && cap < previous[i]) {
        hits.push([i, after === seq - 1 ? seq : null]);
      }
    });
    return { bytes, hits };
  }

  function directFrame(rows, seq, caps) {
    const values = rows[seq - 1],
      previous = rows[seq - 2],
      hits = [];
    let bytes = 0,
      count = 0;
    values.forEach((value, i) => {
      const old = previous[i];
      if (value >= old) return;
      count++;
      bytes += size(i) + size(value) + size(old);
      const cap = caps[i];
      if (cap !== null && value <= cap && cap < old) hits.push([i, seq]);
    });
    return { bytes: count ? 1 + size(seq) + size(count) + bytes : 0, hits };
  }

  function tailFrame(rows, seq, caps, after, depth, requested = false) {
    const values = rows[seq - 1],
      hits = [];
    let bytes = 0,
      count = 0;
    values.forEach((value, i) => {
      let high = value,
        peaks = 0,
        pairs = 0,
        origin = null;
      const cap = caps[i];
      // Reading backwards gives the same strict suffix maxima as Window.push.
      for (let at = seq - 1; at >= Math.max(1, seq - depth); at--) {
        const price = rows[at - 1][i];
        if (price <= high) continue;
        pairs += size(price - high) + size(seq - at);
        high = price;
        peaks++;
        if (
          origin === null &&
          at >= after &&
          cap !== null &&
          value <= cap &&
          cap < price
        ) {
          origin = at + 1;
        }
      }
      if (!peaks) return;
      count++;
      bytes += size(i) + size(value) + size(peaks) + pairs;
      if (origin !== null) hits.push([i, origin]);
    });
    if (count || requested) {
      bytes += 1 + size(seq) + size(values.length) + size(depth) + size(count);
      if (requested) bytes += size(after);
    }
    return { bytes, hits };
  }

  function empty() {
    return {
      frames: 0,
      dropped_frames: 0,
      payload_bytes: 0,
      bytes: 0,
      dropped_bytes: 0,
      with64: 0,
      detected: 0,
      exact_start: 0,
      optimistic_start: 0,
      on_start: 0,
      missed_expired: 0,
      missed_open: 0,
      delay_ticks_sum: 0,
      delay_ticks_max: null,
    };
  }

  function receive(arm, mode, frame, active, seq, dropped) {
    if (!frame.bytes) return false;
    const bytes = frame.bytes + 16;
    arm.frames++;
    arm.payload_bytes += frame.bytes;
    arm.bytes += bytes;
    arm.with64 += bytes + 64;
    if (dropped) {
      arm.dropped_frames++;
      arm.dropped_bytes += bytes;
      return false;
    }
    for (const [i, start] of frame.hits) {
      const run = active[i];
      check(
        run &&
          !run.seen.has(mode) &&
          (start === run.start || (start === null && mode === "current")),
      );
      run.seen.add(mode);
      const delay = seq - run.start;
      arm.detected++;
      if (start !== null) arm.exact_start++;
      if ((start ?? seq) === run.start) arm.optimistic_start++;
      if (!delay) arm.on_start++;
      arm.delay_ticks_sum += delay;
      arm.delay_ticks_max = Math.max(arm.delay_ticks_max ?? 0, delay);
    }
    return true;
  }

  function compute(rows, caps, skip = []) {
    const missing = validate(rows, caps, skip);
    const arms = Object.fromEntries(modes.map((mode) => [mode, empty()]));
    const report = {
      observations: rows.length,
      products: caps.length,
      watched: caps.filter((x) => x !== null).length,
      skip: [...missing].sort((a, b) => a - b),
      episodes: 0,
      ended: 0,
      vanished_before_arrival: 0,
      open_without_arrival: 0,
      arms,
      synthetic_deadline_for_size_only: true,
      may_display: false,
      sent: false,
    };
    const after = Object.fromEntries(modes.map((mode) => [mode, 1]));
    const active = Array(caps.length).fill(null);
    function finish(run, open) {
      if (!open) report.ended++;
      if (!run.visible)
        report[open ? "open_without_arrival" : "vanished_before_arrival"]++;
      for (const mode of modes) {
        if (!run.seen.has(mode))
          arms[mode][open ? "missed_open" : "missed_expired"]++;
      }
    }
    for (let seq = 2; seq <= rows.length; seq++) {
      const dropped = missing.has(seq);
      const frames = {
        current: currentFrame(rows, seq, caps, after.current),
        direct: directFrame(rows, seq, caps),
      };
      for (const depth of depths) {
        const mode = "tail" + depth;
        frames[mode] = tailFrame(rows, seq, caps, after[mode], depth);
      }
      // An offline host makes no request. A real visit must account for an
      // explicit no-change proof and the request's previous observation.
      if (!dropped)
        frames.auto = tailFrame(
          rows,
          seq,
          caps,
          after.auto,
          seq - after.auto,
          true,
        );
      caps.forEach((cap, i) => {
        if (cap === null) return;
        if (rows[seq - 1][i] > cap) {
          if (active[i]) finish(active[i], false);
          active[i] = null;
        } else if (rows[seq - 2][i] > cap) {
          report.episodes++;
          active[i] = { start: seq, visible: false, seen: new Set() };
        }
        if (active[i] && !dropped) active[i].visible = true;
      });
      for (const [mode, frame] of Object.entries(frames)) {
        if (receive(arms[mode], mode, frame, active, seq, dropped))
          after[mode] = seq;
      }
    }
    for (const run of active) if (run) finish(run, true);
    const possible =
      report.episodes -
      report.vanished_before_arrival -
      report.open_without_arrival;
    check(
      arms.tail32.exact_start === possible &&
        arms.auto.exact_start === possible,
    );
    return report;
  }

  return Object.freeze({ compute, fromTexts });
})();
if (typeof module !== "undefined" && module.exports) module.exports = TailLab;
