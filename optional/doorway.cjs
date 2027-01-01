"use strict";
const assert = require("node:assert/strict");
const { DatabaseSync } = require("node:sqlite");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");
const tool = require("../tools/doorway.cjs");

const send = (data) => process.stdout.write(JSON.stringify(data) + "\n");
const epoch = () => Math.floor(Date.now() / 1000);

// A separate frame for each reader. No SKU or total is rendered until a validated quote arrives.
function start({ modes, begin, length }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const results = { runs: [], writes: [], frames: 0, maxGap: 0, late: 0 };
  const nodes = new Map(),
    active = new Map();
  for (const key of modes) {
    const box = document.createElement("section");
    const value = document.createElement("strong");
    box.append(key, value);
    main.append(box);
    nodes.set(key, value);
  }
  const elapsed = () => Date.now() - begin;
  const clear = () => {
    if (elapsed() < length - 80)
      return setTimeout(clear, length - 80 - elapsed());
    for (const el of nodes.values()) el.textContent = "";
    results.clear = elapsed();
  };
  clear();
  window.notifyTrial = (entries) => {
    for (const [key, { sku, total }] of entries) {
      const el = nodes.get(key);
      assertEmpty(el);
      const t = elapsed();
      if (t >= length - 80) continue;
      el.textContent = sku + " · " + total.toLocaleString("ko-KR") + "원";
      results.writes.push([key, el.textContent, t]);
    }
    function assertEmpty(el) {
      if (!el || el.textContent) throw Error("Duplicate display");
    }
  };
  window.trialDone = new Promise((resolve) => {
    function tick() {
      const t = elapsed();
      if (t >= 0) {
        results.maxGap = Math.max(results.maxGap, t - (results.last || 0));
        results.last = t;
        results.frames++;
        for (const [key, el] of nodes) {
          if (!el.textContent) {
            active.delete(key);
            continue;
          }
          if (t >= length) results.late++;
          const r = el.getBoundingClientRect(),
            css = getComputedStyle(el);
          if (
            document.hidden ||
            r.width <= 0 ||
            r.height <= 0 ||
            r.top < 0 ||
            r.left < 0 ||
            r.right > innerWidth ||
            r.bottom > innerHeight ||
            css.visibility !== "visible" ||
            css.display === "none" ||
            Number(css.opacity) <= 0 ||
            document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2) !==
              el
          ) {
            active.delete(key);
            continue;
          }
          if (!active.has(key)) {
            const run = [key, el.textContent, t, t, 0];
            results.runs.push(run);
            active.set(key, run);
          }
          const run = active.get(key);
          run[3] = t;
          run[4]++;
        }
        if (t >= length + 100) {
          results.remaining = [...nodes.values()].filter(
            (el) => el.textContent,
          ).length;
          resolve(results);
          return;
        }
      }
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  });
}
async function main() {
  assert.deepEqual(process.argv.slice(2), ["--lab"]);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({
      offline: true,
      serviceWorkers: "block",
      viewport: { width: 1100, height: 720 },
    });
    const failures = [];
    page.on("request", () => failures.push("network"));
    page.on("pageerror", (e) => failures.push(e.message));
    await page.setContent(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><style>body{font:20px system-ui;background:#f3f5f0;color:#123830;padding:32px}main{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}section{background:white;padding:24px}strong{display:block;font-size:24px;margin:12px 0}</style><h1>선택한 상품의 배송 포함 금액</h1><main></main></html>',
    );
    for (const name of ["signpost", "doorway"])
      await page.addScriptTag({
        path: require.resolve("../tools/" + name + ".cjs"),
      });
    await page.evaluate(() => document.fonts.ready.then(() => true));
    const parse = (html, w, schema) =>
      page.evaluate(
        ({ html, w, schema }) => {
          const d = new DOMParser().parseFromString(html, "text/html");
          return Doorway.page(d, w, schema);
        },
        { html, w, schema },
      );
    send({ ready: browser.version() });
    let record, hints, readers, begin;
    for await (const line of createInterface({ input: process.stdin })) {
      const msg = JSON.parse(line);
      if (msg === null) break;
      if (msg.op === "save" || msg.op === "open") {
        assert.match(msg.file, /^\/tmp\/doorway-[a-zA-Z0-9_-]+\/watch.sqlite$/);
        const db = new DatabaseSync(msg.file, { readOnly: msg.op === "open" });
        if (msg.op === "save") {
          const { items } = msg.record;
          const info = {};
          for (const [key, html] of Object.entries(msg.pages)) {
            const data = await parse(html, items[0], false);
            const alt = await parse(html, items[0], true);
            if (data.unit !== 150000 || alt.unit !== 150000) {
              send({ error: "price", data: data.unit, alt: alt.unit });
              return;
            }
            assert(
              !data.links.some((h) => Object.hasOwn(h, "data-offerwatch")),
            );
            info[key] = tool.method(data.links);
          }
          assert(!info.base && info.inline.direct && !info.link.direct);
          db.exec("CREATE TABLE local(id INTEGER PRIMARY KEY, entry TEXT)");
          db.prepare("INSERT INTO local VALUES(1,?)").run(
            JSON.stringify({ record: msg.record, hints: info }),
          );
        }
        ({ record, hints } = JSON.parse(
          db.prepare("SELECT entry FROM local WHERE id=1").get().entry,
        ));
        db.close();
        send({ count: record.items.length, hints, errors: failures });
      } else if (msg.op === "start") {
        begin = msg.begin;
        readers = {};
        for (const key of tool.modes) {
          const reader = new tool.Reader(key, record, hints[key]);
          if (msg.revoked) reader.revoke();
          readers[key] = reader;
        }
        await page.evaluate(start, {
          modes: tool.modes,
          begin,
          length: msg.length,
        });
        send({ ready: true });
      } else if (msg.op === "request") {
        const requests = {};
        for (const [key, reader] of Object.entries(readers)) {
          const action = reader.request(epoch());
          if (action) requests[key] = action;
        }
        send({ requests, ms: Date.now() - begin });
      } else if (msg.op === "read") {
        const response = msg.response;
        if (msg.index !== null) {
          response.data = await parse(
            response.data,
            record.items[msg.index],
            msg.key === "schema",
          );
        }
        const item = readers[msg.key].read(response, epoch());
        send({
          key: msg.key,
          item,
          ms: Date.now() - begin,
          unit: response.data?.unit ?? null,
        });
      } else if (msg.op === "quote") {
        const shown = readers[msg.key].confirm(msg.quote, epoch());
        if (shown)
          await page.evaluate(
            (entry) => window.notifyTrial([entry]),
            [msg.key, shown],
          );
        send({ key: msg.key, shown, ms: Date.now() - begin });
      } else if (msg.op === "end") {
        const screen = await page.evaluate(() => window.trialDone);
        send({ screen, errors: failures });
      } else throw Error("Unexpected operation");
      assert.deepEqual(failures, []);
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
