"use strict";
const assert = require("node:assert/strict"),
  fs = require("node:fs"),
  path = require("node:path"),
  { pathToFileURL } = require("node:url"),
  { Script, runInNewContext } = require("node:vm");
const source = path.resolve(__dirname, "../docs/renew-lotkeep.ko.html"),
  copy = process.env.OW_LOTKEEP_COPY || source,
  html = fs.readFileSync(copy, "utf8");
assert.equal(html, fs.readFileSync(source, "utf8"));
assert.match(html, /default-src 'none';.*connect-src 'none'/);
assert.doesNotMatch(
  html,
  /\.innerHTML|\.outerHTML|DOMParser|document\.write|localStorage|sessionStorage|indexedDB|sendBeacon|fetch\(|XMLHttpRequest|WebSocket|Notification|<a\s|<link\s|<[^>]+ src=/,
);
new Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
const model = html.match(/<script id="model">([\s\S]*?)<\/script>/)[1];

const { replay, readPacket, publish } = runInNewContext(
  model + ";({replay,readPacket,publish})",
);
const clean = (x) => JSON.parse(JSON.stringify(x));
const codes = ["11", "12", "21", "22"],
  rules = ["even", "cap3", "unknown"],
  subs = ["early", "late", "cancelled"];
function reference(c, rule, subscription) {
  const q = Number(c[0]) + Number(c[1]);
  const marks =
    rule === "even"
      ? [0, 2, 2, 0]
      : rule === "cap3"
        ? [0, 0, 0, 2]
        : [0, 0, 0, 0];
  const alert = q === 3 && rule === "even" && subscription === "early";
  const middle =
    rule === "even" ? q % 2 === 0 : rule === "cap3" ? q <= 3 : null;
  return [1, 2, 3, 3, 4].map((seq, i) => {
    const baseline =
      subscription === "late"
        ? seq >= 3
          ? 3
          : null
        : subscription === "cancelled" && i > 0
          ? null
          : 1;
    return {
      seq,
      allowed: seq === 2 ? middle : true,
      total:
        seq === 2 && middle === null
          ? null
          : (seq === 4 ? 97000 : 96000) * q + 4000,
      last: seq === 1 ? [0, 0, 0, 0] : marks,
      active: baseline !== null,
      baseline,
      action:
        alert && i === 2 ? "display" : alert && i === 4 ? "withdraw" : "hold",
      visible: alert && seq === 3,
      count: Number(alert && seq >= 3),
      plainCount: 0,
    };
  });
}
let cases = 0;
for (const c of codes)
  for (const rule of rules)
    for (const sub of subs) {
      const rows = clean(replay(c, rule, sub));
      assert.deepEqual(
        rows,
        reference(c, rule, sub),
        c + " " + rule + " " + sub,
      );
      cases++;
    }
assert.equal(cases, 36);
for (const args of [
  ["20", "even", "early"],
  ["11", "other", "late"],
  ["12", "even", "stop"],
  ["11", "constructor", "early"],
])
  assert.throws(() => replay(...args));
// The rebooted agent receives only the current board. A duplicate must not become a second notification.
const [first, missed, current, expensive] = publish("even");
const prior = readPacket(null, first, "21", true);
assert.equal(prior.action, "hold");
assert.equal(readPacket(prior, current, "21", false).action, "hold");
const resumed = readPacket(prior, current, "21", true);
assert.equal(resumed.action, "display");
let retry = resumed;
for (let i = 0; i < 100; i++) {
  retry = readPacket(retry, current, "21", true);
  assert.equal(retry.action, "hold");
  assert.ok(retry.visible);
  assert.equal(retry.count, 1);
}
const ended = readPacket(retry, expensive, "21", true);
assert.equal(ended.action, "withdraw");
assert.equal(ended.count, 1);
assert.equal(readPacket(ended, current, "21", true).visible, false);
assert.equal(readPacket(ended, missed, "21", true).head, 4);
assert.equal(readPacket(null, current, "21", true).action, "hold");
const expired = readPacket(prior, expensive, "21", true);
assert.equal(expired.action, "hold");
assert.equal(expired.visible, false);
assert.equal(
  readPacket(prior, publish("unknown")[2], "21", true).action,
  "hold",
);
assert.equal(readPacket(prior, publish("cap3")[2], "21", true).action, "hold");
console.log(
  "LotKeep 36 histories, 180 states and duplicate suppression verified",
);

if (process.argv.includes("--parity")) {
  // Replay the same five moments through the real merchant and reader. Only
  // the Python side sees the isolated shop's fixture, never the JS answers.
  const script = String.raw`
import json
from copy import deepcopy
from optional.catch_renew_lotbell_kit import load, measured
from optional.catch_renew_lotkeep_kit import CONFIG, SCOPE
from tools import offerwatch_renew_lotkeep as keep

grid = load("grid")


def history(rule):
    # Measurements from different shop states, arranged as a synthetic timeline.
    seller = keep.create(SCOPE)
    middle = "other" if rule == "unknown" else rule
    frames = []
    for n, name in enumerate(("open", middle, "open", "open")):
        local = deepcopy(measured(grid, name)["seller"])
        if n == 3:
            for item in local["stock"]["items"]:
                item["unit"] = 97000
        frames.append(keep.publish(seller, {"observed": n * 1000, "local": local}))
    a, b, c, d = frames
    return [a, b, c, c, d]


def check(code, subscription, frames):
    profile = deepcopy(CONFIG)
    (watch,) = profile["watches"]
    watch.update(a=int(code[0]), b=int(code[1]))
    name = watch["id"]
    params = [watch[k] for k in ("a", "b", "fee", "cap")]
    reader = plain = baseline = None
    count = plain_count = 0
    steps = []
    for index, (now, packet) in enumerate(zip((0, 1000, 2000, 2100, 3000), frames, strict=True)):
        if index == (2 if subscription == "late" else 0):
            reader = keep.create(SCOPE, profile, now)
            plain = keep.sync.Watch(SCOPE["shop"], SCOPE["skus"], *params)
        if index == 1 and subscription == "cancelled":
            cancelled = keep.accept(reader, {"now": 500, "cancel": [name], "packet": None})
            assert cancelled["result"] == "cancelled"
            plain.step(500, cancel=True)
            baseline = None
        frame = packet["current"]
        # The seller's offer remains observable to this test even when neither
        # reader sees it. Never deliver the middle frame, including on restart.
        decision = keep.choose(frame, params)
        active = reader is not None and name in keep.active(reader)
        action = "hold"
        visible = False
        if index == 1 and reader is not None:
            reader = json.loads(json.dumps(reader))
            plain = deepcopy(plain)
        elif reader is not None:
            out = keep.accept(reader, {"now": now, "cancel": [], "packet": packet})
            assert out["result"] == "current"
            assert reader["head"]["current"]["seq"] == frame["seq"]
            if active and baseline is None:
                baseline = reader["head"]["current"]["seq"]
            if name in out["changed"]:
                action = "display"
            elif name in out["withdrawn"]:
                action = "withdraw"
            visible = name in out["inbox"]
            if visible:
                entry = out["inbox"][name]
                assert entry["total"] == decision["total"]
                assert entry["entry"] == reader["members"][name]["entry"]
                assert entry["until"] > now
            count += len(out["changed"])
            plain_count += int(plain.step(now, frame)["action"] == "display")
        steps.append({
            "seq": frame["seq"], "allowed": decision["enough"],
            "total": decision["total"], "last": packet["lastShort"],
            "active": active, "baseline": baseline, "action": action,
            "visible": visible, "count": count, "plainCount": plain_count,
        })
    return steps


out = {}
for rule in ("even", "cap3", "unknown"):
    frames = history(rule)
    for code in keep.PAIRS:
        for subscription in ("early", "late", "cancelled"):
            out["/".join((code, rule, subscription))] = check(code, subscription, frames)
print(json.dumps(out, separators=(",", ":")))
`;
  const result = require("node:child_process").spawnSync(
    "python3",
    ["-B", "-S", "-c", script],
    {
      cwd: path.resolve(__dirname, ".."),
      stdio: ["ignore", "pipe", "pipe"],
      encoding: "utf8",
    },
  );
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr);
  const histories = JSON.parse(result.stdout);
  assert.equal(Object.keys(histories).length, 36);
  let checked = 0;
  for (const code of codes)
    for (const rule of rules)
      for (const subscription of subs) {
        const key = [code, rule, subscription].join("/");
        const actual = clean(replay(code, rule, subscription));
        assert.equal(histories[key].length, actual.length, key);
        for (const [index, step] of actual.entries()) {
          assert.deepEqual(step, histories[key][index], key + " step " + index);
          checked++;
        }
      }
  assert.equal(checked, 180);
  console.log(checked + " LotKeep browser/Python states matched");
}
async function browserCheck() {
  const browser = await require("playwright").chromium.launch();
  try {
    const url = pathToFileURL(copy).href;
    for (const width of [
      320, 360, 370, 371, 390, 420, 490, 550, 551, 600, 730, 800, 801, 920, 980,
      981, 1070, 1280,
    ]) {
      const page = await browser.newPage({
        offline: true,
        acceptDownloads: true,
        serviceWorkers: "block",
        locale: "ko-KR",
        viewport: { width, height: 920 },
      });
      const errors = [];
      page.setDefaultTimeout(5000);
      page.on("request", (r) => {
        if (r.url() !== url && !r.url().startsWith("blob:"))
          errors.push(r.url());
      });
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("console", (m) => {
        if (m.type() === "error") errors.push(m.text());
      });
      await page.goto(url);
      const at = (k) => page.locator("#" + k),
        content = (k) => at(k).textContent(),
        click = (k) => at(k).click();

      const fit = async () => {
        const issues = await page.evaluate(() => {
          const over = [
            ...document.querySelectorAll(
              "html,body,header,main,section,p,button,label,article,code,a,form,ol,li,div,small,b,span,h1,h2,h3,strong,footer,details,summary",
            ),
          ]
            .filter(
              (x) =>
                getComputedStyle(x).display !== "inline" &&
                x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => [
              x.tagName,
              x.id,
              x.className,
              x.scrollWidth,
              x.clientWidth,
            ]);
          return over;
        });
        assert.deepEqual(
          issues,
          [],
          width + "px overflow " + JSON.stringify(issues),
        );
      };
      const preview = async (label) => {
        await fit();
        if (process.env.OW_PREVIEW && [320, 390, 1280].includes(width)) {
          fs.mkdirSync(process.env.OW_PREVIEW, { recursive: true });
          await page.screenshot({
            path: path.join(
              process.env.OW_PREVIEW,
              "lotkeep-" + label + "-" + width + ".png",
            ),
            fullPage: true,
          });
        }
      };

      const choose = async (group, i) =>
        at(group).locator("button").nth(i).click();
      const state = () => at("device").getAttribute("data-notice");
      const numbers = () => at("ledger").locator("b").allTextContents();
      await preview("start");
      assert.equal(await state(), "live");
      assert.match(await content("result"), /퀸 2개 .*싱글 1개/);
      assert.equal(await content("plain"), "알림 0회");
      assert.equal(await content("count"), "알림 1회");
      assert.equal(await content("amount"), "292,000원");
      assert.deepEqual(await numbers(), ["0", "2", "2", "0"]);
      await at("curtain").press("Enter");
      assert.equal(await content("middle"), "수량 불가");
      assert.equal(await state(), "live");
      await click("again");
      await click("again");
      assert.match(await content("detail"), /2회/);
      assert.equal(await content("count"), "알림 1회");
      assert.equal(await state(), "live");
      await click("raise");
      assert.equal(await state(), "withdraw");
      assert.equal(await content("amount"), "295,000원");
      assert.equal(await content("count"), "알림 1회");
      assert.ok(await at("again").isDisabled());
      await preview("withdraw");
      await click("walk");
      assert.equal(await content("count"), "아직 비교 전");
      assert.deepEqual(await numbers(), ["0", "0", "0", "0"]);
      assert.ok(await at("curtain").isDisabled());
      await click("walk");
      assert.match(await content("result"), /꺼졌습니다/);
      assert.ok(await at("again").isDisabled());
      await click("curtain");
      await preview("offline");
      await click("walk");
      assert.equal(await state(), "live");
      await choose("rules", 1);
      assert.equal(await state(), "hold");
      assert.deepEqual(await numbers(), ["0", "0", "0", "2"]);
      await click("curtain");
      assert.equal(await content("middle"), "수량 허용");
      await choose("rules", 2);
      await click("curtain");
      assert.equal(await content("middle"), "미확인");
      assert.deepEqual(await numbers(), ["0", "0", "0", "0"]);
      await choose("rules", 0);
      await choose("subs", 1);
      assert.match(await content("detail"), /등록하기 전/);
      assert.equal(await content("count"), "알림 0회");
      await choose("subs", 2);
      assert.match(await content("result"), /해지/);
      assert.equal(await content("recap"), await content("result"));
      assert.equal(await at("review").isVisible(), width <= 800);
      if (width <= 800) {
        await at("review").press("Enter");
        assert.equal(
          await page.evaluate(() => document.activeElement.id),
          "order",
        );
      }
      await fit();
      await click("reset");
      await choose("ledger", 3);
      assert.equal(await content("amount"), "388,000원");
      assert.match(await content("result"), /예산/);
      await choose("ledger", 0);
      assert.equal(await state(), "hold");
      await choose("ledger", 1);
      assert.equal(await state(), "live");
      for (const id of ["why", "how"])
        await at(id).locator("summary").press("Enter");
      await fit();
      if (width === 320 || width === 390 || width === 1280) {
        const output = await page.evaluate(() => {
          const get = (id) => document.getElementById(id),
            choose = (id, i) => get(id).children[i].click(),
            status = () => get("device").dataset.notice;
          const result = [];
          for (let q = 0; q < 4; q++)
            for (let r = 0; r < 3; r++)
              for (let s = 0; s < 3; s++) {
                choose("ledger", q);
                choose("rules", r);
                choose("subs", s);
                const initial = status();
                get("again").click();
                const again = status();
                get("raise").click();
                result.push([
                  initial,
                  again,
                  status(),
                  get("count").textContent,
                  get("amount").textContent,
                ]);
              }
          return result;
        });
        let i = 0;
        for (const c of codes)
          for (const rule of rules)
            for (const sub of subs) {
              const ans = reference(c, rule, sub);
              assert.deepEqual(output[i++], [
                ans[2].visible ? "live" : "hold",
                ans[3].visible ? "live" : "hold",
                ans[4].action,
                "알림 " + ans[4].count + "회",
                ans[4].total.toLocaleString("ko-KR") + "원",
              ]);
            }
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(width + "px LotKeep checks passed");
    }
  } finally {
    await browser.close();
  }
}
if (!process.argv.includes("--data-only"))
  browserCheck().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
