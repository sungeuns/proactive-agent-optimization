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

  if (req.url === "/events" && a) {
    a.stream = res;
    res.writeHead(200, {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-store",
    });
    res.write("data: ready\n\n");
    function signal(event) {
      const stamp = clock(),
        item = [a.approval.terms[6], stamp, event];
      const log = { sent: stamp, event };
      a.log.push(log);
      setTimeout(() => {
        if (a.stream) {
          log.relayed = clock();
          res.write("data: " + JSON.stringify(item) + "\n\n");
        }
      }, 90);
    }
    a.signal = signal;
    signal("ok");
    a.timer = setInterval(() => signal("ok"), 50);
    return;
  }
  if (!a || req.url !== "/public") {
    res.writeHead(404);
    res.end();
    return;
  }
  setTimeout(() => {
    res.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
    });
    res.end(a.docs[5]);
  }, 150);
}
async function processLocal(op, data) {
  const a = active;
  if (op === "inspect")
    data.raw = [a.narrow, a.narrow, ...Array(6).fill(data.csv)];
  if (op === "inspect") delete data.csv;
  if (op === "change") {
    const early = [
      "stock",
      "fee",
      "cancel",
      "lostFee",
      "lostStock",
      "outage",
    ].includes(a.mode);
    if (early) clearInterval(a.timer);
    if (["stock", "fee", "cancel"].includes(a.mode)) a.signal("before");
    const value = await ask(op, data);
    if (["blind", "lostBlind", "lateBlind", "lateFee"].includes(a.mode))
      clearInterval(a.timer);
    if (["stock", "fee", "blind", "lateFee"].includes(a.mode))
      a.signal("after");
    return value;
  }
  return await ask(op, data);
}
async function experiment({ approval, order, late }) {
  const main = document.querySelector("main");
  main.replaceChildren();
  const wire = new EventSource("/events");
  let start,
    done = false;
  const now = () => Date.now() - start;
  const wait = (ms) =>
    new Promise((r) => setTimeout(r, Math.max(0, ms - now())));
  const slots = Array.from({ length: 4 }, (_, index) => {
    const box = document.createElement("p");
    box.style.cssText = "margin:0;height:52px;font:18px sans-serif";
    const token =
      index === 0 || index === 3
        ? null
        : HonourWindow.create({
            now: Date.now,
            key: approval.terms[6],
            uncertainty: 0,
            period: 200,
          });
    return {
      index,
      box,
      seen: [],
      draw: null,
      hidden: null,
      off: false,
      token,
    };
  });
  for (const i of order) if (i < 4) main.append(slots[i].box);
  function clear(s) {
    if (s.box.textContent) {
      s.hidden = now();
      s.box.textContent = "";
    }
    s.off = true;
    s.token?.stop();
    s.gate?.close();
  }
  const messages = [];
  function live(s) {
    return !s.off && (!s.token || s.token.visible()) && s.gate?.allowed();
  }
  await new Promise((resolve, reject) => {
    wire.onerror = () => reject(Error("SSE"));
    wire.onmessage = (e) => {
      if (e.data === "ready") return resolve();
      const message = JSON.parse(e.data);

      messages.push({
        received: Date.now(),
        sent: message[1],
        event: message[2],
      });
      for (const s of slots) {
        if (s.token && !s.token.update(message)) clear(s);
      }
    };
  });
  start = Date.now();
  function sample() {
    if (done) return;
    for (const s of slots) {
      if (!s.box.textContent) continue;
      if (!live(s)) {
        clear(s);
        continue;
      }
      const b = s.box.getBoundingClientRect();
      if (
        document.visibilityState === "visible" &&
        b.top >= 0 &&
        b.bottom < innerHeight &&
        document.elementFromPoint(b.left + 4, b.top + 6) === s.box
      )
        s.seen.push([now(), s.box.textContent]);
    }
    requestAnimationFrame(sample);
  }
  requestAnimationFrame(sample);
  const response = await fetch("/public", {
    cache: "no-store",
    credentials: "omit",
    redirect: "error",
  });
  if (response.status !== 200) throw Error("read");
  const body = await response.text(),
    received = now();
  for (const s of slots)
    s.gate = Honour.open(
      body,
      false,
      { shop: "Lab", sku: "OA", zone: "04524" },
      { publicTerms: true, approval, now: Date.now, allowed: () => true },
    );
  const checks = await window.local("inspect", {
    csv: slots[0].gate.csv,
    start,
  });
  for (const s of slots)
    if (s.index !== 3 && checks[2].status === "check" && live(s)) {
      s.box.textContent = "OA · " + s.gate.view.ceiling + "원 이하";
      s.draw = now();
    }
  await wait(650);
  if (!late) await window.local("change", {});
  await wait(1350);
  const final = await window.local("check", {});
  for (const s of slots)
    if (s.box.textContent && !s.gate.check(final)) clear(s);

  const refreshed = now();
  for (const s of [slots[2], slots[3]]) {
    if (s.box.textContent || checks[2].status !== "check") continue;
    const renewed = Honour.open(
      body,
      false,
      { shop: "Lab", sku: "OA", zone: "04524" },
      { publicTerms: true, approval, now: Date.now, allowed: () => true },
    );
    if (!renewed.check(final) || !renewed.allowed(1100) || now() >= 1750)
      continue;
    s.gate = renewed;
    s.off = false;
    s.token = null;
    s.firstClose = s.hidden;
    s.reopen = now();
    s.box.textContent = "OA · " + s.gate.view.ceiling + "원 이하";
  }
  if (late) {
    await wait(1950);
    await window.local("change", {});
  }
  await wait(2850);
  const act = now();
  const requested = slots
    .filter((s) => s.box.textContent && live(s))
    .map((s) => s.index);
  const receipts = await window.local("act", { requested });
  const decisions = slots.map(
    (s) => requested.includes(s.index) && s.gate.check(receipts.cap),
  );
  for (const s of slots) if (!decisions[s.index]) clear(s);
  await wait(3160);
  slots.forEach(clear);
  done = true;
  wire.close();
  return {
    start,
    received,
    act,
    requested,
    decisions,
    end: now(),
    blank: !main.innerText.trim(),
    messages,
    refreshed,
    rows: slots.map(
      ({ index, seen, draw, hidden, gate, reopen, firstClose }) => ({
        index,
        seen,
        draw,
        hidden,
        view: gate.view,
        reopen: reopen ?? null,
        firstClose: firstClose ?? null,
      }),
    ),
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
    for (const name of ["crossing", "honour", "honour_window"])
      await page.addScriptTag({
        path: path.resolve("tools/offerwatch_renew_" + name + ".js"),
      });
    await page.exposeFunction("local", processLocal);
    out({ op: "ready", version: browser.version() });
    const lines = createInterface({ input: process.stdin });
    let task = Promise.resolve();
    for await (const line of lines) {
      const x = JSON.parse(line);
      if (x.op === "stop") break;
      if (x.op === "run") {
        active = { ...x, log: [] };
        const first = JSON.parse(x.docs[1]);
        active.narrow =
          "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n" +
          ["Lab", "OA", "04524", ...first[1].slice(2)].join(",") +
          "\n";
        task = page
          .evaluate(experiment, {
            approval: x.approval,
            withdraw: x.withdraw,
            order: x.order,
            late: x.mode.startsWith("late"),
          })
          .then((result) => {
            if (err) throw Error("Context");
            clearInterval(active.timer);
            active.stream.end();
            active.stream = null;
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
