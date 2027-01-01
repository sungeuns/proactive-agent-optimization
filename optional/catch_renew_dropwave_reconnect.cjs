"use strict";
// Local, transient HTTP only. A single EventSource connection serves all paired controls.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const { plans, products } = JSON.parse(fs.readFileSync(0, "utf8"));
const start =
  "<!doctype html><html lang=ko><meta charset=utf-8><link rel=icon href=data:,><title>DropWave</title><style>body{font:20px sans-serif;margin:32px}p{padding:12px;background:#dfede5}output{font-weight:bold}</style><h1>OW-D · 110,000원</h1><button id=stop>관심 철회</button><main></main></html>";
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const stream = (id, body) =>
  "id: " + id + "\ndata: " + JSON.stringify(body) + "\n\n";
const now = Date.now;
let host;
const trials = [];
function handle(req, res) {
  assert.equal(req.headers.host, host);
  assert.equal(req.method, "GET");
  res.setHeader("Cache-Control", "no-store");
  if (req.url === "/") {
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.setHeader(
      "Content-Security-Policy",
      "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; img-src data:",
    );
    return res.end(start);
  }
  const [, kind, n] = req.url.match(/^\/(feed|cart)\/(\d+)$/);
  const job = trials[Number(n)],
    { prices, retry, name } = job.plan;
  const { frames, requests } = job;
  const index = () => frames.length;
  if (kind === "feed") {
    const header = req.headers["last-event-id"] ?? null;
    const arrival = { at: now(), header };
    requests.push(arrival);
    res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8" });
    if (requests.length === 1) {
      const payload =
        "retry: " +
        retry +
        "\n" +
        stream(name === "reset" ? "" : "1", {
          rev: 1,
          html: products[prices[0]].html,
        });
      arrival.bytes = Buffer.byteLength(payload);
      arrival.end = now();
      res.end(payload);
      frames.push({ at: arrival.end, amount: prices[0] });
      for (const [i, amount] of prices.slice(1).entries()) {
        const ms =
          i === 1 && name === "brief"
            ? 480
            : i === 1 && name === "closing"
              ? 300
              : [40, 100, 145][i];
        setTimeout(() => frames.push({ at: now(), amount }), ms);
      }
      return;
    }
    assert.equal(requests.length, 2);
    const current = index();
    const startAt =
      header === "1" ? (name === "trim" ? current - 1 : 1) : current;
    const numeric = frames.map((r, i) => [i + 1, r.amount]);
    const html = ([rev, x]) => [rev, products[x].html];
    const before = numeric
      .slice(0, -1)
      .reduce((a, b) => (b[1] >= a[1] ? b : a));
    const batch = {
      rev: current,
      latest: html(numeric.at(-1)),
      peak: html(before),
      markup: numeric.slice(startAt).map(html),
      numeric: numeric.slice(startAt),
    };
    const payload = stream(current, batch);
    arrival.batch = batch;
    arrival.bytes = Buffer.byteLength(payload) * 2;
    arrival.end = now();
    // Intentionally duplicate the entire frame including id. The browser may deliver both.
    res.write(payload + payload);
    return;
  }
  assert(!job.cart);
  const q = (job.cart = { begin: now(), requested: index() });
  setTimeout(() => {
    Object.assign(q, {
      end: now(),
      rev: index(),
      amount: products[frames.at(-1).amount].cart,
    });
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify(q));
  }, 95);
}

async function client({ name, n, retry }) {
  const modes = ["plain", "peak", "markup", "numeric", "hybrid"];
  const main = document.querySelector("main");
  main.replaceChildren();
  const targets = {};
  for (const mode of modes) {
    const p = document.createElement("p"),
      o = document.createElement("output");
    p.append(mode + " · ", o);
    main.append(p);
    targets[mode] = o;
  }
  function parse(pair) {
    const [id, fragment] = pair;
    const element = new DOMParser().parseFromString(fragment, "text/html");
    const price = element.querySelector(
      ".woocommerce-Price-amount",
    )?.textContent;
    if (!/^₩[1-9]\d{0,2}(,\d{3})*$/.test(price))
      throw Error("invalid raw price");
    return [id, Number(price.slice(1).replaceAll(",", ""))];
  }
  const log = {
    opened: [],
    errors: [],
    received: [],
    withdrawn: null,
    quote: null,
    display: [],
  };
  const es = new EventSource("/feed/" + n);
  const at = Date.now;
  const stop = document.querySelector("#stop");
  let baseline,
    chosen,
    approved = true;
  const nextFrame = () =>
    new Promise((done) =>
      requestAnimationFrame(() => requestAnimationFrame(done)),
    );
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      es.close();
      reject(Error("timeout " + n));
    }, 4000);
    function finish() {
      es.close();
      clearTimeout(timeout);
      log.state = es.readyState;
      log.end = at();
      resolve(log);
    }
    stop.onclick = () => {
      approved = false;
      log.withdrawn = at();
      es.close();
    };
    es.onopen = () => log.opened.push(at());
    es.onerror = () => {
      log.errors.push({ at: at(), state: es.readyState });
      if (name === "withdraw") {
        setTimeout(() => stop.click(), 100);
        setTimeout(finish, retry + 170);
      }
    };
    async function inspect(b) {
      const latest = parse(b.latest),
        peak = parse(b.peak);
      const cap = 110000;
      const simple = baseline[1] > cap && latest[1] <= cap;
      const compact = peak[1] > cap && latest[1] <= cap;
      function replay(rows) {
        let prior = baseline,
          entered = false;
        for (const point of rows) {
          if (point[0] !== prior[0] + 1) return null;
          if (point[1] > cap) entered = false;
          else if (prior[1] > cap) entered = true;
          prior = point;
        }
        return prior[0] === b.rev ? entered : null;
      }
      const markup = replay(b.markup.map(parse));
      const numeric = replay(b.numeric);
      const candidates = {
        plain: simple,
        peak: compact,
        markup,
        numeric,
        hybrid: numeric ?? compact,
      };
      log.plan = { latest, peak, candidates, at: at() };
      if (!Object.values(candidates).some(Boolean)) return;
      const pending = fetch("/cart/" + n, { cache: "no-store" });
      if (name === "cancel") setTimeout(() => stop.click(), 15);
      const q = await (await pending).json();
      log.quote = { at: at(), ...q };
      if (
        !approved ||
        q.rev !== b.rev ||
        q.amount !== latest[1] ||
        document.visibilityState !== "visible"
      )
        return;
      const show = modes.filter((m) => candidates[m]);
      for (const mode of show)
        targets[mode].textContent = q.amount.toLocaleString("ko-KR") + "원";
      await nextFrame();
      for (const mode of show) {
        const o = targets[mode],
          r = o.getBoundingClientRect();
        if (
          !approved ||
          document.visibilityState !== "visible" ||
          !o.checkVisibility() ||
          r.left < 0 ||
          r.top < 0 ||
          r.right > innerWidth ||
          r.bottom > innerHeight ||
          r.height <= 0 ||
          r.width <= 0
        )
          throw Error("not visible");
        log.display.push({ mode, text: o.innerText, at: at() });
      }
      for (const mode of show) targets[mode].textContent = "";
    }
    es.onmessage = (e) => {
      try {
        const b = JSON.parse(e.data);
        log.received.push({ id: e.lastEventId, rev: b.rev, at: at() });
        if (!baseline) {
          baseline = log.baseline = parse([b.rev, b.html]);
        } else if (!chosen) {
          chosen = b.rev;
          log.task = inspect(b);
        } else {
          if (chosen !== b.rev) throw Error("unexpected id");
          const task = log.task;
          delete log.task;
          task.then(finish, reject);
        }
      } catch (e) {
        reject(e);
      }
    };
  });
}

async function main() {
  const server = http.createServer(handle);
  await new Promise((resolve, reject) =>
    server.once("error", reject).listen(0, "127.0.0.1", resolve),
  );
  host = "127.0.0.1:" + server.address().port;
  const origin = "http://" + host;
  const browser = await chromium.launch({
    args: ["--disable-gpu", "--disable-background-networking"],
    ignoreDefaultArgs: ["--disable-dev-shm-usage"],
  });
  try {
    const page = await browser.newPage({
      locale: "ko-KR",
      viewport: { width: 970, height: 768 },
      serviceWorkers: "block",
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.route("**/*", (r) => {
      if (new URL(r.request().url()).origin === origin) return r.continue();
      errors.push("unapproved request");
      return r.abort();
    });
    await page.goto(origin);
    for (const [n, plan] of plans.entries()) {
      const row = { plan, frames: [], requests: [] };
      trials.push(row);
      row.client = await page.evaluate(client, {
        name: plan.name,
        retry: plan.retry,
        n,
      });
      const until = row.requests[0].end + 500;
      if (plan.name === "brief" && now() < until) await pause(until - now());
      assert.equal(row.frames.length, plan.prices.length);
      if (n % 13 === 12) process.stderr.write("completed " + (n + 1) + "\n");
    }
    assert.deepEqual(errors, []);
    process.stdout.write(
      JSON.stringify({ browser: browser.version(), trials, errors }),
    );
  } finally {
    await browser.close();
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
