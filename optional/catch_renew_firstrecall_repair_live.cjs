"use strict";
const { chromium } = require("playwright");
const path = require("node:path");
const emit = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const input = require("node:readline").createInterface({
  input: process.stdin,
});
async function setup({ info, amount }) {
  const [ticket, start, end] = info,
    options = { ticket, start, end, fresh: 500 },
    api = window.OfferWatchRecall;
  const frames = {},
    nodes = {},
    calls = {},
    errors = [],
    handles = [];
  let active = true,
    nFrames = 0,
    last = 0,
    largest = 0,
    first = null;
  const names = ["fast", "json", "repair"];
  const text = (id, s) =>
    id +
    " · " +
    (s === "taken"
      ? "지원 " + amount.toLocaleString("ko-KR") + "원"
      : api.labels[s]);
  for (const id of names) {
    const box = document.createElement("p");
    document.querySelector("main").appendChild(box);
    nodes[id] = box;
    frames[id] = [];
    calls[id] = [];
    const show = (s) => {
      box.dataset.status = s;
      box.textContent = text(id, s);
    };
    async function check(signal) {
      const row = [Date.now(), 0];
      calls[id].push(row);
      const res = await fetch("status", { cache: "no-store", signal });
      row[1] = res.status;
      if (!res.ok) throw Error("unavailable");
      return res.text();
    }
    if (id === "fast") {
      const card = api.create(options);
      card.receive(JSON.stringify(info));
      let finished = false;
      const timer = setInterval(async () => {
        if (finished) return;
        let value;
        try {
          value = await check();
        } catch {
          return;
        }
        if (!finished && card.receive(value).state === "revoked")
          finished = true;
      }, 50);
      box.update = () => show(card.poll().state);
      handles.push(() => {
        finished = true;
        clearInterval(timer);
      });
    } else {
      const connect = () => new EventSource("json");
      const h = api.listen(
        options,
        id === "json"
          ? connect
          : () => window.withOfferWatchRecheck(connect, check, 260),
        show,
      );
      handles.push(() => h.cancel());
    }
  }
  function draw() {
    if (!active) return;
    const now = Date.now();
    nFrames++;
    if (last) largest = Math.max(largest, now - last);
    last = now;
    for (const [id, box] of Object.entries(nodes)) {
      box.update?.();
      const s = box.dataset.status,
        rect = box.getBoundingClientRect();
      if (
        document.visibilityState !== "visible" ||
        !box.checkVisibility({
          opacityProperty: true,
          visibilityProperty: true,
        }) ||
        document.elementFromPoint(rect.x + 5, rect.y + 5) !== box ||
        rect.bottom > innerHeight ||
        box.scrollWidth > box.clientWidth ||
        box.textContent !== text(id, s)
      )
        errors.push(id);
      if (frames[id].at(-1)?.[1] !== s)
        frames[id].push([now, s, box.textContent]);
    }
    if (!first && names.every((k) => frames[k].at(-1)[1] === "taken"))
      first = now;
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
  window.stopReading = () => {
    active = false;
    for (const close of handles) close();
    return { frames, calls, errors, first, last, nFrames, largest };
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
  emit(browser.version());
  let pages = [];
  try {
    for await (const line of input) {
      const sessions = JSON.parse(line);
      if (sessions) {
        pages = await Promise.all(
          sessions.map(() =>
            browser.newPage({
              locale: "ko-KR",
              viewport: { width: 390, height: 660 },
              serviceWorkers: "block",
            }),
          ),
        );
        const seen = await Promise.all(
          pages.map(async (p, i) => {
            const { url, amount, info } = sessions[i];
            await p.goto(url);
            for (const extra of ["", "_repair"])
              await p.addScriptTag({
                path: path.resolve(
                  __dirname,
                  "../tools/offerwatch_renew_firstrecall" + extra + ".js",
                ),
              });
            return p.evaluate(setup, { amount, info });
          }),
        );
        emit({ seen, start: Math.max(...seen) });
      } else {
        const cards = await Promise.all(
          pages.map((p) => p.evaluate(() => window.stopReading())),
        );
        await Promise.all(pages.map((p) => p.close()));
        emit(cards);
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
