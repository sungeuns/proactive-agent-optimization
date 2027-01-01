"use strict";
const assert = require("node:assert/strict");
const http = require("node:http"),
  fs = require("node:fs"),
  path = require("node:path");
async function main() {
  const tasks = JSON.parse(fs.readFileSync(0, "utf8")),
    { chromium } = require("playwright");
  const server = http.createServer((req, res) => {
    if (req.url !== "/" || req.method !== "GET") {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    });
    res.end(
      '<!doctype html><html lang="ko"><meta charset="utf-8"><link rel="icon" href="data:,"><style>body{font:24px sans-serif;padding:10px}div{height:70px}output{background:#e0fad2;padding:4px}</style><h1>할인 알림</h1></html>',
    );
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const url = "http://127.0.0.1:" + server.address().port + "/";
  const data = [];
  try {
    for (const [index, task] of tasks.entries()) {
      const home = path.join(process.cwd(), String(index));
      const samples = [];
      for (const [phase, card] of [
        [task.stop, task.initial],
        ["finish", task.recovery],
      ]) {
        const start = Date.now();
        const ctx = await chromium.launchPersistentContext(home, {
          serviceWorkers: "block",
          viewport: { width: 780, height: 500 },
        });
        const errors = [];
        let trial;
        try {
          await ctx.route("**/*", (r) =>
            r.request().url() === url ? r.continue() : r.abort(),
          );
          const page = ctx.pages()[0];
          page.on("pageerror", (err) => errors.push(err.message));
          await page.goto(url);
          const state = await page.evaluate(
            async ({ phase, card, until }) => {
              const order = ["memory", "before", "after"];
              const saved = () =>
                Object.fromEntries(
                  order.map((k) => [k, Number(localStorage.getItem(k))]),
                );
              const was = saved();
              const visible = {};
              const ready = Date.now();
              if (card && phase !== "none") {
                if (was.before !== card.entry)
                  localStorage.setItem("before", String(card.entry));
                if (phase !== "write") {
                  for (const name of order) {
                    if (was[name] === card.entry || Date.now() >= until)
                      continue;
                    const box = document.createElement("div"),
                      o = document.createElement("output");
                    o.textContent = card.amount + "원";
                    o.dataset.kind = name;
                    box.append(name + " #" + card.entry + " ", o);
                    document.body.append(box);
                    setTimeout(
                      () => box.remove(),
                      Math.max(0, until - Date.now()),
                    );
                  }
                }
              }
              for (let i = 0; i < 2; i++)
                await new Promise(requestAnimationFrame);
              for (const el of document.querySelectorAll("output")) {
                const r = el.getBoundingClientRect();
                if (
                  document.visibilityState === "visible" &&
                  r.width > 0 &&
                  r.height > 0 &&
                  r.left >= 0 &&
                  r.top >= 0 &&
                  r.right <= innerWidth &&
                  r.bottom <= innerHeight &&
                  el.checkVisibility({
                    opacityProperty: true,
                    visibilityProperty: true,
                  }) &&
                  document.elementFromPoint(
                    r.x + r.width / 2,
                    r.y + r.height / 2,
                  ) === el
                )
                  visible[el.dataset.kind] = Number(
                    el.textContent.slice(0, -1),
                  );
              }
              const ack = Date.now();
              if (visible.after && phase === "finish")
                localStorage.setItem("after", String(card.entry));
              return {
                ready,
                was,
                visible,
                ack,
                kept: saved(),
                foreground: document.visibilityState,
              };
            },
            { phase, card, until: start + 2000 },
          );
          assert.deepEqual(errors, []);
          trial = {
            phase,
            card,
            start,
            state,
            browser: ctx.browser().version(),
          };
        } finally {
          await ctx.close();
        }
        samples.push({ ...trial, end: Date.now() });
      }
      data.push(samples);
      if (index % 6 === 5) console.error("pairs", index + 1);
    }
    console.log(JSON.stringify(data));
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
