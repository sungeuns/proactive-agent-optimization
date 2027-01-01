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

  if (!a || !/^\/doc\/[0-5]$/.test(req.url)) {
    res.writeHead(404);
    res.end();
    return;
  }
  const index = Number(req.url.at(-1)),
    body = a.docs[index];
  const row = {
    index,
    begin: clock(),
    tls: req.socket.getProtocol(),
    bytes: Buffer.byteLength(body),
    sha: crypto.createHash("sha256").update(body).digest("hex"),
  };
  a.log.push(row);
  setTimeout(() => {
    row.end = clock();
    res.writeHead(200, {
      "Content-Type": index % 2 ? "application/json" : "text/html",
      "Cache-Control": "no-store",
    });
    res.end(body);
  }, 150);
}
async function experiment({ approval, withdraw, order }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const start = Date.now(),
    time = () => Date.now() - start;
  const wait = (ms) =>
    new Promise((r) => setTimeout(r, Math.max(0, ms - time())));
  let consent = true,
    done = false;
  const slots = Array.from({ length: 8 }, (_, index) => {
    const box = document.createElement("p");
    box.style.cssText = "margin:0;height:52px;font:18px sans-serif";
    return { index, box, seen: [], draw: null, hidden: null };
  });
  for (const i of order) main.append(slots[i].box);
  function remove(s) {
    if (s.box.textContent) {
      s.hidden = time();
      s.box.textContent = "";
    }
    s.gate?.close();
  }
  function sample() {
    if (done) return;
    for (const s of slots) {
      const b = s.box.getBoundingClientRect();
      if (!s.box.textContent) continue;
      if (!s.gate.allowed()) {
        remove(s);
        continue;
      }
      if (
        document.visibilityState === "visible" &&
        b.top >= 0 &&
        b.bottom < innerHeight &&
        document.elementFromPoint(b.left + 4, b.top + 6) === s.box
      )
        s.seen.push([time(), s.box.textContent]);
    }
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
  const docs = await Promise.all(
    Array.from({ length: 6 }, async (_, i) => {
      const r = await fetch("/doc/" + i, {
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
      });
      if (r.status !== 200) throw Error("read");
      return await r.text();
    }),
  );
  const received = time();
  for (const s of slots) {
    const i = s.index < 6 ? s.index : s.index === 6 ? 3 : 5;
    s.gate = Honour.open(
      docs[i],
      i % 2 === 0,
      { shop: "Lab", sku: "OA", zone: "04524" },
      {
        publicTerms: true,
        approval,
        linked: s.index === 6,
        now: Date.now,
        allowed: () => consent,
      },
    );
  }
  const raw = slots.map((s) => s.gate.csv);
  const checks = await window.local("inspect", { raw, start });
  for (const s of slots) {
    const c = checks[s.index];
    if (
      c.status === "check" &&
      c.items[0].sku === "OA" &&
      c.items[0].total === s.gate.view.ceiling &&
      c.items[0].revision === 3 &&
      s.gate.allowed(1000)
    ) {
      s.box.textContent = "OA · " + s.gate.view.ceiling + "원 이하";
      s.draw = time();
    }
  }
  await wait(650);
  const revoke = withdraw ? time() : null;
  if (withdraw) {
    consent = false;
    slots.forEach(remove);
  }
  await window.local("change", {});
  await wait(1350);
  const last = slots[7];
  if (last.box.textContent && !last.gate.check(await window.local("check", {})))
    remove(last);
  await wait(1700);
  const act = time();
  const requested = slots
    .filter((s) => s.box.textContent && s.gate.allowed())
    .map((s) => s.index);
  const receipts = await window.local("act", { requested });
  const decisions = slots.map(
    (s) =>
      requested.includes(s.index) && s.gate.check(receipts[s.gate.view.route]),
  );
  for (const s of slots) if (!decisions[s.index]) remove(s);
  await wait(2260);
  slots.forEach(remove);
  done = true;
  return {
    start,
    received,
    revoke,
    act,
    requested,
    decisions,
    end: time(),
    blank: !main.innerText.trim(),
    rows: slots.map(({ index, seen, draw, hidden, gate }) => ({
      index,
      seen,
      draw,
      hidden,
      view: gate.view,
    })),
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
    for (const name of ["crossing", "honour"])
      await page.addScriptTag({
        path: path.resolve("tools/offerwatch_renew_" + name + ".js"),
      });
    await page.exposeFunction("local", ask);
    out({ op: "ready", version: browser.version() });
    const lines = createInterface({ input: process.stdin });
    let task = Promise.resolve();
    for await (const line of lines) {
      const x = JSON.parse(line);
      if (x.op === "stop") break;
      if (x.op === "run") {
        active = { ...x, log: [] };
        task = page
          .evaluate(experiment, {
            approval: x.approval,
            withdraw: x.withdraw,
            order: x.order,
          })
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
