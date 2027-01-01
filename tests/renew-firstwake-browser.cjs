"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { spawnSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");
const { gzipSync } = require("node:zlib");
const root = path.resolve(__dirname, "..");
const file = path.join(root, "docs/renew-firstwake.ko.html");
const seller = path.join(root, "docs/renew-firstplan.ko.html");
const code = fs.readFileSync(file, "utf8");
assert.match(
  code,
  /default-src 'none';.*connect-src 'none';.*form-action 'none'/,
);
assert.doesNotMatch(
  code,
  /\b(?:fetch|WebSocket|sendBeacon|XMLHttpRequest|localStorage|eval|innerHTML|outerHTML|indexedDB|EventSource|Notification|document\.write)\b|<iframe|<img |https?:\/\//i,
);
function model(html) {
  const context = { TextEncoder };
  vm.runInNewContext(
    html.match(/<script id="model">([\s\S]*?)<\/script>/)[1],
    context,
    { timeout: 2000 },
  );
  new vm.Script(html.match(/<script>([\s\S]*?)<\/script>/)[1]);
  return context;
}
const copy = (value) => JSON.parse(JSON.stringify(value));
const editor = model(fs.readFileSync(seller, "utf8")),
  m = model(code);
const t = 1900000000;
const watch = { price: 100000, limit: 100000, coupon: true };
const p = copy(m.demoPlan(t));
const example = copy(editor.example(t));
const match = m.target(p, t, watch);
assert.deepEqual([match.due, match.end], [t + 8, t + 68]);
assert.deepEqual(
  copy(match.events).map((e) => e.total),
  [102000, 100000, 105000],
);
assert.equal(m.target(p, t, { ...watch, coupon: false }).due, t);
assert.equal(m.target(p, t, { ...watch, limit: 99999 }).first, -1);
assert.equal(m.target(example, t, watch).due, t + 600);
assert.equal(m.target(p, t + 7, watch).due, t + 8);
assert.equal(m.target(p, t + 8, watch).due, t + 8);
assert.equal(m.target(p, t + 68, watch).first, -1);
assert.equal(m.target(p, t - 30, { ...watch, coupon: false }).due, t);
assert.equal(m.target(p, t + 8, { ...watch, limit: 105000 }).end, p.until);
assert.throws(() => m.target(p, p.until, watch));
const plans = [example, p];
for (let i = 0; i < 32; i++) {
  const asof = t + i;
  const steps = [];
  const count = i === 31 ? 32 : 1 + (i % 7);
  for (let j = 0; j < count; j++) {
    const from = asof + 6 * j;
    const coupon = [0, 500, 3000, 10000, 110000][(i + j) % 5];
    steps.push({
      from,
      freeFrom: 95000 + ((i * 3 + j) % 9) * 1000,
      delivery: ((i + j * 3) % 7) * 1000,
      coupon,
      through: coupon ? from + [-1, 0, 3, 4, 5, 6, 99][(i + j) % 7] : 0,
    });
  }
  plans.push({ asof, store: "test_" + i, until: asof + count * 6, steps });
}
let brute = 0,
  phases = 0,
  rejected = 0;
const cases = [];
for (const [index, plan] of plans.entries()) {
  const json = editor.build(plan)["plan.json"];
  assert.deepEqual(copy(m.readPlan(json)), plan);
  assert.deepEqual(copy(m.readPlan("\ufeff" + json)), plan);
  for (const price of [1, 97000, 100000, 100001, 105000, 9999999999]) {
    for (const limit of [0, 97000, 99999, 100000, 100001, 105000, 9999999998]) {
      for (const coupon of [false, true]) {
        const interest = { price, limit, coupon };
        for (const now of new Set([plan.asof, plan.asof + 2, plan.until - 1])) {
          const actual = m.target(plan, now, interest);
          const { due, end } = actual;
          cases.push([
            index,
            now,
            price,
            limit,
            coupon,
            due ?? null,
            end ?? null,
          ]);
          if (index === 0) continue;
          // A separate second-by-second oracle ignores the event sweep.
          let first, last;
          for (let at = now; at < plan.until; at++) {
            const r = plan.steps.findLast((row) => row.from <= at);
            const subtotal = Math.max(
              0,
              price - (coupon && at <= r.through ? r.coupon : 0),
            );
            const eligible =
              subtotal + (subtotal < r.freeFrom ? r.delivery : 0) <= limit;
            if (first === undefined && eligible) first = at;
            if (first !== undefined && last === undefined && !eligible)
              last = at;
            brute++;
          }
          assert.deepEqual(
            [due, end],
            [first, first === undefined ? undefined : (last ?? plan.until)],
          );
          if (first !== undefined) {
            for (let at = now; at <= plan.until; at++) {
              assert.equal(
                m.phase(actual, at),
                at < first
                  ? "waiting"
                  : at >= (last ?? plan.until)
                    ? "expired"
                    : "due",
              );
              phases++;
            }
          }
        }
      }
    }
  }
}
const json = JSON.stringify(p);
for (const raw of [
  json.replace('"store"', '"store":"x","store"'),
  json.replace('"store"', '"st\\u006fre":"x","store"'),
  json.replace('"coupon"', '"coupon":3,"coupon"'),
  json.replace("3000", "3000.0"),
  json.replace("3000", "3e3"),
  json.replace("3000", "-1"),
  json.replace("3000", "10000000000"),
  json.replace("3000", "null"),
  json.replace("firstwake-demo", "</script>"),
  json.replace("firstwake-demo", "a".repeat(49)),
  json.slice(0, -1) + ',"private":"oops"}',
  json.slice(0, -1) + ',"__proto__":{}}',
  json + "{}",
  " ".repeat(131073) + json,
  "",
  null,
  "[]",
  JSON.stringify({ ...p, until: t }),
  JSON.stringify({ ...p, steps: [] }),
  JSON.stringify({ ...p, steps: Array(33).fill(p.steps[0]) }),
  JSON.stringify({ ...p, steps: [{ ...p.steps[0], coupon: 0 }] }),
  JSON.stringify({ ...p, steps: [{ ...p.steps[0], through: 0 }] }),
  JSON.stringify({ ...p, steps: [p.steps[0], p.steps[0]] }),
]) {
  assert.throws(() => m.readPlan(raw));
  rejected++;
}
const next = copy(editor.issue(p, t + 1));
for (const [old, fresh, now] of [
  [p, example, t],
  [p, { ...p, until: t + 105 }, t],
  [next, p, t + 3],
  [null, p, p.until],
]) {
  assert.throws(() => m.acceptPlan(old, fresh, now));
  rejected++;
}
assert.deepEqual(m.acceptPlan(p, next, t + 2), next);
assert.deepEqual(m.acceptPlan(p, p, t + 2), p);
const reordered = Object.fromEntries(Object.entries(copy(p)).reverse());
reordered.steps = reordered.steps.map((row) =>
  Object.fromEntries(Object.entries(row).reverse()),
);
assert.deepEqual(m.acceptPlan(p, reordered, t), p);
const python = String.raw`import sys, json, base64, gzip
from tools import offerwatch_renew_firstplan as m
plans, cases=json.loads(gzip.decompress(base64.b64decode(sys.argv[1])))
for i,now,price,limit,coupon,due,end in cases:
    p=plans[i]
    # Use a synthetic once-over-budget amount to compare eligibility.
    w=[dict(price=price,limit=limit,prior=limit+1,coupon=coupon)]
    response=m.checks(p,p["store"],now,w)
    transitions=response["later"]
    target=now if response["check"] else transitions[0]["at"] if transitions else None
    until=None
    if target is not None:
        until=next((at for at in m.boundaries(p) if target<at<p["until"] and not m.terms.shortlist(m.current(p,p["store"],at),at,w)), p["until"])
    assert (target,until)==(due,end),(p,w,now,target,until,due,end)
`;
const arg = gzipSync(JSON.stringify([plans, cases])).toString("base64");
assert(arg.length < 120000);
const result = spawnSync(
  process.env.FIRSTPLAN_PYTHON || "python3",
  ["-B", "-S", "-c", python, arg],
  { cwd: root, encoding: "utf8", timeout: 45000 },
);
assert.equal(result.status, 0, result.error?.message || result.stderr);
console.log(
  "FirstWake verified",
  plans.length,
  "seller JSON exports,",
  cases.length,
  "paired Python windows,",
  brute,
  "cart seconds,",
  phases,
  "timer states,",
  rejected,
  "rejections.",
);
if (process.argv[2] !== "--data-only")
  live().catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
async function live() {
  const { chromium } = require("playwright");
  const browser = await chromium.launch({ args: ["--disable-gpu"] });
  try {
    const local = pathToFileURL(file).href,
      source = pathToFileURL(seller).href;
    const errors = [];
    const allowed = new Set([local, source]);
    const out = path.join(root, "artifacts", "ow-firstwake-ui");
    const shots = process.env.OW_FIRSTWAKE_SHOTS === "1";
    const context = await browser.newContext({
      locale: "ko-KR",
      timezoneId: "America/Los_Angeles",
      offline: true,
      serviceWorkers: "block",
      acceptDownloads: true,
      viewport: { width: 1180, height: 900 },
    });
    await context.route("**/*", (r) =>
      allowed.has(r.request().url()) ? r.continue() : r.abort(),
    );
    context.on("request", (r) => {
      if (!allowed.has(r.url())) errors.push(r.url());
    });
    context.on("page", (p) => {
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("console", (msg) => {
        if (msg.type() === "error") errors.push(msg.text());
      });
      p.on("dialog", async (d) => {
        errors.push(d.message());
        await d.dismiss();
      });
    });
    context.setDefaultTimeout(5000);
    async function shot(p, name) {
      if (!shots) return;
      fs.mkdirSync(out, { recursive: true });
      for (let i = 0; i < 3; i++) {
        await p.waitForTimeout(180);
        try {
          await p.screenshot({
            path: path.join(out, name + ".png"),
            fullPage: true,
            timeout: 5000,
          });
          return;
        } catch (e) {
          if (i === 2) throw e;
        }
      }
    }
    const page = await context.newPage();
    await page.addInitScript((base) => {
      let ms = base * 1000;
      Date.now = () => ms;
      window.simulated = (t, hidden) => {
        ms = t;
        if (hidden === null) return;
        Object.defineProperty(document, "visibilityState", {
          value: hidden ? "hidden" : "visible",
          configurable: true,
        });
        document.dispatchEvent(new Event("visibilitychange"));
      };
    }, t);
    const el = (id) => page.locator("#" + id),
      txt = (id) => el(id).innerText(),
      click = (id) => el(id).click(),
      input = (id, v) => el(id).fill(String(v));
    const state = () => el("active").getAttribute("data-phase");
    const instant = async (at, hidden = false) =>
      page.evaluate(
        ([t, h]) => window.simulated(t, h),
        [Math.round(at * 1000), hidden],
      );
    const check = (id, b = true) => el(id).setChecked(b);
    const saved = () =>
      page.evaluate(() => sessionStorage.getItem("offerwatch.firstwake.v1"));
    const upload = async (value) =>
      el("file").setInputFiles({
        name: "plan.json",
        mimeType: "application/json",
        buffer: Buffer.isBuffer(value)
          ? value
          : Buffer.from(JSON.stringify(value)),
      });
    const setWatch = async (w = watch) => {
      await input("price", w.price);
      await input("limit", w.limit);
      await check("coupon", w.coupon);
    };
    const checkTotal = async (n) => {
      await input("total", n);
      await check("stock");
      await click("verify");
    };
    const verifyNoResult = async () => {
      assert.equal(await el("feedback").textContent(), "");
      assert.equal(await el("stock").isChecked(), false);
      assert.equal(await el("total").inputValue(), "");
    };
    let layouts = 0;
    async function widths() {
      for (const width of [
        320, 340, 360, 375, 390, 410, 411, 430, 480, 540, 590, 719, 769, 770,
        771, 800, 960, 1024, 1180, 1440,
      ]) {
        await page.setViewportSize({ width, height: 844 });
        const bad = await page.evaluate(() => {
          const nodes = [
            document.documentElement,
            ...document.querySelectorAll(
              "body,main,header,footer,section,p,button,h1,h2,aside,li,label,div",
            ),
          ];
          return nodes
            .filter(
              (x) => x.clientWidth > 0 && x.scrollWidth > x.clientWidth + 1,
            )
            .map((x) => [x.id || x.tagName, x.scrollWidth, x.clientWidth]);
        });
        assert.deepEqual(
          bad,
          [],
          "overflow " + width + " " + JSON.stringify(bad),
        );
        layouts++;
      }
    }
    await page.goto(source);
    const downloading = page.waitForEvent("download");
    await el("json").click();
    const receipt = await downloading;
    assert.equal(receipt.suggestedFilename(), "plan.json");
    const downloaded = await receipt.path();
    assert.deepEqual(JSON.parse(fs.readFileSync(downloaded, "utf8")), example);
    await page.goto(local);
    await shot(page, "desktop");
    await widths();
    assert.equal(await el("active").isVisible(), false);
    assert.equal(await saved(), null);
    assert.match(await txt("hint"), /8초/);
    assert.match(await txt("reason"), /무료배송.*5,000원.*2,000원/);
    await page.setViewportSize({ width: 390, height: 844 });
    await shot(page, "setup-390");
    await input("limit", 99999);
    assert(await el("arm").isDisabled());
    await input("price", "1,2");
    assert(await el("arm").isDisabled());
    await input("price", 0);
    assert(await el("arm").isDisabled());
    await setWatch({ ...watch, coupon: false });
    assert.match(await txt("arm"), /지금/);
    await click("arm");
    assert.equal(await state(), "due");
    await click("cancel");
    await check("coupon");
    await click("arm");
    assert.equal(await state(), "waiting");
    assert.equal(await saved(), null);
    await shot(page, "waiting-390");
    await instant(t + 7.999);
    assert.equal(await state(), "waiting");
    await instant(t + 8);
    assert.equal(await state(), "due");
    assert.equal(await el("recheck").isVisible(), true);
    await verifyNoResult();
    await shot(page, "due-390");
    await click("verify");
    assert.match(await txt("feedback"), /원 단위/);
    await input("total", 100000);
    await click("verify");
    assert.match(await txt("feedback"), /체크/);
    await check("stock");
    await click("verify");
    assert.match(await txt("feedback"), /예시.*한도 이내/);
    await input("total", 100001);
    assert.equal(await txt("feedback"), "");
    assert.equal(await el("stock").isChecked(), false);
    await check("stock");
    await click("verify");
    assert.match(await txt("feedback"), /한도 초과/);
    await check("stock", false);
    assert.equal(await txt("feedback"), "");
    await instant(t + 10, true);
    assert.equal(await state(), "hidden");
    await verifyNoResult();
    assert.equal(await el("recheck").isVisible(), false);
    await instant(t + 65);
    assert.equal(await state(), "due");
    await checkTotal(99999);
    await instant(t + 67.999);
    assert.match(await txt("feedback"), /한도 이내/);
    // Simulate a queued click at the end boundary before the next timer task.
    await page.evaluate(
      (at) => {
        window.simulated(at, null);
        document.querySelector("#verify").click();
      },
      (t + 68) * 1000,
    );
    assert.equal(await state(), "expired");
    await verifyNoResult();
    await click("cancel");
    await instant(t);
    await click("arm");
    await click("cancel");
    await instant(t + 8);
    assert.equal(await el("active").isVisible(), false);
    await instant(t);
    await click("arm");
    await instant(t + 4, true);
    await instant(t + 8, true);
    assert.equal(await state(), "hidden");
    await instant(t + 68);
    assert.equal(await state(), "expired");
    await click("cancel");
    await instant(t);
    await click("arm");
    await instant(t - 1);
    assert.equal(await state(), "expired");
    assert.match(await txt("title"), /시간/);
    await click("cancel");
    await instant(t);
    await el("file").setInputFiles(downloaded);
    await page.getByText(/파일을 읽었어요/).waitFor();
    assert.equal(await el("price").inputValue(), "");
    assert.equal(await el("arm").isDisabled(), true);
    await setWatch();
    assert.match(await txt("hint"), /쿠폰 만료/);
    await check("remember");
    await click("arm");
    assert.equal(await state(), "waiting");
    assert((await saved()).includes("morning-shop"));
    await page.reload();
    assert.equal(await state(), "waiting");
    await instant(t + 599.999);
    assert.equal(await state(), "waiting");
    await instant(t + 600);
    assert.equal(await state(), "due");
    assert.equal(await el("sample").isVisible(), false);
    await checkTotal(92371);
    assert.match(await txt("feedback"), /직접 확인.*한도 이내/);
    assert(!(await saved()).includes("92371"));
    await shot(page, "import-390");
    await page.reload();
    await instant(t + 600);
    assert.equal(await state(), "due");
    await verifyNoResult();
    await instant(t + 1800);
    assert.equal(await state(), "expired");
    assert.equal(await saved(), null);
    await click("cancel");
    await instant(t);
    await click("arm");
    await instant(t + 2);
    await upload(editor.issue(example, t + 1));
    await page.getByText(/파일을 읽었어요/).waitFor();
    assert(await el("active").isHidden());
    assert.equal(await el("price").inputValue(), "100,000");
    await click("arm");
    await instant(t + 600);
    assert.equal(await state(), "due");
    await checkTotal(89999);
    await upload(example);
    await el("error").waitFor();
    assert.match(await txt("error"), /최신/);
    assert(await el("active").isHidden());
    assert(await el("arm").isDisabled());
    await verifyNoResult();
    await upload({ ...p, until: t + 900 });
    await page.getByText(/다른 매장입니다/).waitFor();
    for (const data of [
      Buffer.from("{"),
      Buffer.alloc(131073),
      Buffer.from([0xff, 0xff]),
    ]) {
      await upload(data);
      await page.getByText(/파일을 다시 선택/).waitFor();
      assert(await el("arm").isDisabled());
    }
    await click("demo");
    await instant(t);
    const terms = {
      store: "Q".repeat(48),
      asof: t + 1,
      until: t + 15,
      steps: [
        {
          from: t + 1,
          freeFrom: 110000,
          delivery: 5000,
          coupon: 0,
          through: 0,
        },
        {
          from: t + 5,
          freeFrom: 100000,
          delivery: 5000,
          coupon: 0,
          through: 0,
        },
        {
          from: t + 9,
          freeFrom: 100000,
          delivery: 0,
          coupon: 3000,
          through: t + 14,
        },
      ],
    };
    await upload(terms);
    await page.getByText(/파일을 읽었어요/).waitFor();
    await setWatch({ price: 9999999999, limit: 9999999999, coupon: true });
    await widths();
    await setWatch();
    assert.match(await txt("hint"), /조건 변경/);
    await click("arm");
    assert.equal(await state(), "waiting");
    await widths();
    await instant(t + 5);
    assert.equal(await state(), "due");
    await checkTotal(100000);
    await widths();
    await instant(t + 9);
    assert.equal(await state(), "due");
    await verifyNoResult();
    assert.match(await txt("headline"), /97,000/);
    await instant(t + 15);
    assert.equal(await state(), "expired");
    await widths();
    await click("reset");
    assert.equal(await el("price").inputValue(), "");
    assert.equal(await saved(), null);
    assert.equal(await el("watch").textContent(), "");
    assert.equal(await el("timeline").textContent(), "");
    await click("demo");
    await instant(t);
    await check("remember");
    await click("arm");
    assert(await saved());
    await click("cancel");
    assert.equal(await saved(), null);
    await page.reload();
    assert(await el("active").isHidden());
    await page.evaluate(() =>
      sessionStorage.setItem("offerwatch.firstwake.v1", "{bad"),
    );
    await page.reload();
    assert.match(await txt("error"), /복원/);
    assert.equal(await saved(), null);
    await page.evaluate(() => {
      Storage.prototype.setItem = () => {
        throw new DOMException("blocked", "SecurityError");
      };
    });
    await check("remember");
    await click("arm");
    assert.equal(await state(), "waiting");
    assert.match(await txt("status"), /임시 저장을 사용할 수 없어/);
    assert.equal(await saved(), null);
    await page.reload();
    assert(await el("active").isHidden());
    const timings = await Promise.all(
      [
        [360, "demo"],
        [390, "demo"],
        [800, "demo"],
        [1180, "demo"],
        [320, "coupon"],
        [430, "terms"],
      ].map(async ([width, kind]) => {
        const q = await context.newPage();
        await q.setViewportSize({ width, height: width === 320 ? 568 : 844 });
        await q.goto(local);
        let importedDue;
        if (kind !== "demo") {
          const at = Math.floor((await q.evaluate(() => Date.now())) / 1000);
          importedDue = at + 4;
          const offer = {
            store: "timer-store",
            asof: at,
            until: at + 60,
            steps:
              kind === "coupon"
                ? [{ ...p.steps[0], from: at, through: importedDue - 1 }]
                : [
                    {
                      from: at,
                      freeFrom: 110000,
                      delivery: 5000,
                      coupon: 0,
                      through: 0,
                    },
                    {
                      from: importedDue,
                      freeFrom: 100000,
                      delivery: 5000,
                      coupon: 0,
                      through: 0,
                    },
                  ],
          };
          await q.locator("#file").setInputFiles({
            name: "plan.json",
            mimeType: "application/json",
            buffer: Buffer.from(editor.build(offer)["plan.json"]),
          });
          await q.getByText(/파일을 읽었어요/).waitFor();
          await q.locator("#price").fill("100000");
          await q.locator("#limit").fill("100000");
          await q.locator("#coupon").setChecked(true);
        }
        await q.evaluate(() => {
          window.probe = new Promise((resolve) => {
            const section = document.getElementById("active");
            const observer = new MutationObserver(() => {
              if (section.dataset.phase !== "due") return;
              observer.disconnect();
              const appeared = Date.now();
              requestAnimationFrame(() =>
                requestAnimationFrame(() => {
                  const x = document.querySelector("#title"),
                    r = x.getBoundingClientRect();
                  resolve({
                    appeared,
                    frame: Date.now(),
                    visible:
                      document.visibilityState === "visible" &&
                      document.elementFromPoint(r.left + 8, r.top + 6) === x &&
                      document.querySelector("#recheck").checkVisibility(),
                    single: document.querySelectorAll("#recheck").length === 1,
                    verified: !!document.querySelector("#feedback").textContent,
                  });
                }),
              );
            });
            observer.observe(section, {
              attributes: true,
              attributeFilter: ["data-phase"],
            });
          });
        });
        const before = await q.evaluate(() => Date.now());
        await q.locator("#arm").click();
        const due = await q.evaluate(() => active.match.due * 1000);
        if (importedDue) assert.equal(due, importedDue * 1000);
        assert.equal(
          await q.locator("#active").getAttribute("data-phase"),
          "waiting",
        );
        if (width === 320)
          await q.evaluate(() =>
            window.scrollTo(0, document.body.scrollHeight),
          );
        await q.waitForFunction(
          () => document.querySelector("#active").dataset.phase === "due",
          {},
          { timeout: 14000 },
        );
        const first = await q.evaluate(() => window.probe);
        assert(first.appeared >= due, "early presentation");
        assert(
          first.visible && first.single && !first.verified,
          JSON.stringify(first),
        );
        await q.close();
        return {
          kind,
          width,
          elapsedMs: first.appeared - before,
          domDelayMs: first.appeared - due,
          frameDelayMs: first.frame - due,
        };
      }),
    );
    assert.deepEqual(errors, []);
    console.log(
      "FirstWake offline Chromium",
      browser.version(),
      layouts,
      "layouts, no unexpected requests or errors. Real foreground timers",
      JSON.stringify(timings),
    );
  } finally {
    await browser.close();
  }
}
