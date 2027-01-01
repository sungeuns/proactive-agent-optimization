"use strict";
const { chromium } = require("playwright");
const path = require("node:path");
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
async function setup({ info, amount, reload }) {
  const [ticket, start, end] = info;
  const frames = {},
    count = {},
    errors = [],
    texts = {},
    nodes = {},
    unsub = [];
  const price = "지원 " + amount.toLocaleString("ko-KR") + "원";
  const root = document.querySelector("main"),
    api = window.OfferWatchRecall;
  let active = true,
    first = null,
    last = 0,
    largest = 0,
    nFrames = 0;
  const names = reload
    ? ["html", "json"]
    : ["static", "slow", "fast", "signal", "html", "json"];
  for (const name of names) {
    const box = document.createElement("p");
    root.appendChild(box);
    nodes[name] = box;
    count[name] = [0, 0];
    frames[name] = [];
    const show = (s) => {
      box.dataset.status = s;
      box.textContent = name + " · " + (s === "taken" ? price : api.labels[s]);
    };
    const record = (raw) => {
      count[name][0]++;
      count[name][1] += new TextEncoder().encode(raw).length;
    };
    const options = {
      ticket,
      start,
      end,
      fresh: ["html", "json"].includes(name) ? 500 : 60000,
    };
    if (["html", "json", "signal"].includes(name)) {
      const control = api.listen(
        options,
        () => {
          const s = new EventSource(name);
          s.addEventListener("message", (e) => record(e.data));
          return s;
        },
        show,
      );
      unsub.push(() => control.cancel());
    } else {
      const card = api.create(options);
      const raw = JSON.stringify(info);
      record(raw);
      show(card.receive(raw).state);
      if (name !== "static") {
        const id = setInterval(
          async () => {
            try {
              const reply = await fetch("status", { cache: "no-store" });
              const raw = await reply.text();
              if (!active) return;
              record(raw);
              const s = card.receive(raw).state;
              show(s);
              if (s === "revoked") clearInterval(id);
            } catch {
              if (active) errors.push("poll");
            }
          },
          name === "fast" ? 50 : 500,
        );
        unsub.push(() => clearInterval(id));
      }
    }
  }
  function draw() {
    if (!active) return;
    const now = Date.now();
    nFrames++;
    if (last) largest = Math.max(largest, now - last);
    last = now;
    for (const [id, box] of Object.entries(nodes)) {
      const s = box.dataset.status,
        rect = box.getBoundingClientRect();
      const text = box.textContent;
      if (
        document.visibilityState !== "visible" ||
        !box.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) ||
        document.elementFromPoint(rect.x + 5, rect.y + 5) !== box ||
        rect.bottom > innerHeight ||
        box.scrollWidth > box.clientWidth ||
        text !== id + " · " + (s === "taken" ? price : api.labels[s])
      )
        errors.push(id);
      if (frames[id].at(-1)?.[1] !== s) {
        frames[id].push([now, s, text]);
        texts[id] = text;
      }
    }
    if (
      !first &&
      names.every((k) => ["taken", "revoked"].includes(frames[k].at(-1)[1]))
    )
      first = now;
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
  window.stopReading = () => {
    active = false;
    for (const f of unsub) f();
    return { frames, count, errors, texts, first, last, nFrames, largest };
  };
  return await new Promise((ok, fail) => {
    const t = setTimeout(() => fail(Error("Missing first state")), 4000);
    function ready() {
      if (first) {
        clearTimeout(t);
        ok(first);
      } else requestAnimationFrame(ready);
    }
    ready();
  });
}
async function main() {
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  let pages = [],
    sessions = [];
  emit(browser.version());
  const install = async (reload) =>
    Promise.all(
      pages.map(async (p, i) => {
        if (reload) await p.reload();
        else await p.goto(sessions[i].url);
        await p.addScriptTag({
          path: path.resolve(
            __dirname,
            "../tools/offerwatch_renew_firstrecall.js",
          ),
        });
        const { info, amount } = sessions[i];
        return p.evaluate(setup, { info, amount, reload });
      }),
    );
  const stop = () =>
    Promise.all(pages.map((p) => p.evaluate(() => window.stopReading())));
  try {
    for await (const line of input) {
      const cmd = JSON.parse(line);
      if (cmd.start) {
        sessions = cmd.start;
        pages = await Promise.all(
          sessions.map(() =>
            browser.newPage({
              locale: "ko-KR",
              viewport: { width: 390, height: 660 },
              serviceWorkers: "block",
            }),
          ),
        );
        const seen = await install(false);
        emit({ seen, start: Math.max(...seen) });
      } else if (cmd.stop) emit(await stop());
      else if (cmd.reload) {
        await install(true);
        await new Promise((r) => setTimeout(r, 230));
        emit(await stop());
      } else if (cmd.close) {
        await Promise.all(pages.map((p) => p.close()));
        emit(true);
      }
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
