"use strict";
// Conservative HTML/Markdown subset for the local single-item experiment.
// Only an explicit Markdown preference can change the default representation.
function representation(accept) {
  if (accept === undefined) return "html";
  if (typeof accept !== "string" || accept.length > 4096) return null;
  if (accept.includes('"') || /[\r\n]/.test(accept)) return null;
  const q = new Map();
  for (const raw of accept.toLowerCase().split(",")) {
    const [media, ...params] = raw.split(";").map((v) => v.trim());
    if (!["text/html", "text/markdown", "text/*", "*/*"].includes(media))
      continue;
    if (q.has(media) || params.length > 1) return null;
    let weight = 1;
    if (params.length) {
      const m = /^q=(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)$/.exec(params[0]);
      if (!m) return null;
      weight = Number(m[1]);
    }
    q.set(media, weight);
  }
  const html = q.get("text/html") ?? q.get("text/*") ?? q.get("*/*") ?? 0;
  const md = q.get("text/markdown") ?? 0;
  return md > html ? "markdown" : html > 0 ? "html" : null;
}
function choose(pages, accept) {
  if (
    !pages ||
    !["notice.html", "notice.md"].every(
      (key) =>
        Object.hasOwn(pages, key) &&
        typeof pages[key] === "string" &&
        pages[key].trim(),
    )
  ) {
    throw new TypeError("Expected two nonempty generated notices");
  }
  const mode = representation(accept);
  return {
    status: mode ? 200 : 406,
    body: mode ? pages[mode === "html" ? "notice.html" : "notice.md"] : "",
    headers: {
      "Content-Type":
        (mode ? "text/" + mode : "text/plain") + "; charset=utf-8",
      Vary: "Accept",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  };
}
module.exports = { choose, representation };
