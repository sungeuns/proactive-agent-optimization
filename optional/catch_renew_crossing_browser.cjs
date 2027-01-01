"use strict";
// Local isolated experiment relay. Only the fixed synthetic shop is mounted.
const { chromium } = require("playwright");
const { createInterface } = require("node:readline");
const path = require("node:path");
const out = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const waiting = new Map();
let id = 0;
function ask(op, data) {
  return new Promise((resolve, reject) => {
    const handle = ++id;
    const timer = setTimeout(
      () => reject(Error("local adapter timeout")),
      20000,
    );
    waiting.set(handle, (response) => {
      clearTimeout(timer);
      resolve(response);
    });
    out({ op, handle, data });
  });
}

const https = require("node:https");
const fs = require("node:fs");
const crypto = require("node:crypto");
let active = null;
const clock = () => Date.now();
function serve(req, res) {
  const a = active;
  if (
    req.method !== "GET" ||
    req.socket.remoteAddress !== "127.0.0.1" ||
    req.headers.cookie ||
    req.headers.authorization
  ) {
    res.writeHead(403);
    res.end();
    return;
  }
  if (req.url === "/") {
    res.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    });
    res.end(
      '<!doctype html><meta charset="utf-8"><style>p{font:20px sans-serif;padding:10px;color:#133c34}</style><main></main>',
    );
    return;
  }
  if (!a || !/^\/(?:offers|group|cart\/OW-[A-H])$/.test(req.url)) {
    res.writeHead(404);
    res.end();
    return;
  }
  const log = { route: req.url, begin: clock(), tls: req.socket.getProtocol() };
  a.log.push(log);
  const error = req.url === "/offers" && a.fail;
  if (error) a.fail = false;
  (async () => {
    await new Promise((r) => setTimeout(r, 90));
    let body,
      code = 200;
    if (error) {
      body = "";
      code = 503;
    } else if (req.url === "/offers") body = a.doc;
    else if (req.url === "/group") body = a.group;
    else {
      const sku = req.url.slice(6);
      const bill = await ask("cart", { sku, zone: a.zone });
      body = JSON.stringify([
        a.head,
        ["Q", sku, bill.status, bill.total ?? 0, bill.finished],
      ]);
    }
    await new Promise((r) => setTimeout(r, 90));
    log.end = clock();
    log.code = code;
    log.bytes = Buffer.byteLength(body);
    log.sha = crypto.createHash("sha256").update(body).digest("hex");
    const html = a.method.endsWith("html") && req.url === "/offers";
    res.writeHead(code, {
      "Content-Type": html ? "text/html" : "application/json",
      "Content-Length": log.bytes,
      "Cache-Control": "no-store",
    });
    res.end(body);
  })().catch((e) => {
    console.error(e);
    res.destroy();
    out({ op: "error" });
  });
}
async function experiment({ method, zone }) {
  const start = Date.now(),
    origin = performance.now(),
    until = start + 1750;
  const now = () =>
    Math.max(Date.now(), Math.floor(start + performance.now() - origin));
  const scope = { shop: "Lab", zone };
  const trips = [];
  async function request(route, html = false) {
    for (let i = 0; i < 2; i++) {
      const record = { route, start: now() };
      trips.push(record);
      const response = await fetch(route, {
        cache: "no-store",
        redirect: "error",
        credentials: "omit",
        referrerPolicy: "no-referrer",
      });
      const raw = await response.text();
      record.code = response.status;
      record.end = now();
      if (i === 0 && response.status === 503 && route === "/offers") continue;
      if (response.status !== 200) throw Error("offline");
      return Crossing.parse(raw, html, scope, now());
    }
  }
  let group = method === "parallel" ? request("/group") : null;
  const prices = await request("/offers", method.endsWith("html"));
  const parsed = now();
  const checks = await window.readLocal(prices.csv, until);
  if (method === "after" && checks.items.length) group = request("/group");
  if (method.startsWith("joined-")) group = Promise.resolve(prices);
  const ready = now();
  const obtain = (sku) => request("/cart/" + sku);
  const visible = {},
    events = [],
    draw = {},
    calls = [];
  const shown = new Set(),
    visibleLast = new Set();
  const output = document.querySelector("main");
  const stopped = () => now() >= until - 40;
  let done;
  const closed = new Promise((resolve) => {
    done = resolve;
  });
  let raf,
    ended = false;
  function clear() {
    if (ended) return;
    ended = true;
    cancelAnimationFrame(raf);
    output.replaceChildren();
    done(now());
  }
  function sample() {
    if (stopped()) {
      clear();
      return;
    }
    const present = [];
    if (document.visibilityState === "visible") {
      for (const box of output.children) {
        const rect = box.getBoundingClientRect();
        if (
          box.checkVisibility({
            opacityProperty: true,
            visibilityProperty: true,
          }) &&
          rect.top >= 0 &&
          rect.bottom <= innerHeight &&
          rect.left >= 0 &&
          rect.right <= innerWidth &&
          rect.height > 0 &&
          document.elementFromPoint(rect.left + 4, rect.top + 5) === box
        ) {
          present.push(box.innerText);
        }
      }
    }
    const t = now();
    for (const line of present) {
      const list = (visible[line] ??= []);
      if (!visibleLast.has(line)) list.push([]);
      list.at(-1).push(t - start);
    }
    const key = present.join(",");
    if (key !== [...visibleLast].join(",")) events.push([t - start, key]);
    visibleLast.clear();
    for (const line of present) visibleLast.add(line);
    raf = requestAnimationFrame(sample);
  }
  raf = requestAnimationFrame(() => {
    raf = requestAnimationFrame(sample);
  });
  const timer = setTimeout(clear, Math.max(0, until - 40 - now()));
  const result = await FinishLine.run(
    {
      shop: "Lab",
      zone,
      checks,
      parallel: method === "serial-json" ? 1 : 2,
      wait: method === "wait-json",
    },
    {
      now,
      allowed: (r) =>
        !ended &&
        r.until === until &&
        r.shop === "Lab" &&
        r.zone === zone &&
        r.revision === 3 &&
        !shown.has(r.sku),
      async cart(request) {
        const begin = now();

        const receipts = await (group || obtain(request.sku));
        const answer = Crossing.match(prices, receipts, request, now());
        calls.push([
          request.sku,
          begin,
          now(),
          answer.status,
          answer.total ?? null,
        ]);
        return answer;
      },
      show(r) {
        if (ended || shown.has(r.sku) || now() + 1000 >= until) return false;
        const line = document.createElement("p");
        line.textContent = r.sku + " · " + r.total + "원";
        shown.add(r.sku);
        output.append(line);
        draw[r.sku] = now();
        return true;
      },
    },
  );
  const finished = now();
  const end = await closed;
  clearTimeout(timer);
  await new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  );
  return {
    trips,
    start,
    parsed,
    ready,
    draw,
    calls,
    events,
    visible,
    finished,
    end,
    result,
    blank: !output.children.length,
  };
}

async function main() {
  const dir = process.argv[2];
  const server = https.createServer(
    {
      key: fs.readFileSync(dir + "/key"),
      cert: fs.readFileSync(dir + "/cert"),
      minVersion: "TLSv1.3",
    },
    serve,
  );
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const home = "https://127.0.0.1:" + server.address().port;
  const browser = await chromium.launch({
    executablePath: "/chrome/chrome-headless-shell",
    args: ["--disable-gpu"],
  });
  try {
    // One private namespace, synthetic certificate, no external host route.
    const page = await browser.newPage({
      ignoreHTTPSErrors: true,
      viewport: { width: 390, height: 844 },
    });
    let err = false;
    page.on("pageerror", (e) => {
      console.error(e);
      err = true;
    });
    page.on("request", (r) => {
      if (new URL(r.url()).origin !== home) err = true;
    });
    await page.goto(home + "/");
    for (const name of ["finishline", "crossing"])
      await page.addScriptTag({
        path: path.resolve("tools/offerwatch_renew_" + name + ".js"),
      });
    await page.exposeFunction("readLocal", (raw, until) =>
      ask("inspect", { raw, until }),
    );
    out({ op: "ready", version: browser.version() });
    const lines = createInterface({ input: process.stdin });
    let task = Promise.resolve();
    for await (const line of lines) {
      const x = JSON.parse(line);
      if (x.op === "stop") break;
      if (x.op === "run") {
        active = { ...x, log: [] };
        task = page
          .evaluate(experiment, { method: x.method, zone: x.zone })
          .then((result) => {
            if (err) throw Error("Context");
            out({ op: "done", result, log: active.log });
            active = null;
          })
          .catch((e) => {
            console.error(e);
            out({ op: "error" });
          });
      } else {
        const cb = waiting.get(x.handle);
        waiting.delete(x.handle);
        cb(x.response);
      }
    }
    await task;
  } finally {
    await browser.close();
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
