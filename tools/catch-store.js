"use strict";

function missingHours(offline, hours) {
  if (!Array.isArray(offline) || offline.length > hours - 2)
    throw new Error("연결이 끊긴 시각을 중복 없이 입력하세요.");
  const missing = new Set();
  for (const t of offline) {
    if (!Number.isInteger(t) || t < 2 || t >= hours || missing.has(t))
      throw new Error(
        `연결이 끊긴 시각은 2~${hours - 1} 사이의 정수로 중복 없이 입력하세요.`,
      );
    missing.add(t);
  }
  return missing;
}

function storeScore(csvText, cap, offline, trackPaths = false) {
  // Accepted rows are ASCII. An optional UTF-8 BOM adds two bytes beyond
  // its single JS code unit. Scan one line at a time, including blank lines.
  const bom = typeof csvText === "string" && csvText.startsWith("\uFEFF");
  if (
    typeof csvText !== "string" ||
    csvText.length + (bom ? 2 : 0) > 8 * 1024 * 1024
  )
    throw new Error("8 MiB 이하의 UTF-8 CSV를 입력하세요.");
  if (!Number.isInteger(cap) || cap < 1 || cap > 999999999999)
    throw new Error("한도는 12자리 이하의 양의 정수로 입력하세요.");

  const items = new Map();
  const slots = new Int8Array(168); // 0 missing, -1 explicitly blank, 1 observed
  let hours = 0;
  let line = 0;
  const lines = /([^\r\n]*)(?:\r\n?|\n|$)/g;
  lines.lastIndex = bom ? 1 : 0;
  while (lines.lastIndex < csvText.length) {
    const row = lines.exec(csvText)[1];
    line++;
    if (line === 1) {
      if (row !== "hour,sku,total")
        throw new Error("CSV 1행에 hour,sku,total을 입력하세요.");
      continue;
    }
    const error = (message) => new Error(`CSV ${line}행 · ${message}`);
    if (row.length > 80) throw error("행이 너무 깁니다. 세 열을 확인하세요.");
    const fields = row.split(",");
    if (fields.length !== 3)
      throw error("시각, 상품 코드, 총액 세 열만 쓰고 금액의 쉼표를 빼세요.");
    const [hour, sku, amount] = fields;
    if (!/^(0|[1-9][0-9]{0,2})$/.test(hour) || Number(hour) >= slots.length)
      throw error("시각은 0~167 사이의 정수로 입력하세요.");
    const t = Number(hour);
    hours = Math.max(hours, t + 1);
    if (slots[t] === -1 || (slots[t] && !sku && !amount))
      throw error("관측이 없는 시각은 시간,, 한 줄만 입력하세요.");
    if (!sku && !amount) {
      slots[t] = -1;
      continue;
    }
    if (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,49}$/.test(sku))
      throw error(
        "상품 코드는 영문자나 숫자로 시작하고 영문자, 숫자, 점, 하이픈, 밑줄로 50자 이내로 쓰세요.",
      );
    if (!/^[1-9][0-9]{0,11}$/.test(amount))
      throw error("배송 포함 총액은 12자리 이하의 양의 정수로 입력하세요.");
    const key = sku.toLowerCase();
    if (!items.has(key)) {
      if (items.size === 2000)
        throw error("상품은 최대 2,000개까지 입력하세요.");
      items.set(key, { sku, prices: new Float64Array(168) });
    }
    const item = items.get(key);
    if (item.sku !== sku)
      throw error("같은 상품 코드의 대소문자를 통일하세요.");
    if (item.prices[t]) throw error("같은 시각에 상품 코드가 중복되었습니다.");
    item.prices[t] = Number(amount);
    slots[t] = 1;
  }
  if (!items.size || hours < 4 || slots.subarray(0, hours).includes(0))
    throw new Error(
      "상품을 하나 이상 넣고 0부터 4~168시간을 연속으로 작성하세요. 관측이 빈 시각은 시간,, 으로 남기세요.",
    );
  const missing = missingHours(offline, hours);

  const modes = ["instant", "bundle", "repeat", "twice"];
  const summary = {
    hours,
    products: items.size,
    eligible: 0,
    reachable: 0,
    missed_ticks: [...missing].sort((a, b) => a - b),
    sent: false,
  };
  for (const mode of modes)
    summary[mode] = { packets: 0, bytes: 0, rows: 0, valid: 0 };

  // The seller publishes all price drops independently of cap and outages.
  // Each row uses the longest contiguous evidence allowed by that policy.
  const products = [...items.values()].sort((a, b) =>
    a.sku < b.sku ? -1 : a.sku > b.sku ? 1 : 0,
  );
  const bundleBytes = new Uint32Array(hours);
  function publish(mode, t, rows) {
    if (!rows.length) return;
    const version = mode === "twice" && t >= 4 ? 2 : 1;
    const packet = ["OfferWatch-Catch-" + version, "Store", t, rows];
    const costs = summary[mode];
    costs.packets++;
    costs.rows += rows.length;
    const bytes = JSON.stringify(packet).length; // All wire characters are ASCII.
    costs.bytes += bytes;
    if (mode === "bundle") bundleBytes[t] = bytes;
  }
  for (let t = 2; t < hours; t++) {
    const instant = [],
      repeat = [],
      twice = [];
    for (const { sku, prices } of products) {
      const now = prices[t],
        prior = prices[t - 1];
      if (!now || !prior) continue;
      const old = t >= 3 ? prices[t - 2] : 0;
      const oldest = t >= 4 ? prices[t - 3] : 0;
      let row = null;
      if (prior > now) {
        row = [sku, [prior, now]];
        instant.push(row);
      }
      if (old > Math.max(prior, now)) row = [sku, [old, prior, now]];
      if (row) repeat.push(row);
      if (old && oldest > Math.max(old, prior, now))
        row = [sku, [oldest, old, prior, now]];
      if (row) twice.push(row);
    }
    if (instant.length) {
      publish("instant", t, instant);
      publish("bundle", t, repeat);
    }
    publish("repeat", t, repeat);
    publish("twice", t, twice);
  }

  // During a live episode all totals are below the pre-entry price, so the
  // first online hour determines whether evidence is still on offer.
  const details = [];
  for (let entry = 2; entry < hours; entry++) {
    for (const { sku, prices } of products) {
      const total = prices[entry];
      if (!total || total > cap || prices[entry - 1] <= cap) continue;
      let end = entry;
      let first = null;
      while (end < hours && prices[end] && prices[end] <= cap) {
        if (first === null && !missing.has(end)) first = end;
        end++;
      }
      const delay = first === null ? Infinity : first - entry;
      const detail = {
        sku,
        entry,
        total,
        first,
        checkedTotal: delay <= 2 ? prices[first] : null,
        end,
        reason: end === hours ? "end" : prices[end] ? "above" : "gap",
        instant: delay === 0 ? first : null,
        bundle: delay <= 1 && bundleBytes[first] ? first : null,
        repeat: delay <= 1 ? first : null,
        twice: delay <= 2 ? first : null,
      };
      details.push(detail);
      if (first !== null) summary.reachable++;
      for (const mode of modes)
        if (detail[mode] !== null) summary[mode].valid++;
    }
  }
  summary.eligible = details.length;
  return trackPaths
    ? { summary, details, bundleBytes, products, cap }
    : { summary, details };
}

function storePaths({ summary, details, bundleBytes }, offlineB) {
  const a = new Set(summary.missed_ticks);
  const b = missingHours(offlineB, summary.hours);
  const together = new Set([...a].filter((t) => b.has(t)));
  let backups = 0;
  let extraBytes = 0;
  for (const t of a) {
    if (bundleBytes[t]) {
      backups++;
      extraBytes += bundleBytes[t];
    }
  }

  let valid = 0,
    immediate = 0,
    accelerated = 0,
    unreachable = 0;
  const backupOnly = { count: 0, examples: [] };
  const twiceOnly = { count: 0, examples: [] };
  // An entry itself always triggers a public bundle. Its evidence can
  // piggyback again only at the next tick while the same episode is live.
  for (const { sku, entry, end, bundle, twice } of details) {
    let first = entry;
    while (first < end && together.has(first)) first++;
    const found = first < end && first <= entry + 1 && bundleBytes[first] > 0;
    if (first === end) unreachable++;
    if (first === entry) immediate++;
    if (first === entry && bundle === entry + 1) accelerated++;
    if (found) valid++;
    if (found !== (twice !== null)) {
      const target = found ? backupOnly : twiceOnly;
      target.count++;
      if (target.examples.length < 3) target.examples.push({ sku, entry });
    }
  }
  const single = ({ valid, packets, bytes }) => ({
    valid,
    immediate: summary.instant.valid,
    packets,
    bytes,
  });
  const { packets, bytes } = summary.bundle;
  return {
    instant: single(summary.instant),
    twice: single(summary.twice),
    bundle: single(summary.bundle),
    both: { valid, immediate, packets: packets * 2, bytes: bytes * 2 },
    receipt: {
      valid,
      immediate,
      packets: packets + backups,
      bytes: bytes + extraBytes,
    },
    silent: single(summary.bundle),
    recovered: valid - summary.bundle.valid,
    accelerated,
    missed: summary.eligible - valid,
    unreachable,
    backupOnly,
    twiceOnly,
  };
}

// Compare the same hourly receipts across formats. Only the first online
// observation of an eligible interval can be a new crossing for this watch.
function storeFactor({ summary, details, products, cap }, offlineB) {
  const { hours } = summary;
  const a = new Set(summary.missed_ticks);
  const b = missingHours(offlineB, hours);
  const prices = new Map(products.map((item) => [item.sku, item.prices]));
  const example = {};

  function schedule(backup) {
    const prior = new Int16Array(hours);
    let last = 1;
    for (let t = 2; t < hours; t++) {
      if (a.has(t) && (!backup || b.has(t))) continue;
      prior[t] = last;
      last = t;
    }
    const result = {
      current: 0,
      three: 0,
      four: 0,
      twice: 0,
      unsupported: 0,
      blank: 0,
      disjoint: 0,
      stale: 0,
    };
    // A current-only comparison can jump across a blank. Count these
    // separately even on products with no supported crossing in the ledger.
    for (const { sku, prices: p } of products) {
      for (let t = 3; t < hours; t++) {
        const h = prior[t];
        if (!h || t - h < 2 || t - h > 3 || !p[t] || p[t] > cap || p[h] <= cap)
          continue;
        let k = t - 1;
        while (k > h && p[k] && p[k] <= cap) k--;
        if (!p[k]) {
          result.unsupported++;
          if (!backup) example.gap ??= { sku, t, k };
        }
      }
    }
    return { prior, result };
  }
  const first = schedule(false),
    both = schedule(true);
  function count({ prior, result }, { sku, entry, end }, primary) {
    let t = entry;
    while (t < end && !prior[t]) t++;
    if (t === end) return null;
    const h = prior[t];
    const prev = prices.get(sku)[h];
    // Catch's event proof can be examined independently of a prior receipt.
    if (t - entry <= 2) result.twice++;
    if (!prev) {
      result.blank++;
      if (primary && t - entry <= 2) example.blank ??= { sku, t, h, entry };
      return null;
    }
    if (t - h > 3) {
      result.stale++;
      if (primary) example.stale ??= { sku, t, h, entry };
      return null;
    }
    if (prev > cap) result.current++;
    result.four++;
    if (t - h <= 2) result.three++;
    else {
      result.disjoint++;
      if (primary && prev > cap) example.overlap ??= { sku, t, h, entry };
    }
    if (primary && prev <= cap) example.hidden ??= { sku, t, h, entry };
    return t;
  }
  for (const item of details) {
    const main = count(first, item, true),
      dual = count(both, item, false);
    if (main !== null && dual === null && !example.reversal) {
      const { sku, entry } = item;
      let t = entry;
      while (t < main && !both.prior[t]) t++;
      example.reversal = { sku, entry, main, t, h: both.prior[t] };
    }
  }
  return { a: first.result, ab: both.result, example };
}
