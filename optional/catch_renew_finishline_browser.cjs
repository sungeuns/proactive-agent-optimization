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
async function experiment({ doc, method, zone }) {
  const start = Date.now(),
    origin = performance.now(),
    until = start + 2000;
  const now = () =>
    Math.max(Date.now(), Math.floor(start + performance.now() - origin));
  const table = method.endsWith("html")
    ? [
        ...new DOMParser()
          .parseFromString(doc, "text/html")
          .querySelectorAll("tr"),
      ].map((r) => [...r.cells].map((c) => c.textContent))
    : JSON.parse(doc);
  const raw = table.map((r) => r.join(",") + "\n").join("");
  const parsed = now();
  const checks = await window.readLocal(raw, until);
  const ready = now();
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
        const answer = await window.cartLocal(request);
        calls.push([
          request.sku,
          begin,
          now(),
          answer.status,
          answer.total ?? null,
        ]);
        return {
          ...request,
          status: answer.status,
          currency: "KRW",
          total: answer.total,
        };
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
  const browser = await chromium.launch({
    executablePath: "/chrome/chrome-headless-shell",
    args: ["--disable-gpu"],
  });
  try {
    const page = await browser.newPage({
      offline: true,
      viewport: { width: 390, height: 844 },
    });
    let err = false;
    page.on("pageerror", (e) => {
      console.error(e);
      err = true;
    });
    page.on("request", () => {
      err = true;
    });
    await page.setContent(
      '<!doctype html><meta charset="utf-8"><style>p{font:20px sans-serif;padding:10px;color:#133c34}</style><main></main>',
    );
    await page.addScriptTag({
      path: path.resolve("tools/offerwatch_renew_finishline.js"),
    });
    await page.exposeFunction("readLocal", (raw, until) =>
      ask("inspect", { raw, until }),
    );
    await page.exposeFunction("cartLocal", (x) => ask("cart", x));
    out({ op: "ready", version: browser.version() });
    const lines = createInterface({ input: process.stdin });
    let task = Promise.resolve();
    for await (const line of lines) {
      const x = JSON.parse(line);
      if (x.op === "stop") break;
      if (x.op === "run") {
        task = page
          .evaluate(experiment, x)
          .then((result) => {
            if (err) throw Error("Unexpected browser state");
            out({ op: "done", result });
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
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
