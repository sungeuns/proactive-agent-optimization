"use strict";
// Offline merchant exercise, also runnable against the extracted pilot.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { readFileSync } = require("node:fs");
const { resolve } = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");
const source = resolve(
  process.argv[2] || resolve(__dirname, "../docs/compare.ko.html"),
);
const url = pathToFileURL(source).href;
const html = readFileSync(source, "utf8");
const policy = html
  .match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1]
  .split("; ");
for (const t of ["script", "style"]) {
  const sections = html.split("<" + t + ">");
  assert.equal(sections.length, 2);
  const text = sections[1].split("</" + t + ">")[0];
  const digest = createHash("sha256").update(text).digest("base64");
  assert.ok(policy.includes(t + "-src 'sha256-" + digest + "'"));
}
for (const dir of ["default-src", "connect-src", "form-action", "base-uri"]) {
  assert.ok(policy.includes(dir + " 'none'"));
}
async function visit(browser, width) {
  const context = await browser.newContext({
    offline: true,
    viewport: { width, height: 850 },
    locale: "ko-KR",
  });
  const page = await context.newPage();
  const faults = [];
  page.on("pageerror", (e) => faults.push(String(e)));
  page.on("console", (msg) => {
    if (msg.type() === "error") faults.push(msg.text());
  });
  page.on("request", (r) => {
    if (r.url() !== url) faults.push(r.url());
  });
  const locate = (sel) => page.locator(sel);
  const choose = async (id, value) => {
    await locate("#" + id).selectOption(value);
    assert.equal(await locate("#" + id).inputValue(), value);
  };
  const rows = () => locate(".case");
  const label = async (i) =>
    rows()
      .nth(i - 1)
      .locator(".out")
      .allTextContents();
  const checkLayout = async () => {
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    assert.deepEqual(
      await page.evaluate(() =>
        Array.from(document.querySelectorAll("button,select"))
          .filter(
            (s) => s.clientWidth <= 0 || s.scrollWidth > s.clientWidth + 1,
          )
          .map((s) => s.id),
      ),
      [],
    );
  };
  const score = async (a, b, gap) => {
    assert.deepEqual(await locate(".count strong").allTextContents(), [a, b]);
    assert.equal(
      await locate("#difference").textContent(),
      gap ? "OfferWatch − 기존  " + gap + "건" : "",
    );
  };
  await page.goto(url);
  assert.deepEqual(faults, []);
  assert.equal(await rows().count(), 6);
  await checkLayout();
  assert.equal(
    await locate("textarea,input,[contenteditable],form,a,img,iframe").count(),
    0,
  );
  await score("1 / 5", "2 / 5", "0 ~ +2");
  assert.deepEqual(await label(1), ["상품가만", "성공"]);
  assert.deepEqual(await label(2), ["조건 밖 표시", "한도 미충족"]);
  assert.deepEqual(await label(3), ["표시 미확인", "기한 초과"]);
  assert.deepEqual(await label(4), ["성공", "중복 표시"]);
  assert.deepEqual(await label(5), ["표시 없음", "성공"]);
  assert.deepEqual(await label(6), ["철회 후 표시", "표시 미확인"]);
  assert.match(
    await locate("#issues").innerText(),
    /시도 확인 5 \/ 5건\n표시 확인 4 \/ 4건/,
  );
  assert.match(
    await locate("#pairs").innerText(),
    /3쌍 · 기존만 1건 · OfferWatch만 2건/,
  );
  await locate("#product").click();
  await score("3 / 5", "1 / 5", "-3 ~ -1");
  assert.deepEqual(await label(1), ["성공", "성공"]);
  assert.deepEqual(await label(2), ["성공", "표시 없음"]);
  await locate("#total").click();
  await rows().nth(2).click();
  await choose("p0-screen", "once");
  await choose("p0-content", "total");
  assert.deepEqual(await label(3), ["판정 보류", "기한 초과"]);
  await choose("p0-when", "early");
  await score("2 / 5", "2 / 5", "0 ~ +1");
  await choose("p0-attempt", "later");
  assert.deepEqual(await label(3), ["기록 충돌", "기한 초과"]);
  assert.match(await locate("#issues").innerText(), /기록 충돌 확인 1 \/ 0건/);
  await choose("p0-attempt", "unknown");
  await score("2 / 5", "2 / 5", "0 ~ +1");
  await choose("p0-content", "error");
  assert.deepEqual(await label(3), ["내용 오류", "기한 초과"]);
  await choose("p0-screen", "none");
  assert.deepEqual(await label(3), ["표시 없음", "기한 초과"]);
  await choose("p0-screen", "once");
  assert.equal(await locate("#p0-content").inputValue(), "unknown");
  assert.equal(await locate("#p0-when").inputValue(), "unknown");
  await locate("#back").click();
  assert.equal(
    await page.evaluate(() => document.activeElement.id),
    "boardTitle",
  );
  await rows().nth(3).click();
  await choose("stop", "mid");
  assert.deepEqual(await label(4), ["성공", "철회 후 표시"]);
  assert.match(await locate("#issues").innerText(), /중복 확인 0 \/ 1건/);
  await choose("p1-last", "late");
  await checkLayout();
  await choose("p1-when", "later");
  await choose("p1-last", "early");
  assert.match(await locate("#issues").innerText(), /기록 충돌 확인 0 \/ 1건/);
  await choose("stop", "none");
  assert.match(await locate("#scope").innerText(), /사전 철회 1/);
  await choose("same", "different");
  assert.match(await locate("#scope").innerText(), /짝 불일치 1/);
  assert.ok((await label(4)).every((s) => s === "비교 제외"));
  await choose("reuse1", "solo");
  const current = await locate("#scores").innerText();
  await choose("reuse0", "no");
  assert.equal(await locate("#scores").innerText(), current);
  page.once("dialog", (d) => d.dismiss());
  await locate("#clear").click();
  assert.equal(await locate("#reuse1").inputValue(), "solo");
  page.once("dialog", (d) => d.accept());
  await locate("#clear").click();
  await score("—", "—", "");
  assert.deepEqual(await label(6), ["빈 행", "빈 행"]);
  assert.equal(await locate("#reuse1").inputValue(), "unknown");
  await choose("same", "match");
  await choose("p0-attempt", "early");
  await choose("p1-attempt", "sent");
  await score("—", "—", "");
  assert.match(await locate("#scope").innerText(), /조건 미확인 1/);
  await choose("totalGoal", "yes");
  await score("0 / 1", "0 / 1", "-1 ~ +1");
  assert.deepEqual(await label(1), ["표시 미확인", "표시 미확인"]);
  assert.equal(await locate(".rule .maybe").count(), 2);
  assert.equal(await locate(".rule .solid").count(), 0);
  await choose("same", "empty");
  await choose("same", "match");
  assert.equal(await locate("#p0-attempt").inputValue(), "unknown");
  await checkLayout();
  page.once("dialog", (d) => d.accept());
  await locate("#example").click();
  await score("1 / 5", "2 / 5", "0 ~ +2");
  assert.equal(await locate("#reuse1").inputValue(), "help");
  // The optional schedule analysis leaves the original totals unchanged.
  const summary = locate("#schedule summary");
  const group = (key) => locate('[data-group="' + key + '"]');
  const details = (key) => group(key).locator(".result b").allTextContents();
  assert.equal(await locate("#timing").isVisible(), false);
  await summary.press("Enter");
  await locate("#timing").waitFor();
  await checkLayout();
  assert.deepEqual(await details("known"), ["0건 · 0%", "2건 · 100%"]);
  assert.deepEqual(await details("blind"), ["1건 · 100%", "0건 · 0%"]);
  assert.deepEqual(await details("unknown"), ["0~1건 · 0~100%", "0건 · 0%"]);
  assert.deepEqual(await details("other"), ["0건 · 0%", "0~1건 · 0~100%"]);
  assert.match(await locate("#interpret").innerText(), /서로 다릅니다/);
  assert.match(await locate("#interpret").innerText(), /한 행사에만/);
  assert.match(await group("blind").innerText(), /첫 행사 기회 없음/);
  assert.match(await group("blind").innerText(), /둘째 행사 1쌍 · 차이 -1건/);
  assert.match(await group("blind").innerText(), /기존 100% · OfferWatch 0%/);
  await locate("#product").click();
  assert.deepEqual(await details("blind"), ["2건 · 100%", "0건 · 0%"]);
  assert.doesNotMatch(
    await locate("#interpret").innerText(),
    /한 행사에만|서로 다릅니다/,
  );
  await locate("#total").click();
  await choose("release", "no");
  await choose("priorA", "no");
  assert.equal(await rows().nth(0).locator("small").innerText(), "별도 조건");
  await choose("priorB", "no");
  assert.deepEqual(await details("blind"), ["1건 · 50%", "1건 · 50%"]);
  assert.match(await group("blind").innerText(), /첫 행사 1쌍 · 차이 \+1건/);
  await choose("budget", "no");
  assert.equal(await rows().nth(0).locator("small").innerText(), "별도 조건");
  await choose("budget", "unknown");
  assert.equal(await rows().nth(0).locator("small").innerText(), "모름");
  await locate("#product").click();
  assert.equal(await locate("#budget").inputValue(), "yes");
  assert.equal(await locate("#priorB").inputValue(), "yes");
  assert.match(
    await locate("#timing h3").innerText(),
    /상품가 충족 시점 · 일정 공개/,
  );
  await locate("#total").click();
  assert.match(
    await locate("#timing h3").innerText(),
    /결제액 충족 시점 · 모름/,
  );
  await score("1 / 5", "2 / 5", "0 ~ +2");
  await summary.press("Space");
  await locate("#timing").waitFor({ state: "hidden" });
  await score("1 / 5", "2 / 5", "0 ~ +2");
  await summary.click();
  await locate("#timing").waitFor();
  assert.equal(await locate("#budget").inputValue(), "unknown");
  assert.equal(await locate("#priorB").inputValue(), "no");
  await rows().nth(3).click();
  await choose("stop", "none");
  assert.match(await locate("#interpret").innerText(), /불시 비교가 없습니다/);
  assert.equal(await group("blind").locator(".result").count(), 0);
  assert.match(await rows().nth(3).locator("small").innerText(), /집계 제외/);
  await choose("same", "empty");
  assert.equal(await locate("#timing").isVisible(), false);
  await choose("same", "match");
  for (const id of ["release", "priorA", "priorB", "budget"])
    assert.equal(await locate("#" + id).inputValue(), "unknown");
  page.once("dialog", (d) => d.accept());
  await locate("#clear").click();
  await score("—", "—", "");
  assert.equal(await locate("#timing").isVisible(), false);
  assert.equal(await locate("#groups .result").count(), 0);
  await choose("same", "match");
  await choose("totalGoal", "yes");
  assert.deepEqual(await details("unknown"), [
    "0~1건 · 0~100%",
    "0~1건 · 0~100%",
  ]);
  await checkLayout();
  page.once("dialog", (d) => d.accept());
  await locate("#example").click();
  assert.equal(await locate("#priorA").inputValue(), "yes");
  assert.deepEqual(await details("blind"), ["1건 · 100%", "0건 · 0%"]);
  const grouped = await page.evaluate(() => {
    const options = ["yes", "no", "unknown"];
    const paths = [silent(), hit(), obs()];
    const labels = ["known", "blind", "other", "unknown"];
    let cases = 0;
    for (const release of options)
      for (const a of options)
        for (const b of options)
          for (const budget of options) {
            const tuple = [release, a, b, budget];
            const expected = tuple.includes("unknown")
              ? "unknown"
              : tuple.every((x) => x === "yes")
                ? "known"
                : tuple.join(",") === "no,no,no,yes"
                  ? "blind"
                  : "other";
            for (const goal of ["product", "total"])
              for (let i = 0; i < 3; i++)
                for (let j = 0; j < 3; j++) {
                  const index = cases % 6;
                  const row = pair(
                    "match",
                    "yes",
                    "yes",
                    "all",
                    paths[i],
                    paths[j],
                    { release, a, b, budget },
                  );
                  const excluded = pair(
                    "match",
                    "yes",
                    "yes",
                    "all",
                    hit(),
                    hit(),
                    row.start[goal],
                  );
                  excluded[goal] = "no";
                  const rows = Array.from({ length: 6 }, (_, k) =>
                    k === index ? row : excluded,
                  );
                  const groups = partition(rows, goal);
                  for (const key of labels) {
                    const value = groups[key],
                      active = Number(expected === key);
                    const low = Number(j === 1) - Number(i !== 0);
                    const high = Number(j !== 0) - Number(i === 1);
                    if (
                      value.paired.length !== active ||
                      value.low !== active * low ||
                      value.high !== active * high ||
                      value.events.some(
                        (e, k) =>
                          e.paired.length !==
                          Number(active === 1 && Math.floor(index / 3) === k),
                      )
                    ) {
                      throw Error(
                        JSON.stringify({ tuple, goal, i, j, key, index }),
                      );
                    }
                  }
                  cases++;
                }
          }
    const old = sample();
    for (const r of old) delete r.start;
    if (partition(old, "total").unknown.paired.length !== 5)
      throw Error("Missing evidence misclassified");
    // One campaign has three watches and one has a single watch. Equal
    // campaign weight can reverse the sign even on strictly paired data.
    const entry = (x, y) =>
      pair("match", "yes", "yes", "all", x, y, surprise());
    const values = [
      entry(hit(), silent()),
      entry(hit(), silent()),
      entry(hit(), hit()),
      entry(silent(), hit()),
      pair(),
      pair(),
    ];
    const weighted = () => balance(partition(values, "total").blind);
    const one = weighted();
    records = values;
    refresh();
    if (!/비중에 따라 앞선 경로가 바뀝니다/.test($("interpret").textContent))
      throw Error("Weighting reversal omitted");
    if (!one.reversal || one.pooled !== "-25%p" || one.equal !== "+16.7%p")
      throw Error("Unbalanced events misclassified");
    values[3] = entry(silent(), obs());
    refresh();
    if (/비중에 따라 앞선 경로가 바뀝니다/.test($("interpret").textContent))
      throw Error("Reversal cannot be established with an uncertain result");
    const missing = weighted();
    if (
      missing.reversal ||
      missing.pooled !== "-50~-25%p" ||
      missing.equal !== "-33.3~+16.7%p"
    )
      throw Error("Uncertain evidence wrongly resolved");
    values[3] = pair();
    if (weighted() !== null) throw Error("Missing event");
    reset(true);
    return cases;
  });
  assert.equal(grouped, 1458);
  assert.equal(
    await page.evaluate(() => localStorage.length + sessionStorage.length),
    0,
  );
  // Independently enumerate the two goals, uncertain windows, consent and content.
  const checked = await page.evaluate(() => {
    const codes = ["unknown", "early", "later", "late"];
    const amounts = ["unknown", "product", "total", "both", "error"];
    const controls = ["unknown", "none", "once", "repeat"];
    let total = 0;
    for (const aim of ["product", "total"])
      for (const eligible of ["yes", "no", "unknown"])
        for (const stop of ["none", "mid", "all"])
          for (const screen of controls)
            for (const when of codes)
              for (const content of amounts)
                for (const attempt of [
                  "early",
                  "later",
                  "late",
                  "unknown",
                  "none",
                  "sent",
                ]) {
                  const p = { attempt, screen, content, when, last: "late" };
                  const row = {
                    same: "match",
                    stop,
                    product: "yes",
                    total: "yes",
                    paths: [p, p],
                  };
                  row[aim] = eligible;
                  const tested = stats([row], aim);
                  const r = tested.lines[0][0];
                  const can = stop !== "none" && eligible === "yes";
                  const seen = screen === "once" || screen === "repeat";
                  const ti = codes.indexOf(when);
                  const called = codes.indexOf(attempt);
                  const cutoff = stop === "none" ? 0 : stop === "mid" ? 2 : 3;
                  const mismatch =
                    seen && (attempt === "none" || (ti > 0 && called > ti));
                  const revoked =
                    stop === "none" ||
                    (stop === "mid" && (ti >= 2 || screen === "repeat"));
                  const accurate = content === "both" || content === aim;
                  let expected = 0;
                  if (can && screen === "unknown") expected = null;
                  if (
                    can &&
                    screen === "once" &&
                    ti < cutoff &&
                    (accurate || content === "unknown")
                  ) {
                    expected = ti === 0 || mismatch || !accurate ? null : 1;
                  }
                  if (
                    tested.paired.length !== Number(can) ||
                    r.score !== expected ||
                    r.flags.duplicate !== (screen === "repeat") ||
                    r.flags.conflict !== mismatch ||
                    r.flags.after !== (seen && revoked) ||
                    tested.low !== -(expected === null ? 1 : 0) ||
                    tested.high !== (expected === null ? 1 : 0)
                  ) {
                    throw Error(
                      JSON.stringify({ aim, eligible, stop, p, expected, r }),
                    );
                  }
                  total++;
                }
    return total;
  });
  assert.equal(checked, 8640);
  assert.deepEqual(faults, []);
  await context.close();
  console.log(
    width +
      "px · six pairs, price and checkout goals, missing evidence, two-campaign reuse, " +
      checked +
      " states, " +
      grouped +
      " schedule cases verified",
  );
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const width of [320, 360, 768, 1280]) await visit(browser, width);
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
