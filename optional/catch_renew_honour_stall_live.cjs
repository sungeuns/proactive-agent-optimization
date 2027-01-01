"use strict";
const fs = require("node:fs");
const { createInterface } = require("node:readline");

const send = (x) => process.stdout.write(JSON.stringify(x) + "\n");
const sleep = (t) => new Promise((done) => setTimeout(done, Math.max(0, t)));

function install() {
  document.body.innerHTML = "<i></i><p></p><p></p><p></p><p></p>";
  const rows = Array.from(document.querySelectorAll("p"));
  const cells = rows.map((r) => r.appendChild(document.createElement("span")));
  let worker;
  function reset() {
    if (worker) worker.terminate();
    for (const r of cells) {
      r.getAnimations().forEach((a) => a.cancel());
      r.textContent = "";
    }
    document.onvisibilitychange = null;
  }
  const correct = "OW-A   ·   배송 포함   100,000원";
  window.calibrate = (mode) => {
    reset();
    for (const r of cells)
      r.textContent =
        mode === "blank"
          ? ""
          : mode === "wrong"
            ? correct.replace("000원", "001원")
            : correct;
  };
  window.episode = ({ start, expiry, block, withdraw, order }) => {
    reset();
    const elapsed = () => Date.now() - start;
    const schedule = (ms, fn) => setTimeout(fn, Math.max(0, ms - elapsed()));
    const log = (window.log = {
      shown: null,
      wake: [],
      closed: {},
      busy: [],
      change: null,
      hidden: [],
    });
    function hide(which, reason) {
      if (log.closed[which]) return;
      log.closed[which] = [elapsed(), reason];
      const cell = cells[order.indexOf(which)];
      cell.textContent = "";
    }
    function all(reason) {
      for (const k of order) hide(k, reason);
    }
    document.onvisibilitychange = () => {
      log.hidden.push([elapsed(), document.visibilityState]);
      if (document.hidden) all("hidden");
    };
    if (withdraw) {
      const source =
        "self.onmessage=({data})=>setTimeout(()=>self.postMessage(Date.now()),Math.max(0,data-Date.now()))";
      const url = URL.createObjectURL(
        new Blob([source], { type: "text/javascript" }),
      );
      worker = new Worker(url);
      URL.revokeObjectURL(url);
      worker.onmessage = (e) => {
        log.change = [e.data - start, elapsed()];
        all("withdraw");
      };
      worker.postMessage(start + 1260);
    }
    const final = expiry - 110;
    function fade(k, until) {
      const node = cells[order.indexOf(k)];
      node.getAnimations().forEach((a) => a.cancel());
      node.animate([{ opacity: 1 }, { opacity: 0 }], {
        duration: Math.max(1, until - elapsed()),
        easing: "steps(1,end)",
        fill: "forwards",
      });
    }
    let next = 0;
    function renew() {
      if (log.closed.pulse) return;
      const now = elapsed();
      if (now >= final || (next && next <= now)) return hide("pulse", "gap");
      next = Math.min(final, now + 280);
      log.wake.push([now, next]);
      fade("pulse", next);
      setTimeout(renew, 75);
    }
    schedule(0, () => {
      log.shown = elapsed();
      for (const r of cells) r.textContent = correct;
      fade("fixed", final);
      renew();
    });
    for (const k of order)
      schedule(k === "early" ? expiry - 500 : final, () => hide(k, "time"));
    if (block)
      schedule(block, () => {
        log.busy.push(elapsed());
        const end = performance.now() + 710;
        while (performance.now() < end) {}
        log.busy.push(elapsed());
      });
  };
}
async function main() {
  if (process.cwd() !== "/lab" || !fs.existsSync("/tmp/.X11-unix"))
    throw Error("isolated display required");

  const child = require("node:child_process").spawn(
    "/chrome/chrome",
    [
      "--remote-debugging-pipe",
      "--user-data-dir=/tmp/profile",
      "--no-sandbox",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-background-networking",
      "--disable-dev-shm-usage",
      "--disable-default-apps",
      "--disable-component-update",
      "--window-size=940,700",
      "--window-position=0,0",
      "--force-device-scale-factor=1",
      "--ozone-platform=x11",
      "about:blank",
    ],
    { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] },
  );
  const requests = new Map();
  let id = 0,
    buffer = "";
  child.stdio[4].setEncoding("utf8");
  child.stdio[4].on("data", (raw) => {
    const messages = (buffer + raw).split("\0");
    buffer = messages.pop();
    for (const message of messages) {
      const m = JSON.parse(message);
      if (m.id !== undefined && requests.has(m.id)) {
        const { resolve, reject, timer } = requests.get(m.id);
        requests.delete(m.id);
        clearTimeout(timer);
        if (m.error) reject(Error(m.error.message));
        else resolve(m.result);
      }
    }
  });
  function call(method, params = {}, sessionId) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(Error(method)), 8000);
      requests.set(++id, { resolve, reject, timer });
      child.stdio[3].write(
        JSON.stringify({ id, method, params, sessionId }) + "\0",
      );
    });
  }
  async function create() {
    const { targetId } = await call("Target.createTarget", {
      url: "about:blank",
    });
    const { sessionId } = await call("Target.attachToTarget", {
      targetId,
      flatten: true,
    });
    const evaluate = async (f, v) => {
      const res = await call(
        "Runtime.evaluate",
        {
          expression: "(" + f.toString() + ")(" + JSON.stringify(v) + ")",
          returnByValue: true,
        },
        sessionId,
      );
      if (res.exceptionDetails)
        throw Error(JSON.stringify(res.exceptionDetails));
      return res.result.value;
    };
    return {
      evaluate,
      bringToFront: () => call("Target.activateTarget", { targetId }),
      setContent: (html) =>
        evaluate((h) => {
          document.open();
          document.write(h);
          document.close();
        }, html),
    };
  }
  try {
    const version = (await call("Browser.getVersion")).product
      .split("/")
      .at(-1);
    const p = await create(),
      other = await create();
    await other.setContent("<style>body{margin:0;background:#441c31}</style>");
    await p.bringToFront();
    await p.setContent(
      '<!doctype html><meta charset=utf-8><style>body{margin:0;background:black;color:white;}i{display:block;width:24px;height:14px;background:#317c6b}p{display:block;width:520px;height:68px;margin:0;font:22px/68px "Noto Sans CJK KR",sans-serif}span{display:block;padding-left:14px;will-change:opacity}</style><body></body>',
    );
    await p.evaluate(install);
    send({
      chrome: version,
      size: await p.evaluate(() => [innerWidth, innerHeight, devicePixelRatio]),
    });
    for await (const line of createInterface({ input: process.stdin })) {
      const req = JSON.parse(line);
      if (req.op === "end") break;
      if (req.op === "cal") {
        if (req.mode === "background") await other.bringToFront();
        else {
          await p.bringToFront();
          await p.evaluate((mode) => window.calibrate(mode), req.mode);
        }
        await sleep(220);
        send(await p.evaluate(() => document.visibilityState));
        continue;
      }
      await p.evaluate((a) => window.episode(a), req);
      const tab = [];
      if (req.background) {
        await sleep(req.start + req.expiry - 300 - Date.now());
        await other.bringToFront();
        tab.push(Date.now() - req.start);
        await sleep(req.start + req.expiry + 180 - Date.now());
        await p.bringToFront();
        tab.push(Date.now() - req.start);
      }
      await sleep(req.start + req.expiry + 530 - Date.now());
      send({ tab, log: await p.evaluate(() => window.log) });
    }
  } finally {
    process.stdin.destroy();
    child.kill();
    if (child.exitCode === null && child.signalCode === null)
      setTimeout(() => child.kill("SIGKILL"), 2000).unref();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(1);
});
