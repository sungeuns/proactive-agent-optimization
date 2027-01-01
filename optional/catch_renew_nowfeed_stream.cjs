"use strict";
const assert = require("node:assert/strict"),
  http = require("node:http"),
  fs = require("node:fs"),
  { setTimeout: sleep } = require("node:timers/promises");
const choices = { clean: 100, live: 100, fast: 100, slow: 600 };
async function main() {
  const rows = JSON.parse(fs.readFileSync(0, "utf8"));
  assert.equal(rows.length, 131);
  const clients = new Map(),
    record = [],
    notes = [],
    requests = [],
    slots = [],
    errors = [];
  let now = -1,
    base = "";
  const server = http.createServer((req, res) => {
    if (req.method !== "GET" || req.headers.host !== new URL(base).host) {
      res.writeHead(400).end();
      return;
    }
    const name = req.url.slice(1);
    if (Object.hasOwn(choices, name)) {
      const last = req.headers["last-event-id"] || "";
      const pending =
        (name === "fast" || name === "slow") && last
          ? notes.filter((n) => n.rev > Number(last))
          : [];
      record.push({
        name,
        at: Date.now(),
        last,
        t: now,
        pending: pending.map((n) => n.rev),
      });
      clients.set(name, res);
      res.on("close", () => {
        if (clients.get(name) === res) clients.delete(name);
      });
      res.writeHead(200, {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-store",
      });
      res.write("retry: " + choices[name] + "\n\n");
      for (const note of pending) write(res, note);
    } else if (name === "") {
      res.writeHead(200, {
        "Content-Type": "text/html; charset=utf-8",
        "Cache-Control": "no-store",
      });
      res.end(
        '<!doctype html><html lang="ko"><meta charset="utf-8"><link rel="icon" href="data:,"><style>body{font:24px sans-serif}div{padding:16px}output{margin:18px;background:#cff}</style><h1>기기에서 재확인한 합계</h1><main></main></html>',
      );
    } else if ((name === "quote" || name === "head") && now >= 0) {
      const r = rows[now];
      const payload =
        name === "quote"
          ? { amount: r.amount }
          : { rev: r.rev, until: slots[now] + 400 };
      requests.push({ name, t: now, at: Date.now() });
      res.writeHead(200, {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
      });
      res.end(JSON.stringify(payload));
    } else res.writeHead(404).end();
  });
  function write(client, note) {
    client.write(
      "id: " + note.rev + "\ndata: " + JSON.stringify(note) + "\n\n",
    );
  }
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  base = "http://127.0.0.1:" + server.address().port + "/";
  let browser;
  try {
    browser = await require("playwright").chromium.launch();
    const page = await browser.newPage({
      viewport: { width: 860, height: 630 },
      serviceWorkers: "block",
    });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.route("**/*", (route) =>
      route.request().url().startsWith(base) ? route.continue() : route.abort(),
    );
    await page.goto(base);
    await page.evaluate((names) => {
      const next = () =>
        new Promise((resolve) => requestAnimationFrame(resolve));
      window.trial = { events: [], disconnect: [] };
      window.sources = [];
      for (const name of names) {
        const row = document.createElement("div");
        document.querySelector("main").append(row);
        const src = new EventSource("/" + name);
        window.sources.push(src);
        src.onerror = () => trial.disconnect.push({ name, at: Date.now() });
        let previous = 0;
        src.onmessage = async (e) => {
          const n = JSON.parse(e.data),
            tick = { name, at: Date.now(), id: e.lastEventId, why: "skip" };
          trial.events.push(tick);
          if (
            n.channel !== "Demo" ||
            n.rev <= previous ||
            String(n.rev) !== e.lastEventId
          )
            return;
          previous = n.rev;
          if (!(n.previous > 280000 && n.amount <= 280000)) return;
          const [head, quote] = await Promise.all(
            ["head", "quote"].map(async (path) =>
              (await fetch("/" + path, { cache: "no-store" })).json(),
            ),
          );
          tick.head = head;
          tick.total = quote.amount;
          tick.checked = Date.now();
          if (head.rev !== n.rev || quote.amount !== n.amount) {
            tick.why = "old";
            return;
          }
          if (Date.now() >= head.until) {
            tick.why = "expired";
            return;
          }
          const out = document.createElement("output");
          out.textContent = quote.amount + "원";
          row.replaceChildren(name, out);
          setTimeout(() => out.remove(), Math.max(0, head.until - Date.now()));
          await next();
          await next();
          const rect = out.getBoundingClientRect();
          const visible =
            document.visibilityState === "visible" &&
            rect.width > 0 &&
            rect.height > 0 &&
            rect.x >= 0 &&
            rect.right <= innerWidth &&
            rect.y >= 0 &&
            rect.bottom <= innerHeight &&
            out.checkVisibility({
              opacityProperty: true,
              visibilityProperty: true,
            }) &&
            document.elementFromPoint(
              rect.x + rect.width / 2,
              rect.y + rect.height / 2,
            ) === out;
          tick.why = visible ? "visible" : "missing";
          tick.ack = Date.now();
          if (visible) tick.value = Number(out.textContent.slice(0, -1));
        };
      }
    }, Object.keys(choices));
    await page.waitForFunction(
      () => window.sources.every((s) => s.readyState === 1),
      null,
      { timeout: 4000 },
    );
    const origin = Date.now() + 100;
    for (let i = 0; i < rows.length; i++) {
      const due = origin + i * 480;
      while (Date.now() < due) await sleep(due - Date.now());
      now = i;
      slots.push(Date.now());
      const n = rows[i].note;
      if (!n) continue;
      notes.push(n);
      for (const [name, client] of clients) {
        if (name !== "clean" && notes.length % 5 === 0) {
          clients.delete(name);
          client.end();
        } else write(client, n);
      }
    }
    await sleep(1100);
    const result = await page.evaluate(() => {
      window.sources.forEach((s) => s.close());
      return trial;
    });
    assert.deepEqual(errors, []);
    console.log(
      JSON.stringify({
        ...result,
        browser: browser.version(),
        record,
        slots,
        origin,
        requests,
      }),
    );
  } finally {
    if (browser) await browser.close();
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
