"use strict";

// The isolated reader sees today's guest quote and a clock, never the seller's
// fixture name or oracle. Resolve only the generated sibling in this local lab.
function installWire() {
  const check = (ok) => {
    if (!ok) throw Error("Invalid local quote or saved watch");
  };
  const validLink = (s) =>
    typeof s === "string" && /^notice-[a-f0-9]{16}\.json$/.test(s);
  const validTag = (s) =>
    typeof s === "string" && /^W\/"[a-f0-9]{64}"$/.test(s);
  const discovers = (id) => ["link", "fresh", "confirm"].includes(id);
  const amount = (n) => Number.isSafeInteger(n) && n >= 0 && n <= 999999999;
  function validate(id, s) {
    check(
      (s.link === null || (discovers(id) && validLink(s.link))) &&
        (id === "tag" ? validTag(s.etag) : s.etag === null) &&
        amount(s.unit) &&
        s.unit > 0 &&
        amount(s.shipping),
    );
  }
  function discover(doc) {
    const links = doc.querySelectorAll(
      'head link[rel~="describedby"][type="application/json"]',
    );
    if (links.length !== 1 || doc.querySelector("base[href]")) return null;
    const value = links[0].getAttribute("href");
    return validLink(value) ? value : null;
  }
  function parse(body) {
    let data;
    try {
      data = JSON.parse(body);
    } catch {
      return null;
    }
    if (
      !data ||
      data.sku !== "LEAD-B" ||
      !amount(data.unit) ||
      !data.unit ||
      !amount(data.shipping) ||
      !Number.isSafeInteger(data.asOf) ||
      data.asOf < 0
    )
      return null;
    // The experimental endpoint uses one canonical, four-field representation.
    const { sku, unit, shipping, asOf } = data;
    return JSON.stringify({ sku, unit, shipping, asOf }) === body ? data : null;
  }
  async function observe(id, prior, now, limit) {
    check(["full", "tag", "link", "fresh", "confirm"].includes(id));
    if (prior) validate(id, prior);
    const product = new URL("watch/" + id + "/product", location.href);
    check(
      location.hostname === "127.0.0.1" &&
        product.origin === location.origin &&
        product.protocol === "http:",
    );
    const load = async (name, headers = {}) => {
      check(name === "product" || validLink(name));
      const response = await fetch(new URL(name, product), {
        headers,
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
      });
      return response;
    };
    let link = prior?.link ?? null,
      etag = prior?.etag ?? null;
    function result(source, { unit, shipping }) {
      const saved = { link, etag, unit, shipping };
      validate(id, saved);
      return { saved, seen: { unit, shipping, source } };
    }
    let reason = "product";
    if (link !== null) {
      const response = await load(link);
      const body = await response.text();
      const notice =
        response.status === 200 &&
        response.headers.get("content-type") ===
          "application/json; charset=utf-8"
          ? parse(body)
          : null;
      if (response.status === 404) reason = "missing";
      else if (!notice) reason = "invalid";
      else if (id !== "link" && (now < notice.asOf || now - notice.asOf >= 60))
        reason = "age";
      else if (id === "confirm" && notice.unit + notice.shipping <= limit)
        reason = "confirm";
      else return result("notice", notice);
    }
    const full = await load("product", etag ? { "If-None-Match": etag } : {});
    if (full.status === 304) {
      check(etag && full.headers.get("etag") === etag);
      return result("cached", prior);
    }
    check(
      full.status === 200 &&
        full.headers.get("content-type") === "text/html; charset=utf-8",
    );
    const html = await full.text();
    const quote = window.readListing(html, "LEAD-B");
    if (id === "tag") etag = full.headers.get("etag");
    if (!prior && discovers(id))
      link = discover(new DOMParser().parseFromString(html, "text/html"));
    return result(reason, quote);
  }
  window.wireReader = { validate, observe, parse, discover };
}
module.exports = { installWire };
