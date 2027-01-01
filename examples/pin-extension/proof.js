"use strict";
// Also used by the extension popup and the offline contract tests.
const proof = (() => {
  function insist(ok) {
    if (!ok) throw Error("unverified");
  }
  function host(raw) {
    insist(typeof raw === "string" && /^https:\/\/[a-z0-9.-]+$/.test(raw));
    const u = new URL(raw);
    const labels = u.hostname.split(".");
    insist(
      u.origin === raw &&
        u.hostname.length <= 253 &&
        labels.length > 1 &&
        labels.every((x) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(x)) &&
        /^[a-z]{2,63}$/.test(labels.at(-1)) &&
        ![
          "localhost",
          "internal",
          "local",
          "home",
          "arpa",
          "lan",
          "onion",
        ].includes(labels.at(-1)),
    );
    return raw;
  }
  // Reject tracking parameters and dot segments before any URL normalization.
  // Only plain product= or clean path segments on the selected host are sent.
  function product(site, raw) {
    insist(
      typeof raw === "string" &&
        raw.length < 1024 &&
        raw.startsWith(host(site) + "/"),
    );
    const tail = raw.slice(site.length + 1),
      plain = tail.startsWith("?product=");
    const parts = (plain ? tail.slice(9) : tail.replace(/\/$/, "")).split("/");
    insist(
      parts.length <= 8 &&
        (!plain || parts.length === 1) &&
        parts.every(
          (part) =>
            /^[A-Za-z0-9_.%\-\uAC00-\uD7A3]+$/.test(part) &&
            /^[a-zA-Z0-9_\-\uAC00-\uD7A3][a-zA-Z0-9_.\-\uAC00-\uD7A3]{0,199}$/.test(
              decodeURIComponent(part),
            ),
        ),
    );
    const decoded = parts.map(decodeURIComponent);
    const slug = decoded.at(-1);
    const escaped = decoded.map((x) =>
      encodeURIComponent(x).replace(/%[A-F0-9]{2}/g, (s) => s.toLowerCase()),
    );
    insist(escaped.at(-1).length <= 200 && !/^\d+$/.test(slug));
    const path = plain
      ? "/?product=" + escaped[0]
      : "/" + escaped.join("/") + (tail.endsWith("/") ? "/" : "");
    return { url: site + path, slug, plain };
  }
  function addresses(site, raw) {
    insist(typeof raw === "string" && raw.length <= 102400);
    const items = raw
      .trim()
      .split(/\r?\n/)
      .map((line) => product(site, line.trim()));
    insist(
      items.length > 0 &&
        items.length <= 100 &&
        items.every((x) => x.plain === items[0].plain) &&
        new Set(items.map((x) => x.slug)).size === items.length,
    );
    return items;
  }
  function endpoint(site, plain, route) {
    return (
      host(site) +
      (plain
        ? "/index.php?rest_route=/" + route + "&"
        : "/wp-json/" + route + "?")
    );
  }
  const fields =
    "id,sku,permalink,type,prices,is_purchasable,is_in_stock,is_on_backorder";
  function query(site, plain, key, values, second = false, check = null) {
    insist(["include", "slug"].includes(key));
    insist(check === null || validCheck(check));
    return (
      endpoint(site, plain, "wc/store/v1/products") +
      "per_page=100&_fields=" +
      fields +
      (check
        ? ",extensions.offerwatch-delivery&offerwatch_check=" + check
        : "") +
      (second ? "&orderby=include" : "") +
      "&" +
      key +
      "=" +
      values.map(encodeURIComponent).join(",")
    );
  }
  function chunks(values, build) {
    const groups = [];
    let block = [];
    for (const v of values) {
      if (block.length && build([...block, v]).length > 1800) {
        groups.push(block);
        block = [];
      }
      block.push(v);
      insist(build(block).length <= 1800);
    }
    if (block.length) groups.push(block);
    return groups;
  }
  const id = (n) => Number.isSafeInteger(n) && n > 0 && n <= 1e12;
  const validCheck = (value) =>
    typeof value === "string" && /^[0-9a-f]{32}$/.test(value);
  const timely = (row) =>
    id(row.until) && row.until * 1000 - Date.now() >= 62000;
  function delivery(p, check, price) {
    const d = p.extensions?.["offerwatch-delivery"];
    const now = Date.now();
    insist(
      validCheck(check) &&
        d?.check === check &&
        d.profile === "KR-single-no-extras-v1" &&
        d.id === p.id &&
        d.sku === p.sku &&
        d.unit === price &&
        (d.shipping === 0 || id(d.shipping)) &&
        id(d.total) &&
        d.total === price + d.shipping &&
        id(d.read) &&
        d.read * 1000 <= now + 3000 &&
        now - d.read * 1000 <= 20000 &&
        timely(d) &&
        d.until <= d.read + 86400 &&
        (d.sale_from === 0 || (id(d.sale_from) && d.sale_from <= d.read)) &&
        (d.sale_end === 0 || (id(d.sale_end) && d.sale_end >= d.until)),
    );
    return {
      shipping: d.shipping,
      total: d.total,
      until: d.until,
      saleFrom: d.sale_from,
      saleEnd: d.sale_end,
    };
  }
  function agrees(a, b) {
    return (
      !!a &&
      !!b &&
      timely(b) &&
      [
        "id",
        "sku",
        "url",
        "price",
        "shipping",
        "total",
        "until",
        "saleFrom",
        "saleEnd",
      ].every((k) => a[k] === b[k])
    );
  }
  function quote(site, p, check = null) {
    const price = p?.prices;
    insist(
      id(p?.id) &&
        p.type === "simple" &&
        typeof p.sku === "string" &&
        p.sku !== "0" &&
        /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(p.sku) &&
        price?.currency_code === "KRW" &&
        price.currency_minor_unit === 0 &&
        price.price_range == null &&
        typeof price.price === "string" &&
        /^[1-9]\d{0,11}$/.test(price.price) &&
        p.is_purchasable === true &&
        p.is_in_stock === true &&
        p.is_on_backorder === false,
    );
    return {
      id: p.id,
      sku: p.sku,
      url: product(site, p.permalink).url,
      price: Number(price.price),
      ...(check === null ? {} : delivery(p, check, Number(price.price))),
    };
  }
  function bind(site, targets, page, check = null) {
    insist(Array.isArray(page) && page.length === targets.length);
    const rows = page.map((p) => quote(site, p, check));
    const byUrl = new Map(rows.map((row) => [row.url, row]));
    insist(
      new Set(rows.map((r) => r.id)).size === rows.length &&
        new Set(rows.map((r) => r.sku.toLowerCase())).size === rows.length &&
        byUrl.size === rows.length,
    );
    return targets.map(({ url }) => {
      insist(byUrl.has(url));
      return byUrl.get(url);
    });
  }
  // Skip an unverified product without turning the rest of the batch into a miss.
  function compare(site, watched, page, limit, check = null) {
    insist(id(limit) && Array.isArray(page) && page.length <= watched.length);
    const expected = new Map(watched.map((row) => [row.id, row]));
    const seen = new Set(),
      prices = new Map(),
      quotes = new Map(),
      low = [];
    for (const p of page) {
      insist(expected.has(p?.id) && !seen.has(p.id));
      seen.add(p.id);
      const w = expected.get(p.id);
      insist((check === null ? w.price : w.total) > limit);
      let row;
      try {
        row = quote(site, p, check);
      } catch {
        continue;
      }
      if (row.sku !== w.sku || row.url !== w.url) continue;
      const amount = row.total ?? row.price;
      quotes.set(row.id, row);
      prices.set(row.id, amount);
      if (amount <= limit) low.push(w);
    }
    return { prices, low, quotes };
  }
  function parse(body) {
    // JSON.parse checks syntax. Reject ambiguous duplicate member names too.
    const data = JSON.parse(body),
      stack = [];
    for (const [token] of body.matchAll(/"(?:[^"\\]|\\.)*"\s*:?|[{}]/g)) {
      if (token === "{") {
        insist(stack.length < 32);
        stack.push(new Set());
      } else if (token === "}") stack.pop();
      else if (token.endsWith(":")) {
        const name = JSON.parse(token.slice(0, -1));
        insist(!stack.at(-1).has(name));
        stack.at(-1).add(name);
      }
    }
    return data;
  }
  // The board may only suppress an unchanged round. A transition, including
  // rearming a watch, still needs the normal two fresh Store API readings.
  function alive(s, site, now = Date.now()) {
    insist(
      (s?.format === "ow-signal-1" || s?.format === "ow-trail-1") &&
        s.origin === host(site) &&
        validCheck(s.tag) &&
        id(s.at) &&
        id(s.read) &&
        s.read <= s.at &&
        now >= s.at * 1000 &&
        now - s.at * 1000 <= 5000 &&
        now - s.read * 1000 < (s.format === "ow-trail-1" ? 90000 : 300000),
    );
    if (s.format === "ow-trail-1") {
      insist(
        Array.isArray(s.rows) &&
          s.rows.length <= 16 &&
          (s.from === null
            ? s.rows.length === 0
            : validCheck(s.from) && s.from !== s.tag && s.rows.length > 0),
      );
      if (Object.hasOwn(s, "via"))
        insist(
          s.from !== null &&
            validCheck(s.via) &&
            s.via !== s.tag &&
            s.via !== s.from,
        );
      return readRows(s.rows, s.read);
    }
  }
  // A complete update starting at the exact prior verdict can only
  // authorize another quiet round. A crossing still goes through the seller.
  function advance(s, site, memo, active, limit, now = Date.now()) {
    const changed = alive(s, site, now);
    insist(
      changed &&
        active.length > 0 &&
        id(limit) &&
        validCheck(memo?.tag) &&
        (s.from === memo.tag || s.via === memo.tag) &&
        s.at >= memo.at &&
        s.read >= memo.read &&
        id(memo.until) &&
        memo.until * 1000 - now >= 62000,
    );
    const affected = active.filter((r) => changed.has(r.id));
    insist(unchanged(changed, affected, limit, now));
    return {
      tag: s.tag,
      read: s.read,
      at: s.at,
      until: Math.min(
        memo.until,
        ...affected.map((r) => changed.get(r.id).until),
      ),
    };
  }
  function quiet(value, site, active, limit, now = Date.now(), pulse = null) {
    if (pulse) {
      alive(pulse, site, now);
      insist(value?.tag === pulse.tag && value.read === pulse.read);
    }
    insist(
      value?.format === "offerwatch-kr-1" &&
        value.origin === host(site) &&
        id(value.read) &&
        now >= value.read * 1000 &&
        (pulse || now - value.read * 1000 <= 15000) &&
        Array.isArray(value.rows) &&
        value.rows.length > 0 &&
        value.rows.length <= 100 &&
        active.length > 0 &&
        id(limit),
    );
    const byId = readRows(value.rows, value.read);
    if (pulse?.format === "ow-trail-1") {
      for (const change of pulse.rows) {
        const row = value.rows.find((v) => v[0] === change[0]);
        insist(row && row.every((v, i) => v === change[i]));
      }
    }
    return unchanged(byId, active, limit, now);
  }
  function readRows(rows, read) {
    const byId = new Map(),
      codes = new Set();
    for (const row of rows) {
      insist(Array.isArray(row) && row.length === 5);
      const [key, sku, unit, fee, until] = row;
      insist(
        id(key) &&
          !byId.has(key) &&
          typeof sku === "string" &&
          sku !== "0" &&
          /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/.test(sku) &&
          !codes.has(sku.toLowerCase()) &&
          id(unit) &&
          (fee === 0 || id(fee)) &&
          id(unit + fee) &&
          id(until) &&
          until > read &&
          until <= read + 86400,
      );
      byId.set(key, { sku, total: unit + fee, until });
      codes.add(sku.toLowerCase());
    }
    return byId;
  }
  function unchanged(byId, active, limit, now) {
    return active.every((item) => {
      const v = byId.get(item.id);
      return (
        v?.sku === item.sku &&
        v.until * 1000 - now >= 62000 &&
        v.total > limit === item.ready
      );
    });
  }
  async function get(url, signal, board = false) {
    const r = await fetch(url, {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
      signal,
      headers: { Accept: "application/json" },
    });
    const age = r.headers.get("age"),
      date = Date.parse(r.headers.get("date"));
    insist(
      r.status === 200 &&
        r.url === new URL(url).href &&
        !r.redirected &&
        /^application\/json(?:;|$)/i.test(r.headers.get("content-type")) &&
        (age === null ||
          age === "0" ||
          (board && /^(?:[1-9]|1[0-5])$/.test(age))) &&
        r.headers.get("date") === new Date(date).toUTCString() &&
        Math.abs(Date.now() - date) <= 30000,
    );
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let n = 0,
      text = "";
    for await (const bytes of r.body) {
      n += bytes.length;
      insist(n <= (board ? 16384 : 512000));
      text += decoder.decode(bytes, { stream: true });
    }
    return parse(text + decoder.decode());
  }
  return {
    host,
    product,
    addresses,
    endpoint,
    fields,
    query,
    id,
    chunks,
    bind,
    agrees,
    timely,
    compare,
    quiet,
    alive,
    advance,
    parse,
    get,
    insist,
  };
})();
if (typeof module !== "undefined") module.exports = proof;
