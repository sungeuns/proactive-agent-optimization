"use strict";
// Read a restricted, explicitly approved WooCommerce export entirely offline.
const Lead = (() => {
  const columns = [
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Stock",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Parent",
  ];
  const valid = (ok, error) => {
    if (!ok) throw Error(error);
  };
  function csv(raw) {
    valid(
      typeof raw === "string" && raw.length <= 4194304,
      "CSV 한 파일은 4MB 이내로 골라 주세요.",
    );
    raw = raw.replace(/^\ufeff/, "").replace(/\r\n?/g, "\n");
    valid(!raw.includes("\0"), "UTF-8 CSV가 필요합니다.");
    const rows = [];
    let row = [],
      buf = "",
      quoted = false,
      end = false;
    for (let i = 0; i <= raw.length; i++) {
      const ch = raw[i] ?? "\n";
      if (quoted) {
        if (ch === '"') {
          if (raw[i + 1] === '"') {
            i++;
            buf += '"';
          } else {
            quoted = false;
            end = true;
          }
        } else buf += ch;
      } else if (ch === "," || ch === "\n") {
        row.push(buf);
        buf = "";
        end = false;
        valid(
          row.length <= 250,
          "열이 너무 많습니다. 기본 상품 열만 내보내세요.",
        );
        if (ch === "\n") {
          if (row.length > 1 || row[0] !== "") rows.push(row);
          row = [];
          valid(rows.length <= 10001, "파일당 최대 10,000행입니다.");
        }
      } else {
        valid(!end, "닫는 따옴표 뒤에 잘못된 값이 있습니다.");
        if (ch === '"') {
          valid(!buf, "CSV 따옴표를 확인하세요.");
          quoted = true;
        } else buf += ch;
      }
    }
    valid(!quoted && rows.length > 1, "CSV 헤더와 상품 행이 필요합니다.");
    const [head, ...data] = rows;
    valid(
      new Set(head).size === head.length &&
        columns.every((c) => head.includes(c)),
      "영문 내보내기 파일에서 필요한 열 15개를 확인하세요.",
    );
    const pos = columns.map((c) => head.indexOf(c));
    const out = new Map();
    for (const fields of data) {
      valid(fields.length === head.length, "헤더와 상품의 열 수가 다릅니다.");
      const picked = pos.map((i) => fields[i]);
      const id = number(picked[0], "상품 번호", 1);
      valid(!out.has(id), "CSV에 같은 상품 번호가 두 번 있습니다.");
      out.set(id, picked);
    }
    return out;
  }
  function number(raw, name, min = 0) {
    valid(
      typeof raw === "string" &&
        /^(0|[1-9]\d{0,11})$/.test(raw) &&
        Number(raw) >= min,
      name + "에 쉼표 없는 원 단위 정수가 필요합니다.",
    );
    return Number(raw);
  }
  function sku(s) {
    return (
      typeof s === "string" &&
      s !== "0" &&
      /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$/.test(s)
    );
  }
  function allow(raw) {
    const ids = new Map(),
      codes = new Set();
    for (const line of raw.trim().split(/\n/)) {
      const p = line.trim().split(/[,\s]+/);
      valid(
        p.length === 2 && sku(p[1]),
        "한 줄에 상품 번호와 SKU 하나씩 적으세요. 예시 10 LEAD-A",
      );
      const id = number(p[0], "상품 번호", 1),
        key = p[1].toUpperCase();
      valid(!ids.has(id) && !codes.has(key), "번호나 SKU를 중복 지정했습니다.");
      ids.set(id, p[1]);
      codes.add(key);
    }
    valid(ids.size && ids.size <= 100, "한 번에 1~100종을 선택하세요.");
    return ids;
  }
  function stamp(s) {
    const m = /^(20\d\d)-(\d\d)-(\d\d)[ T](\d{1,2}):(\d\d)(?::(\d\d))?$/.exec(
      s,
    );
    valid(m, "한국 시각 날짜와 시각을 확인하세요.");
    const iso =
      m[1] +
      "-" +
      m[2] +
      "-" +
      m[3] +
      "T" +
      m[4].padStart(2, "0") +
      ":" +
      m[5] +
      ":" +
      (m[6] || "00");
    const t = Date.parse(iso + "+09:00");
    valid(
      Number.isFinite(t) &&
        new Date(t + 32400000).toISOString().slice(0, 19) === iso,
      "유효하지 않은 날짜 또는 시각입니다.",
    );
    return t / 1000;
  }
  function parse(raw, ids, when, flat, threshold) {
    const all = csv(raw);
    let until = when + 900;
    const items = [];
    for (let [id, code] of ids) {
      const f = all.get(id);
      const prefix = "상품 " + id + " · ";
      valid(
        f && f[2] === code,
        prefix + "번호와 SKU가 일치하는 행이 없습니다.",
      );
      valid(
        f[1] === "simple" &&
          f[3] === "1" &&
          f[4] === "visible" &&
          f[7] === "none" &&
          f[8] === "1" &&
          (!f[9] || /^[1-9]\d*$/.test(f[9])) &&
          f[10] === "0" &&
          !f[13] &&
          !f[14],
        prefix + "재고 있는 공개 단순 상품과 공통 배송 조건만 쓸 수 있습니다.",
      );
      const begin = f[5] ? stamp(f[5]) : -Infinity,
        end = f[6] ? stamp(f[6]) : Infinity;
      valid(
        begin < end && (f[11] || (!f[5] && !f[6])),
        prefix + "할인 기간과 할인가를 확인하세요.",
      );
      const price = number(f[12], prefix + "정상가", 1),
        sale = f[11] ? number(f[11], prefix + "할인가", 1) : 0;
      valid(
        !sale || sale < price,
        prefix + "할인가는 정상가 미만이어야 합니다.",
      );
      valid(
        ![begin, end].some(
          (t) =>
            t > when &&
            Math.floor(t / 60) === Math.floor(when / 60) &&
            when % 60 === 0,
        ),
        prefix +
          "같은 분 안에 할인 경계가 있습니다. 초 단위로 확인한 다른 시점의 파일을 사용하세요.",
      );
      valid(when !== end, prefix + "마감 경계가 지난 뒤 다시 확인하세요.");
      let unit = sale && begin <= when && when < end ? sale : price;
      for (let t of [begin, end]) if (t > when) until = Math.min(until, t);
      const charge = threshold && unit >= threshold ? 0 : flat;
      valid(unit + charge <= 1e12, prefix + "배송 포함 합계가 너무 큽니다.");
      items.push([id, code, unit, charge]);
    }
    return {
      at: when,
      items: items.sort((a, b) => a[0] - b[0]),
      until,
      ignored: all.size - ids.size,
    };
  }
  function previous(raw, shop, at) {
    let doc;
    try {
      doc = JSON.parse(raw);
    } catch {
      throw Error("기준 파일은 이 도구에서 받은 JSON을 선택하세요.");
    }
    valid(
      doc?.kind === "offerwatch-local-1" &&
        doc.shop === shop &&
        Array.isArray(doc.days) &&
        doc.days.length > 0 &&
        doc.days.length <= 5,
      "같은 매장에서 저장한 기준 파일을 선택하세요.",
    );
    let last = at;
    return doc.days.map((d) => {
      valid(
        Number.isSafeInteger(d?.at) &&
          d.at > 0 &&
          d.at < last &&
          Array.isArray(d.items) &&
          d.items.length > 0 &&
          d.items.length <= 100,
        "기준 시각과 상품 수를 확인하세요.",
      );
      last = d.at;
      const seen = new Set();
      const items = d.items.map((r) => {
        valid(
          Array.isArray(r) &&
            r.length === 4 &&
            sku(r[1]) &&
            [0, 2, 3].every(
              (i) =>
                Number.isSafeInteger(r[i]) &&
                r[i] >= (i === 3 ? 0 : 1) &&
                r[i] < 1e12,
            ) &&
            r[2] + r[3] <= 1e12 &&
            !seen.has(r[0]),
          "기준 파일에 잘못된 행이 있습니다.",
        );
        seen.add(r[0]);
        return r;
      });
      return { at: d.at, items };
    });
  }
  function day(at) {
    return Math.floor((at + 32400) / 86400);
  }
  function total(r) {
    return r[2] + r[3];
  }
  function build(p, now) {
    valid(
      /^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(
        p.shop,
      ) && p.shop.length <= 250,
      "매장 주소는 https://shop.example 형식으로 경로 없이 입력하세요.",
    );
    const ids = allow(p.approved),
      at = stamp(p.at);
    valid(
      at <= now && now - at < 900,
      "현재 CSV를 내보낸 지 15분 이내여야 합니다. 한국 시각을 확인하세요.",
    );
    const current = parse(
      p.current,
      ids,
      at,
      number(p.fee, "현재 배송료"),
      number(p.free, "무료 배송 기준"),
    );
    valid(
      current.until - now >= 60,
      "가격 또는 확인 기한이 1분 이내로 바뀝니다. 변경 뒤 다시 확인하세요.",
    );
    let history = [];
    if (p.mode === "record") history = previous(p.before, p.shop, at);
    else if (p.mode === "csv") {
      const was = stamp(p.was);
      valid(was < at, "이전 시각은 현재보다 빨라야 합니다.");
      history = [
        parse(
          p.before,
          ids,
          was,
          number(p.oldfee, "이전 배송료"),
          number(p.oldfree, "이전 무료 배송 기준"),
        ),
      ];
    } else valid(p.mode === "first", "기준 자료를 다시 선택하세요.");
    const seenDays = new Set([day(at)]),
      prior = [];
    for (const h of history) {
      if (seenDays.has(day(h.at))) continue;
      if (day(at) - day(h.at) > 4) break;
      prior.push(h);
      seenDays.add(day(h.at));
      if (prior.length === 4) break;
    }
    const lookup = (h, r) =>
      h?.items.find((v) => v[0] === r[0] && v[1] === r[1]);
    const items = current.items.map((r) => {
      const old = lookup(history[0], r);
      const prev = old ? total(old) : null;
      const cost = total(r);
      let peak = cost,
        days = 0;
      for (const h of prior) {
        const v = lookup(h, r);
        if (!v || day(at) - day(h.at) !== days + 1) break;
        peak = Math.max(peak, total(v));
        days++;
      }
      const knownValues = prior
        .map((h) => lookup(h, r))
        .filter(Boolean)
        .map(total);
      return {
        r,
        cost,
        known: Math.max(cost, ...knownValues),
        knownDays: knownValues.length,
        prev,
        peak,
        days,
        changed: !old || old[2] !== r[2] || old[3] !== r[3],
      };
    });
    const record = {
      kind: "offerwatch-local-1",
      shop: p.shop,
      days: [
        { at, items: current.items },
        ...prior
          .map((d) => ({
            at: d.at,
            items: d.items.filter((r) => ids.get(r[0]) === r[1]),
          }))
          .filter((d) => d.items.length),
      ],
    };
    return {
      items,
      at,
      shop: p.shop,
      until: current.until,
      ignored: current.ignored,
      record,
    };
  }
  function order(list, method) {
    valid(
      ["id", "changed", "drop", "peak", "known", "total"].includes(method),
      "정렬 방식을 확인하세요.",
    );
    const base = (x) =>
      BigInt(
        method === "known"
          ? x.known
          : method === "peak"
            ? x.peak
            : x.prev || x.cost,
      );
    const numerator = (x) =>
      method === "drop" || base(x) > x.cost ? base(x) - BigInt(x.cost) : 0n;
    return [...list].sort((a, b) => {
      let by = a.r[0] - b.r[0];
      if (method === "id") return by;
      if (method === "total") return a.cost - b.cost || by;
      if (method === "drop" || method === "peak" || method === "known") {
        const n = numerator(b) * base(a) - numerator(a) * base(b);
        if (n !== 0n) return n > 0n ? 1 : -1;
        if (method === "drop") return by;
      }
      return Number(b.changed) - Number(a.changed) || by;
    });
  }
  function output(data, method) {
    const body = order(data.items, method).map((x) => [...x.r, data.until]);
    const lines = [
      "한국 비회원 1개, 쿠폰 없음 · 원 · " + data.shop + " · 확인 " + data.at,
      "번호\tSKU\t상품가\t배송비\t확인기한(Unix초)",
      ...body.map((r) => r.join("\t")),
    ];
    // Every field is either constant, a decimal, a constrained SKU or DNS origin.
    const html =
      '<!doctype html><html lang="ko"><meta charset="utf-8"><title>OfferWatch 배송 포함 예상액 확인용 가격표</title><pre>' +
      lines.join("\n") +
      "</pre></html>\n";
    return {
      html,
      json:
        JSON.stringify({
          format: "offerwatch-kr-1",
          origin: data.shop,
          read: data.at,
          rows: body,
        }) + "\n",
    };
  }
  return { csv, build, order, output, stamp, columns };
})();
if (typeof module !== "undefined") module.exports = Lead;
