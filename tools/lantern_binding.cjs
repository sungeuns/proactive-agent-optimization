"use strict";
// Offline example for a trusted host. Tool listings and model text are not grants.
const { isDeepStrictEqual: equal } = require("node:util");
const descriptor = require("../examples/lantern/contract.json");
const reader = require("./lantern_timing.cjs");
const B = require("./bookmark.cjs");
const time = (x) => Number.isSafeInteger(x) && x >= 1e9 && x < 1e10;
const tag = (x) => typeof x === "string" && /^[a-f0-9]{32}$/.test(x);
const fixed = "https://offerwatch.invalid";
const exact = (obj, keys) =>
  obj &&
  Object.getPrototypeOf(obj) === Object.prototype &&
  equal(Object.keys(obj).sort(), keys.split(" ").sort());
function allowed(grant, session, now) {
  try {
    if (
      !exact(
        grant,
        "watch merchant label purpose approved start end at early lead",
      ) ||
      !exact(session, "merchant watch trusted active tools") ||
      !tag(grant.watch) ||
      session.watch !== grant.watch ||
      session.active !== true ||
      session.trusted !== true ||
      grant.approved !== true ||
      session.merchant !== fixed ||
      grant.merchant !== fixed ||
      grant.label !== "LAB-LIGHTS" ||
      !["end", "global", "both"].includes(grant.purpose) ||
      typeof grant.early !== "boolean" ||
      ![now, grant.start, grant.at, grant.end].every(time) ||
      grant.start > now ||
      now >= grant.end ||
      grant.at < grant.start ||
      grant.at >= grant.end ||
      grant.end - grant.start > 86400 ||
      !Number.isInteger(grant.lead) ||
      grant.lead < 1 ||
      grant.lead > 3600 ||
      !Array.isArray(session.tools) ||
      session.tools.length > 100
    )
      return false;
    const entries = session.tools.filter(
      (t) => t.name === descriptor.tool.name,
    );
    if (entries.length !== 1) return false;
    const { description, ...core } = entries[0];
    return (
      Object.values(descriptor.descriptions).includes(description) &&
      equal(core, descriptor.tool)
    );
  } catch {
    return false;
  }
}
function plan(grant, session, check, now) {
  if (!allowed(grant, session, now) || !tag(check) || check === grant.watch)
    return null;
  if (now < grant.at && !grant.early) return null;
  return { name: descriptor.tool.name, arguments: { check } };
}
function decide(grant, session, check, response, now) {
  const hold = { state: "hold" };
  try {
    if (
      !plan(grant, session, check, now) ||
      !exact(response, "content isError structuredContent") ||
      response?.isError !== false ||
      !Array.isArray(response.content) ||
      response.content.length !== 1 ||
      !exact(response.content[0], "text type") ||
      response.content[0].type !== "text"
    )
      return hold;
    const text = response.content[0].text;
    if (typeof text !== "string" || Buffer.byteLength(text) > 2048) return hold;
    const obs = B.parse(text);
    if (
      !equal(obs, response.structuredContent) ||
      obs.read < grant.start ||
      (!grant.early && obs.read < grant.at)
    )
      return hold;
    const input = {
      now,
      at: Math.max(now, grant.at),
      lead: grant.lead,
      early: grant.early,
      limited: grant.purpose !== "end",
      label: grant.label,
      check,
      format: "json",
      body: text,
    };
    const valid = reader.run(JSON.stringify(input));
    if (valid.state === "hold" || grant.purpose !== "global") return valid;
    // A watch that opted in only to the shared quota cannot use expiry to advance.
    return {
      state:
        now >= grant.at || (grant.early && obs.last === true) ? "now" : "later",
    };
  } catch {
    return hold;
  }
}
module.exports = Object.freeze({ allowed, plan, decide });
