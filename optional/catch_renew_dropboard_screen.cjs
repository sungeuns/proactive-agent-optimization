"use strict";
// Replay the serialized seller files over loopback with a real DOM. No outbound calls.
const http = require("node:http");
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");

async function run({ pages, schedule, caps }) {
  const root =
    '<!doctype html><html lang="ko"><meta charset="UTF-8"><title>OfferWatch</title><link rel="icon" href="data:,"><style>body{font:16px sans-serif;color:#142f35}main{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}article{padding:14px;background:#e3f7f1}p{border-bottom:1px solid #7bb}</style><main></main></html>';
  const calls = [];
  let addr;
  const server = http.createServer((req, res) => {
    assert.equal(req.headers.host, addr);
    assert.equal(req.method, "GET");
    if (req.url === "/") {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      return res.end(root);
    }
    const [blank, day, name] = req.url.split("/");
    assert.equal(blank, "");
    const body = pages[day][name];
    assert.equal(typeof body, "string");
    const size = Buffer.byteLength(body);
    const sock = req.socket;
    res.writeHead(200, {
      "Content-Type": name.endsWith(".html")
        ? "text/html; charset=utf-8"
        : "application/x-ndjson",
      "Content-Length": size,
      Connection: "close",
      "Cache-Control": "no-store",
    });
    res.end(body);
    calls.push([day, name, size, sock.bytesRead, sock.bytesWritten]);
  });
  await new Promise((yes, no) =>
    server.once("error", no).listen(0, "127.0.0.1", yes),
  );
  addr = "127.0.0.1:" + server.address().port;
  const origin = "http://" + addr;
  let browser;
  try {
    browser = await chromium.launch({ args: ["--disable-gpu"] });
    const page = await browser.newPage({
      viewport: { width: 1200, height: 820 },
      serviceWorkers: "block",
      locale: "ko-KR",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.route("**/*", (route) =>
      new URL(route.request().url()).origin === origin
        ? route.continue()
        : route.abort(),
    );
    await page.goto(origin);
    const records = [];
    for (const [mode, step, shift, days] of schedule) {
      const out = await page.evaluate(
        async ({ mode, days, caps }) => {
          const main = document.querySelector("main");
          const twoFrames = () =>
            new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(done)),
            );
          const effort = [];
          const name = mode === "adjacent" ? "prices.html" : mode;
          const read = async (day, file) => {
            const r = await fetch("/" + day + "/" + file, {
              credentials: "omit",
              cache: "no-store",
            });
            if (!r.ok) throw Error("unreadable daily frame");
            const body = await r.text();
            if (!file.endsWith(".html"))
              return body.trim()
                ? body
                    .trim()
                    .split("\n")
                    .map((t) => JSON.parse(t))
                : [];
            const doc = new DOMParser().parseFromString(body, "text/html");
            if (file === "woo.html")
              return [...doc.querySelectorAll("article")].map((a) => ({
                sku: a.querySelector("b").textContent,
                amount: Number(
                  a.querySelector(".amount").textContent.replace(/[^0-9]/g, ""),
                ),
              }));
            const cols = Array.from(
              doc.querySelectorAll("th"),
              (h) => h.textContent,
            );
            return [...doc.querySelectorAll("tbody tr")].map((tr) =>
              Object.fromEntries(
                [...tr.cells].map((td, i) => [
                  cols[i],
                  ["amount", "previous", "floor"].includes(cols[i])
                    ? Number(td.textContent)
                    : td.textContent,
                ]),
              ),
            );
          };
          const baseline = days[0],
            seen = new Set();
          let prev = new Map(),
            last;
          for (const day of days) {
            main.replaceChildren();
            const begin = performance.now();
            const file = day === baseline ? "prices.jsonl" : name;
            const rows = await read(day, file);
            const quotes = new Map(
              (await read(day, "cart.jsonl")).map((x) => [x.sku, x.amount]),
            );
            const candidates = [];
            for (const cap of caps) {
              const region = document.createElement("article");
              const title = document.createElement("h2");
              title.textContent = "예산 " + cap.toLocaleString("ko-KR") + "원";
              region.append(title);
              main.append(region);
              if (day === baseline) continue;
              for (const r of rows) {
                if (!(r.amount <= cap)) continue;
                let signal;
                const entry = r.entry ?? day;
                if (name.startsWith("windows."))
                  signal =
                    entry > baseline && r.floor <= cap && cap < r.previous;
                else if (name === "drops.jsonl") signal = cap < r.previous;
                else
                  signal =
                    prev.get(r.sku) > cap &&
                    (mode !== "adjacent" ||
                      Date.parse(day) - Date.parse(last) === 86400000);
                const id = JSON.stringify([cap, r.sku, entry]);
                if (!signal || seen.has(id)) continue;
                candidates.push([cap, r.sku, entry, r.amount]);
                if (quotes.get(r.sku) !== r.amount) continue;
                seen.add(id);
                const p = document.createElement("p");
                p.textContent =
                  r.sku + " · " + r.amount.toLocaleString("ko-KR") + "원";
                region.append(p);
              }
            }
            prev = new Map(rows.map((r) => [r.sku, r.amount]));
            last = day;
            await twoFrames();
            const shown = [];
            if (document.visibilityState !== "visible") throw Error("hidden");
            for (const [i, region] of [...main.children].entries()) {
              if (!region.querySelector("h2").checkVisibility())
                throw Error("hidden region");
              for (const p of region.querySelectorAll("p")) {
                const rect = p.getBoundingClientRect();
                if (
                  !p.checkVisibility() ||
                  rect.top < 0 ||
                  rect.bottom > innerHeight ||
                  rect.left < 0 ||
                  rect.right > innerWidth ||
                  !rect.width ||
                  !rect.height
                )
                  throw Error("invisible price");
                shown.push([caps[i], p.innerText]);
              }
            }
            effort.push({
              day,
              candidates,
              shown,
              us: Math.round((performance.now() - begin) * 1000),
            });
          }
          return effort;
        },
        { mode, days, caps },
      );
      records.push({ mode, step, shift, out });
    }
    assert.deepEqual(errors, []);
    return { browser: browser.version(), calls, records };
  } finally {
    if (browser) await browser.close();
    server.closeAllConnections();
    server.close();
  }
}
run(JSON.parse(fs.readFileSync(0, "utf8")))
  .then((r) => process.stdout.write(JSON.stringify(r)))
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
