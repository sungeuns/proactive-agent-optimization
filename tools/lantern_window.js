"use strict";

// A host supplies verified Store API JSON and the saved, permitted watch.
// This browser reader never follows a link or returns a price or a receipt.
(() => {
  const skuShape = /^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/;
  const markup =
    /^<\/?(?:article|section|div|h3|h4|p|b|strong|em|span|s|small|aside|table|caption|thead|tbody|tr|td|th|ul|ol|li|dl|dd|dt)>$|^<br>$|^<(?:b|strong|em|span|td|dd) data-ow-code="">$/;
  const stamp = /(?<!\d)(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) KST(?![a-zA-Z0-9])/g;
  const codes = /(?<![\w-])[A-Z]{4}\d{4}(?![\w-])/g;
  const inline = new Set(["b", "strong", "em", "span", "s", "small"]);

  function validLink(value) {
    if (
      typeof value !== "string" ||
      value.length > 2048 ||
      !/^https?:\/\/[^/]/.test(value) ||
      /[\s\\#]/.test(value)
    )
      return false;
    const url = new URL(value);
    return Boolean(url.hostname) && !url.username && !url.password;
  }

  function target(w, page) {
    if (
      w.allowed !== true ||
      page.fresh !== true ||
      typeof w.merchant !== "string" ||
      !/^[a-z][a-z0-9-]{0,47}$/.test(w.merchant) ||
      page.merchant !== w.merchant ||
      !Number.isSafeInteger(w.now) ||
      w.now < 0 ||
      !Number.isSafeInteger(w.item) ||
      w.item <= 0 ||
      typeof w.sku !== "string" ||
      !skuShape.test(w.sku) ||
      !validLink(w.link) ||
      !Array.isArray(page.rows) ||
      page.total !== page.rows.length ||
      page.total > 100
    )
      return null;
    const ids = new Set();
    let description = null;
    for (const row of page.rows) {
      if (
        !Number.isSafeInteger(row.id) ||
        row.id <= 0 ||
        ids.has(row.id) ||
        typeof row.sku !== "string" ||
        typeof row.permalink !== "string"
      )
        return null;
      ids.add(row.id);
      if (row.id === w.item) {
        if (
          row.sku !== w.sku ||
          row.type !== "simple" ||
          row.is_password_protected !== false ||
          row.permalink !== w.link
        )
          return null;
        description = row.short_description;
      } else if (row.sku === w.sku || row.permalink === w.link) return null;
    }
    return description;
  }

  function visible(node, depth = 0, skipOld = false) {
    if (depth > 12) throw new RangeError("Unsupported nesting");
    const parts = [];
    for (const child of node.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) parts.push(child.data);
      else if (skipOld && child.localName === "s") parts.push(" ");
      else {
        const text = visible(child, depth + 1, skipOld);
        parts.push(inline.has(child.localName) ? text : " " + text + " ");
      }
    }
    return parts.join("");
  }

  function read(html, sku, now) {
    if (
      typeof html !== "string" ||
      !html ||
      html.length > 4096 ||
      /[&\x00-\x08\x0b\x0c\x0e-\x1f]/.test(html)
    )
      return null;
    const normalized = html
      .replace(/\r\n?/g, "\n")
      .replaceAll("<br />", "<br>")
      .replaceAll(" data-ow-code>", ' data-ow-code="">')
      // Woo may omit the closing paragraph around the last small-print line.
      .replace(
        /(<p><small>[^<>]*(?:<span>[A-Z]{4}\d{4}<\/span>[^<>]*)?<\/small>)(?=<\/(?:div|article|section|aside)>)/g,
        "$1</p>",
      );
    // Admit only fixed text tags before parsing. No CSS, handlers or URL attributes.
    if (
      normalized
        .split(/(<[^<>]*>)/)
        .some((part, i) => (i % 2 ? !markup.test(part) : /[<>]/.test(part)))
    )
      return null;
    const template = document.createElement("template");
    template.innerHTML = normalized;
    // Reject markup that the browser needed to repair or move.
    if (template.innerHTML !== normalized) return null;
    const nodes = template.content.querySelectorAll("[data-ow-code]");
    if (
      nodes.length !== 1 ||
      nodes[0].closest("s") ||
      nodes[0].childElementCount
    )
      return null;
    const code = nodes[0].textContent;
    if (!/^[A-Z]{4}\d{4}$/.test(code)) return null;
    const text = visible(template.content).trim().replace(/\s+/g, " ");
    const skuPattern = new RegExp("(?<![\\w-])" + sku + "(?![\\w-])", "g");
    const found = text.match(codes) || [];
    if (
      text.length > 500 ||
      text.match(skuPattern)?.length !== 1 ||
      found.length > 2 ||
      new Set(found).size !== found.length ||
      !found.includes(code)
    )
      return null;
    const dates = Array.from(text.matchAll(stamp));
    if (dates.length !== 1) return null;
    if (template.content.querySelector("s")) {
      // Crossing out the sole product or deadline invalidates the association.
      const current = visible(template.content, 0, true).replace(/\s+/g, " ");
      if (
        current.match(skuPattern)?.length !== 1 ||
        current.match(stamp)?.[0] !== dates[0][0]
      )
        return null;
    }
    const [, date, time] = dates[0];
    const iso = date + "T" + time + ".000Z";
    const wall = Date.parse(iso);
    if (!Number.isFinite(wall) || new Date(wall).toISOString() !== iso)
      return null;
    const endMs = wall - 9 * 3600000;
    return now <= endMs - 600 ? { code, end: endMs / 1000 } : null;
  }

  globalThis.offerWatchCandidate = function offerWatchCandidate(watch, page) {
    try {
      const html = target(watch, page);
      return html ? read(html, watch.sku, watch.now) : null;
    } catch {
      return null;
    }
  };
})();
