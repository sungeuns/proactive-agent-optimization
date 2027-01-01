"use strict";

// Offline Chromium probe. Only the synthetic fixture generator feeds this helper.
const {readFileSync} = require("node:fs");
const {chromium} = require("playwright");
const {PNG} = require("pngjs");

async function inspect({terms, line}) {
  await document.fonts.ready;
  const root = document.documentElement;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  function boxes(value) {
    // Count the original terms separately from their repetition in the summary.
    const hits = nodes.filter(n => n.data.includes(value) && (value === line || n.data !== line));
    if (hits.length !== 1) return [];
    const node = hits[0];
    const start = node.data.indexOf(value);
    const range = document.createRange();
    range.setStart(node, start);
    range.setEnd(node, start + value.length);
    return [...range.getClientRects()].filter(b => b.width > 0 && b.height > 0);
  }
  const original = terms.map(boxes);
  const summary = boxes(line);
  const fits = b => b.left >= 0 && b.right <= root.clientWidth;
  const inView = b => fits(b) && b.top >= 0 && b.bottom <= root.clientHeight;
  // Mixed-script fragments on a single row can differ in height.
  function rows(rects) {
    let count = 0;
    let bottom = -Infinity;
    for (const rect of rects.slice().sort((a, b) => a.top - b.top)) {
      if (rect.top >= bottom) count++;
      bottom = Math.max(bottom, rect.bottom);
    }
    return count;
  }
  return {
    text: document.body.innerText,
    overflow: root.scrollWidth - root.clientWidth,
    termsFit: original.every(rects => rects.length && rects.every(fits)),
    firstScreen: original.every(rects => rects.length && rects.every(inView)),
    endRows: rows(original[2]),
    lineRows: rows(summary),
    lineFits: summary.length > 0 && summary.every(fits),
  };
}

async function accessibility(cdp) {
  const {nodes} = await cdp.send("Accessibility.getFullAXTree");
  const byId = new Map(nodes.map(n => [n.nodeId, n]));
  const outline = [];
  let text = "";
  function visit(node, depth) {
    if (!node.ignored && node.role.value !== "InlineTextBox") {
      const role = node.role.value;
      const name = node.name?.value ?? "";
      outline.push([depth, role, name]);
      if (role === "StaticText") text += name;
      depth++;
    }
    for (const id of node.childIds ?? []) visit(byId.get(id), depth);
  }
  visit(nodes[0], 0);
  return {
    outline: JSON.stringify(outline),
    time: outline.some(([, role]) => role === "time"),
    text,
  };
}

function compare(base, current, line, terms, extra) {
  const {png, dom, ax} = current;
  const clean = s => s.replace(/\s+/g, " ").trim();
  const original = s => extra ? s.replace(line, "") : s;
  return {
    same_pixels: png.width === base.png.width && png.height === base.png.height &&
      png.data.equals(base.png.data),
    same_text: dom.text === base.dom.text,
    same_ax_outline: ax.outline === base.ax.outline,
    ax_time: ax.time,
    ax_terms: terms.every(s => original(ax.text).includes(s)),
    visible_terms: dom.termsFit && terms.every(s => original(dom.text).includes(s)),
    first_screen: dom.firstScreen,
    original_text: clean(original(dom.text)) === clean(base.dom.text),
    overflow_px: dom.overflow,
    end_rows: dom.endRows,
    ...(extra ? {
      line_rows: dom.lineRows,
      line_fits: dom.lineFits && dom.text.split(line).length === 2,
      ax_line: ax.text.split(line).length === 2,
      page_growth_px: png.height - base.png.height,
    } : {}),
  };
}

async function main() {
  const {widths, height, fixtures, line} = JSON.parse(readFileSync(0, "utf8"));
  const browser = await chromium.launch({headless: true});
  try {
    const context = await browser.newContext({
      offline: true, javaScriptEnabled: false, serviceWorkers: "block",
      locale: "ko-KR", deviceScaleFactor: 1,
    });
    await context.route("**/*", route => route.abort());
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send("Accessibility.enable");
    const rows = [];
    for (const width of widths) {
      await page.setViewportSize({width, height});
      for (const {layout, modes, terms} of fixtures) {
        const measurements = {};
        let base;
        for (const [mode, html] of Object.entries(modes)) {
          await page.setContent(html);
          const dom = await page.evaluate(inspect, {terms, line});
          const ax = await accessibility(cdp);
          const png = PNG.sync.read(await page.screenshot({fullPage: true}));
          const current = {dom, ax, png};
          if (mode === "html") base = current;
          measurements[mode] = compare(base, current, line, terms, mode === "line");
        }
        rows.push({width, layout, measurements});
      }
    }
    process.stdout.write(JSON.stringify({
      chromium: browser.version(),
      playwright: require("playwright/package.json").version,
      pngjs: require("pngjs/package.json").version,
      rows,
    }));
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
