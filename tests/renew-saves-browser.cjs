"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");
const { inflateSync } = require("node:zlib");
const { createHash } = require("node:crypto");
const { pathToFileURL } = require("node:url");
const root = path.resolve(__dirname, ".."),
  file = path.join(root, "docs/renew-saves.ko.html");
const html = fs.readFileSync(file, "utf8");
function embedded(id) {
  const part = html.match(
    new RegExp('<script id="' + id + '"[^>]*>([^]*?)</script>'),
  );
  assert.ok(part, id);
  return part[1];
}
assert.match(html, /connect-src 'none'/);
assert.doesNotMatch(
  html,
  /<(?:a|iframe|link)\s|<script[^>]*\ssrc=|\bfetch\(|navigator\.serviceWorker|showNotification|requestPermission/i,
);
const data = JSON.parse(embedded("records")),
  images = JSON.parse(embedded("images"));
const analyze = vm.runInNewContext(
  embedded("model") + "\nanalyze",
  Object.create(null),
  { timeout: 1000 },
);
// Restore XWD bytes including the unused, nonconstant fourth byte.
function original([image, padding]) {
  const png = Buffer.from(image, "base64"),
    mask = inflateSync(Buffer.from(padding, "base64"));
  assert.equal(png.readUInt32BE(16), 620);
  assert.equal(png.readUInt32BE(20), 170);
  assert.equal(png.readUInt16BE(24), 0x0802);
  assert.equal(png[28], 0);
  assert.equal(mask.length, 620 * 170);
  let parts = [];
  for (let i = 8; i < png.length;) {
    const n = png.readUInt32BE(i);
    if (png.toString("ascii", i + 4, i + 8) === "IDAT")
      parts.push(png.subarray(i + 8, i + 8 + n));
    i += 12 + n;
  }
  const packed = inflateSync(Buffer.concat(parts)),
    rgb = Buffer.alloc(620 * 170 * 3),
    raw = Buffer.alloc(620 * 170 * 4);
  assert.equal(packed.length, 170 * (620 * 3 + 1));
  for (let i = 0, j = 0; j < 170; j++) {
    const filter = packed[i++];
    assert.ok(filter <= 4);
    for (let x = 0; x < 1860; x++) {
      const k = j * 1860 + x,
        left = x < 3 ? 0 : rgb[k - 3],
        up = j ? rgb[k - 1860] : 0,
        diag = x >= 3 && j ? rgb[k - 1863] : 0;
      const p = left + up - diag,
        a = Math.abs(p - left),
        b = Math.abs(p - up),
        c = Math.abs(p - diag);
      const paeth = a <= b && a <= c ? left : b <= c ? up : diag;
      rgb[k] =
        packed[i++] + [0, left, up, Math.floor((left + up) / 2), paeth][filter];
    }
  }
  for (let i = 0; i < mask.length; i++) {
    raw[4 * i] = rgb[3 * i + 2];
    raw[4 * i + 1] = rgb[3 * i + 1];
    raw[4 * i + 2] = rgb[3 * i];
    raw[4 * i + 3] = mask[i];
  }
  return createHash("sha256").update(raw).digest("hex");
}
const all = [];
const fmt = (n) => n.toLocaleString("ko-KR");
const expected = {
  partial: {
    price: [6, 4, 3, 642],
    all: [8, 2, 2, 846],
    once: [7, 0, 0, 846],
    after: [10, 0, 0, 846],
    wait: [7, 0, 0, 890],
    reload: [10, 0, 0, 1330],
    merge: [10, 0, 0, 1073],
  },
  total: {
    price: [6, 4, 3, 642],
    all: [8, 2, 2, 846],
    once: [7, 0, 0, 846],
    after: [10, 0, 0, 846],
    wait: [5, 0, 0, 883],
    reload: [10, 0, 0, 1323],
    merge: [10, 0, 0, 1162],
  },
};
for (const group of ["partial", "total"]) {
  const doc = JSON.parse(
    fs.readFileSync(
      path.join(
        root,
        "results",
        "measured",
        "catch-renew-saves-" + group + ".json",
      ),
      "utf8",
    ),
  );
  assert.deepEqual(data[group], doc);
  const t = doc.trial;
  assert.equal(t.width, group === "partial" ? 380 : 560);
  for (const mode of Object.keys(expected[group])) {
    const trace = t.reads[mode],
      events = t.records[mode]
        .filter((x) => x[0] === "checked")
        .map((x) => x[2].event);
    const previous = new Set();
    let index = 0;
    for (const [round, c] of t.cases.entries()) {
      const visual = c.visual[mode],
        event = events[round],
        key = [group, round, mode].join("-");
      const targets = c.observed
        .filter(([, value, flag]) => value === 120000 && flag === false)
        .map((x) => x[0]);
      assert.deepEqual(
        targets,
        Array.from(
          { length: 5 },
          (_, j) => "WX-" + (round === 0 ? 103 + j : 101 + j),
        ),
      );
      const first = trace[index++];
      assert.deepEqual([first[0], first[2]], ["read", round]);
      const pages = [first];
      if (round === 1 && ["reload", "merge"].includes(mode)) {
        const next = trace[index++];
        assert.equal(next[0], mode);
        assert.deepEqual(next[2], [round, first[4][1]]);
        pages.push(next);
      }
      for (const reply of pages)
        assert.equal(Buffer.byteLength(JSON.stringify(reply[4])), reply[3]);
      const payload = pages.reduce((n, x) => n + x[3], 0);
      const ticks = visual.frames.flatMap(([hash, points]) =>
        points.map((time) => ({ hash, time })),
      );
      const end = c.due + 9600;
      assert.equal(end, first[4][2]);
      const gap = Math.max(
        ...ticks.slice(1).map((x, i) => x.time - ticks[i].time),
      );
      assert.ok(gap <= 150 && ticks[0].time < 0 && ticks.at(-1).time >= 9600);
      const empty = event.state === "hold";
      if (empty) {
        assert.equal(key, "total-1-wait");
        assert.ok(!Object.hasOwn(images, key));
        assert.equal(event.items.length, 0);
        assert.ok(ticks.every((x) => x.hash === visual.blank));
      } else {
        assert.equal(event.state, "registered");
        assert.equal(original(images[key]), visual.expected, key);
        const frames = ticks.filter((x) => x.hash === visual.expected);
        assert.ok(frames.length > 0);
        const left = ticks.indexOf(frames[0]),
          right = ticks.indexOf(frames.at(-1));
        assert.equal(right - left + 1, frames.length);
        assert.ok(frames[0].time >= event.shown - c.due);
        assert.ok(frames.at(-1).time - frames[0].time >= 1000);
        assert.ok(
          ticks
            .slice(right + 1)
            .some((x) => x.hash === visual.blank && x.time < 9600),
        );
        assert.ok(
          ticks
            .filter((x) => x.time >= 9600)
            .every((x) => x.hash === visual.blank),
        );
      }
      const chips = event.items.map(([sku, price, until], i) => {
        const row = trace[index++];
        assert.equal(until, end);
        assert.equal(row[0], "quote");
        assert.equal(row[3], sku);
        assert.deepEqual(row[5], [price - 4000, 4000, price, true]);
        const yes = targets.includes(sku),
          duplicate = !yes && previous.has(sku);
        const visible = visual.altered[i].every((v) => v !== visual.expected);
        return { sku, price, yes, duplicate, visible };
      });
      const score = chips.filter((x) => x.yes && x.visible).length;
      const outside = chips.filter((x) => !x.yes && x.visible).length;
      const duplicate = chips.filter((x) => x.duplicate && x.visible).length;
      const result = analyze(doc, round, mode);
      assert.equal(result.score, score, key);
      assert.equal(result.outside, outside);
      assert.equal(result.duplicate, duplicate);
      assert.equal(result.gap, gap);
      assert.equal(result.requests, pages.length);
      assert.equal(result.bytes, payload);
      assert.equal(result.extra, pages[1]?.[3] || 0);
      assert.deepEqual([...result.pending], first[4][3]);
      assert.deepEqual(
        [...result.miss],
        targets.filter((k) => !chips.some((x) => x.visible && x.sku === k)),
      );
      assert.deepEqual([...result.previous], [...previous]);
      assert.deepEqual(
        Array.from(result.chips, (x) => [
          x.sku,
          x.price,
          x.ok,
          x.duplicate,
          x.visible,
        ]),
        chips.map((x) => [x.sku, x.price, x.yes, x.duplicate, x.visible]),
      );
      const bad = structuredClone(doc);
      bad.trial.cases[round].visual[mode].frames[0][1][0] -= 200;
      assert.equal(analyze(bad, round, mode).score, null);
      if (empty) {
        const wrong = structuredClone(doc);
        wrong.trial.cases[round].visual[mode].frames[0][0] = "other";
        assert.equal(analyze(wrong, round, mode).score, null);
      } else {
        const changed = structuredClone(doc);
        changed.trial.cases[round].visual[mode].altered[0][1] = visual.expected;
        const x = analyze(changed, round, mode);
        assert.equal(x.chips[0].visible, false);
      }
      const body = empty ? "알림 등록 보류" : visual.text.join(" · ");
      const facts = {
        text: body,
        bytes: "공개 응답 " + fmt(payload) + " B",
        requests: "가격표 조회 " + pages.length + "회",
        checked: "단품 검산 " + chips.length + "회",
        outsiders: "조건 밖 " + outside + "개 · 그중 중복 " + duplicate + "개",
        score: score + " / 5",
      };
      for (const [field, value] of Object.entries(facts))
        assert.equal(result.fields[field], value, key + " " + field);
      all.push({
        group,
        round,
        mode,
        key,
        empty,
        chips,
        score,
        outside,
        duplicate,
        payload,
        facts,
        samples: ticks.length,
      });
      for (const x of chips) previous.add(x.sku);
    }
    assert.equal(index, trace.length);
    const pair = all.slice(-2);
    assert.deepEqual(
      ["score", "outside", "duplicate", "payload"].map(
        (k) => pair[0][k] + pair[1][k],
      ),
      expected[group][mode],
      group + " " + mode,
    );
  }
}
assert.equal(all.length, 28);
assert.equal(Object.keys(images).length, 27);
console.log(
  "PASS 27 PNG → XWD digests + 1 observed blank, 28 windows, byte counts, previous notifications and evidence checks",
);
async function main() {
  if (process.argv.includes("--data-only")) return;
  const { chromium } = require("playwright"),
    browser = await chromium.launch();
  try {
    const page = await browser.newPage({ locale: "ko-KR", offline: true }),
      errors = [],
      requests = [],
      url = pathToFileURL(file).href;
    page.setDefaultTimeout(10000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => requests.push(r.url()));
    await page.goto(url);
    assert.equal(await page.locator("#before").textContent(), "3개");
    assert.equal(await page.locator("#after").textContent(), "5개");
    for (const width of [320, 390, 768, 1024, 1440]) {
      await page.setViewportSize({ width, height: 920 });
      await page.locator("#round").selectOption("1");
      await page.locator("#group").selectOption("total");
      for (const id of ["delay", "cost", "best", "again", "old"]) {
        await page.locator("#" + id).click();
        assert.equal(
          await page.locator("#" + id).getAttribute("aria-pressed"),
          "true",
        );
        if (id === "delay") {
          assert.equal(await page.locator("#before").textContent(), "0개");
          assert.equal(await page.locator(".blank").count(), 1);
          assert.equal(await page.locator(".frame").count(), 1);
        }
      }
      await page.locator(".frame").first().click();
      assert.ok(await page.locator("#zoom").isVisible());
      await page.locator("#close").click();
      assert.ok(await page.locator("#zoom").isHidden());
      const issues = await page.evaluate(async (all) => {
        const el = (id) => document.getElementById(id),
          problems = [],
          pics = JSON.parse(el("images").textContent);
        for (const [i, c] of all.entries()) {
          const other = all[Math.floor(i / 14) * 14 + ((i + 2) % 14)];
          for (const [key, value] of Object.entries({
            group: c.group,
            round: c.round,
            left: c.mode,
            right: other.mode,
          }))
            el(key).value = String(value);
          el("round").dispatchEvent(new Event("change"));
          const cards = document.querySelectorAll("#cards article");
          for (const [j, v] of [c, other].entries()) {
            const fail = (s) => problems.push([v.key, s]);
            const card = cards[j],
              img = card.querySelector("img");
            if (v.empty) {
              const blank = card.querySelector(".blank");
              if (
                img ||
                !blank ||
                !blank.textContent.includes(v.samples + "개 표본")
              )
                fail("empty");
            } else {
              await img.decode();
              if (
                img.naturalWidth !== 620 ||
                img.naturalHeight !== 170 ||
                img.src !== "data:image/png;base64," + pics[v.key][0]
              )
                fail("image");
            }
            if (el(j ? "after" : "before").textContent !== v.score + "개")
              fail("score");
            for (const [key, value] of Object.entries(v.facts))
              if (
                card.querySelector("[data-key=" + key + "]").textContent !==
                value
              )
                fail(key);
            const chips = card.querySelectorAll(".chip");
            if (chips.length !== v.chips.length) fail("count");
            v.chips.forEach((x, k) => {
              const chip = chips[k];
              if (
                chip.querySelector("strong").textContent !== x.sku ||
                !chip.textContent.includes(
                  x.price.toLocaleString("ko-KR") + "원",
                ) ||
                chip.classList.contains("hit") !== (x.yes && x.visible) ||
                chip.classList.contains("wrong") !== (!x.yes && x.visible) ||
                chip.textContent.includes("중복") !== x.duplicate
              )
                fail("chip");
            });
            card.querySelector("details").open = true;
          }
          for (const btn of el("options").children) {
            btn.click();
            if (
              btn.getAttribute("aria-pressed") !== "true" ||
              !el("story").textContent.includes(btn.value)
            )
              problems.push("story");
          }
          if (document.documentElement.scrollWidth > window.innerWidth)
            problems.push("overflow " + window.innerWidth);
        }
        return problems;
      }, all);
      assert.deepEqual(issues, []);
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(requests, [url]);
    console.log(
      "PASS Chromium",
      browser.version(),
      "28 outcomes × 5 viewports, all SKUs, presets, blank and zoom",
    );
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
