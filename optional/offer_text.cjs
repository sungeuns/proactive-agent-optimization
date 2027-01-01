"use strict";

// Pipe a JSON array of synthetic pages to this optional, version-pinned lab.
// Pass the path of the trusted, installed OpenClaw CLI as the only argument.
// Call the extraction runtime directly, without a browser, provider or Gateway.
const {readFileSync, realpathSync} = require("node:fs");
const {dirname, join} = require("node:path");
const {pathToFileURL} = require("node:url");

async function main() {
  if (process.argv.length !== 3) throw new Error("Expected path to OpenClaw");
  const root = dirname(realpathSync(process.argv[2]));
  const manifest = dir => JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
  const {name, version} = manifest(root);
  if (name !== "openclaw" || version !== "2026.12.12") {
    throw new Error("Requires the tested OpenClaw 2026.12.12 extraction runtime");
  }
  const inputs = JSON.parse(readFileSync(0, "utf8"));
  if (!Array.isArray(inputs) || !inputs.length || inputs.length > 2048 ||
      !inputs.every(s => typeof s === "string" && s.length <= 16384)) {
    throw new Error("Expected 1–2048 HTML strings of up to 16384 characters each");
  }
  const runtime = join(root, "dist/extensions/web-readability/web-content-extractor.runtime.js");
  const {extractReadabilityContent} = await import(pathToFileURL(runtime).href);
  const extract = (html, extractMode) =>
    extractReadabilityContent({html, extractMode, url: "https://shop.invalid/product"});
  const pages = [];
  for (const html of inputs) {
    const markdown = await extract(html, "markdown");
    const text = await extract(html, "text");
    if (markdown?.title !== text?.title) throw new Error("Inconsistent extracted titles");
    pages.push({
      markdown: markdown?.text ?? null,
      text: text?.text ?? null,
      title: text?.title ?? null,
    });
  }
  process.stdout.write(JSON.stringify({
    openclaw: version,
    extractor: "web-readability",
    readability: manifest(join(root, "node_modules/@mozilla/readability")).version,
    linkedom: manifest(join(root, "node_modules/linkedom")).version,
    pages,
  }) + "\n");
}

main().catch(error => { console.error(error.message); process.exitCode = 1; });
