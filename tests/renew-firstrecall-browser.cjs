"use strict";
const fs = require("node:fs"),
  assert = require("node:assert/strict"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url");
const api = require("../tools/offerwatch_renew_firstrecall.js");
const repair = require("../tools/offerwatch_renew_firstrecall_repair.js");
const html = path.resolve(__dirname, "../docs/renew-firstrecall.ko.html");
const page = fs.readFileSync(html, "utf-8");
const extract = (k) =>
  page
    .split('id="' + k + '">')[1]
    .split("</script>")[0]
    .trim();
const data = JSON.parse(extract("traces"));
const client = extract("client");
const file = (k) =>
  fs
    .readFileSync(
      path.resolve(
        __dirname,
        "../tools/offerwatch_renew_firstrecall" + k + ".js",
      ),
      "utf-8",
    )
    .trim();
assert.equal(client, file("") + "\n" + file("_watch"));
const options = { ticket: "q", start: 100, end: 2000, fresh: 500 };
function wire(at, state = "taken") {
  return JSON.stringify(["q", 100, 2000, at, state]);
}
function test() {
  let now = 120,
    clock = () => now;
  const make = () => api.create({ ...options, clock });
  const html =
    '<output data-ticket="q" data-start="100" data-end="2000" data-at="115" data-state="taken">지원 확인</output>';
  const c = make();
  assert.equal(c.poll().state, "unknown");
  assert.equal(c.receive(html).state, "taken");
  now = 614;
  assert.equal(c.poll().state, "taken");
  now = 615;
  assert.equal(c.poll().state, "unknown");
  assert.equal(c.receive(wire(614)).state, "taken");
  assert.equal(c.receive(wire(400, "revoked")).state, "revoked");
  assert.equal(c.receive(wire(615)).state, "revoked");
  now = 180;
  for (const invalid of [
    "",
    null,
    html + " ",
    html.replace("지원 확인", "지원"),
    html.replace("100", "0100"),
    wire(119).replace("q", "a"),
    wire(119).replace("2000", "1900"),
    wire(181),
    wire(99),
    wire(117, "ok"),
    "[]",
    "{}",
    "x".repeat(513),
  ]) {
    const x = make();
    x.receive(html);
    assert.equal(x.receive(invalid).state, "unknown");
    assert.equal(x.receive(html).state, "unknown");
  }
  const d = make();
  d.receive(html);
  now = 175;
  assert.equal(d.poll().state, "unknown");
  now = 185;
  assert.equal(d.receive(wire(185)).state, "taken");
  d.cancel();
  assert.equal(d.receive(wire(185)).state, "withdrawn");
  let checked = 0;
  function permutations(seq, left) {
    if (left.length) {
      for (let i = 0; i < left.length; i++)
        permutations(
          [...seq, left[i]],
          left.filter((_, j) => j !== i),
        );
      return;
    }
    const a = make();
    let revoked = false;
    for (const item of seq) {
      revoked ||= item.includes("revoked");
      const v = a.receive(item).state;
      if (revoked) assert.equal(v, "revoked");
    }
    checked++;
  }
  permutations(
    [],
    [
      wire(110),
      wire(121),
      wire(125),
      wire(125, "revoked"),
      wire(125),
      wire(126),
    ],
  );
  const expired = make();
  expired.receive(wire(185));
  now = 2000;
  assert.equal(expired.poll().state, "expired");
  return checked;
}
async function adapter() {
  let tick = 0;
  const timers = new Map(),
    orig = global.setTimeout,
    clear = global.clearTimeout;
  global.setTimeout = (f) => {
    timers.set(++tick, f);
    return tick;
  };
  global.clearTimeout = (id) => timers.delete(id);
  try {
    const log = [],
      requests = [];
    let n = 0;
    const raw = { close: () => n++ };
    const port = repair(
      () => raw,
      (signal) => new Promise((resolve) => requests.push({ resolve, signal })),
    );
    port.onmessage = (e) => log.push(e.data);
    function fire() {
      assert.equal(timers.size, 1);
      const [id, f] = [...timers][0];
      timers.delete(id);
      f();
    }
    fire();
    raw.onmessage({ data: "current" });
    assert(requests[0].signal.aborted);
    requests[0].resolve("stale");
    await Promise.resolve();
    fire();
    requests[1].resolve("fresh");
    await Promise.resolve();
    fire();
    fire();
    assert(requests[2].signal.aborted);
    port.close();
    assert(requests[3].signal.aborted);
    raw.onmessage({ data: "too late" });
    assert.deepEqual(log, ["current", "fresh"]);
    assert.equal(timers.size, 0);
    assert.equal(n, 1);
  } finally {
    global.setTimeout = orig;
    global.clearTimeout = clear;
  }
}
async function stalled() {
  const recheck = require("../tools/offerwatch_renew_firstrecall_watch.js");
  const scope = { module: { exports: {} } };
  require("node:vm").runInNewContext(client, scope);
  assert.equal(typeof scope.module.exports.recheckOfferWatch, "function");
  const orig = global.setTimeout,
    clear = global.clearTimeout;
  let now = 130,
    id = 0,
    closed = false;
  const pending = new Map(),
    messages = [],
    reads = [];
  global.setTimeout = (fn, delay) => {
    pending.set(++id, { fn, due: now + delay });
    return id;
  };
  global.clearTimeout = (n) => pending.delete(n);
  function step(t) {
    now = t;
    for (const [k, v] of [...pending])
      if (v.due <= now) {
        pending.delete(k);
        v.fn();
      }
  }
  try {
    const channel = {
      close() {
        closed = true;
      },
    };
    const port = recheck(
      { ...options, clock: () => now },
      () => channel,
      (s) => new Promise((resolve) => reads.push({ resolve, s })),
      110,
      600,
    );
    port.onmessage = (e) => messages.push(e.data);
    channel.onmessage({ data: wire(130) });
    for (let t = 140; t < 251; t += 10) {
      step(t);
      channel.onmessage({ data: wire(130) });
      channel.onmessage({ data: wire(128) });
      channel.onmessage({ data: "?" });
    }
    assert.equal(reads.length, 1);
    step(385);
    assert(!reads[0].s.aborted);
    reads[0].resolve(wire(372));
    await Promise.resolve();
    assert.deepEqual(messages, [wire(130), wire(372)]);
    step(395);
    assert.equal(reads.length, 2);
    step(995);
    assert(reads[1].s.aborted);
    reads[1].resolve(wire(900));
    await Promise.resolve();
    step(1105);
    assert.equal(reads.length, 3);
    channel.onmessage({ data: wire(1100, "revoked") });
    assert(reads[2].s.aborted);
    reads[2].resolve(wire(1103));
    await Promise.resolve();
    port.close();
    port.close();
    assert.equal(messages.at(-1), wire(1100, "revoked"));
    assert(closed);
    assert.equal(pending.size, 0);
  } finally {
    global.setTimeout = orig;
    global.clearTimeout = clear;
  }
}
async function main() {
  const permutations = test();
  await adapter();
  await stalled();
  const trials = Object.values(data).flat();
  assert.equal(trials.length, 32);
  console.log("FirstRecall", {
    permutations,
    trials: trials.length,
    cards: trials.length * 4,
  });
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const p = await browser.newPage({
      locale: "ko-KR",
      serviceWorkers: "block",
    });
    const errors = [],
      links = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (!r.url().startsWith("file:")) links.push(r.url());
    });
    await p.goto(pathToFileURL(html).href);
    const checks = await p.evaluate((all) => {
      const by = (id) => document.getElementById(id);
      function set(id, value) {
        const elem = by(id);
        elem.value = String(value);
        elem.dispatchEvent(new Event("change"));
      }
      let steps = 0;
      for (const [name, rounds] of Object.entries(all)) {
        set("scenario", name);
        rounds.forEach(({ cards }, i) => {
          set("trial", i);
          cards.forEach(({ times, ended }, j) => {
            set("cart", j);
            const sample = new Set([-100, -1, 0, 300, 999, 1000]);
            Object.values(times)
              .flat()
              .forEach(([t]) => {
                if (t > -100 && t <= 1000) {
                  sample.add(t);
                  sample.add(t - 1);
                }
              });
            for (const t of sample) {
              by("scrub").value = String(t);
              by("scrub").dispatchEvent(new Event("input"));
              const tags = [...document.querySelectorAll(".tag")];
              if (tags.length !== Object.keys(times).length)
                throw Error("missing option");
              Object.values(times).forEach((values, k) => {
                const expected = values.filter(([at]) => at <= t).at(-1)[1];
                const actual = tags[k].dataset.state;
                if (
                  actual !==
                  (expected === "taken" && ended && t >= 0 ? "wrong" : expected)
                )
                  throw Error("trace");
                steps++;
              });
            }
          });
        });
      }
      return steps;
    }, data);
    await p.reload();
    for (const width of [
      320, 360, 390, 412, 560, 760, 768, 860, 1024, 1280, 1440,
    ]) {
      await p.setViewportSize({ width, height: 900 });
      for (const scenario of Object.keys(data)) {
        await p.selectOption("#scenario", scenario);
        if (
          process.env.OW_PREVIEW &&
          [390, 1280].includes(width) &&
          scenario === "silent"
        )
          await p.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "firstrecall-" + width + ".png",
            ),
            fullPage: true,
          });
        const layout = await p.evaluate(() => [
          document.documentElement.scrollWidth,
          innerWidth,
          [...document.querySelectorAll("button,.row,.tag,.mode,.board,.head")]
            .filter((b) => b.scrollWidth > b.clientWidth + 1)
            .map((b) => b.className),
        ]);
        assert.deepEqual(layout, [width, width, []]);
      }
    }
    await p.selectOption("#scenario", "silent");
    await p.selectOption("#cart", "2");
    await p.click("#last");
    await p.click("#play");
    await p.waitForTimeout(180);
    await p.click("#play");
    assert(Number(await p.inputValue("#scrub")) < 250);
    await p.click("#zero");
    await p.focus("#scrub");
    await p.keyboard.press("ArrowRight");
    assert.equal(await p.inputValue("#scrub"), "1");
    for (const id of ["code", "save"]) {
      const promise = p.waitForEvent("download");
      await p.click("#" + id);
      const d = await promise;
      const raw = fs.readFileSync(await d.path(), "utf-8");
      if (id === "code") assert.equal(raw.trim(), client);
      else assert.deepEqual(JSON.parse(raw).cards, data.silent[0].cards);
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(links, []);
    console.log(
      browser.version(),
      checks,
      "timeline checks, 77 layouts, 2 verified downloads",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
