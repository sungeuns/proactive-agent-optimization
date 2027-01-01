// Same Woo item, matched text, and one persistent watch per publication/reader.
"use strict";
const assert = require("node:assert/strict");
const { gateway, runStore, shopSession } = require("./markup-live-browser.cjs");
const {
  prepare,
  phase,
  withReader,
  observeText,
} = require("./markup-channel-browser.cjs");
const modes = ["markdown", "text"];
const methods = modes.flatMap((mode) => Array.from("ABCDEF", (v) => mode + v));
const plans = Object.fromEntries(
  [1, 5, 13, 43, 121].flatMap((n) => [
    ["p" + n + "-late", "HHL"],
    ["p" + n + "-brief", "HLH"],
  ]),
);
Object.assign(plans, {
  cut: "HHL",
  never: "HHH",
  revoke: "HHL",
  expiry: "HHL",
  stale: "HHL",
  phantom: "HHH",
  shift: "HHL",
});

function size(name, step) {
  if (name === "shift" && step === 0) return 1;
  if (name === "cut") return 512;
  return Number(name.match(/^p(\d+)-/)?.[1] ?? 43);
}

function variants(listing, name, step, length = size(name, step)) {
  const {
    pages: { A, C: B },
    sentence,
  } = prepare(listing, "long", false, length);
  const line = '<p class="ow-detail">' + sentence + "</p>";
  const start = B.indexOf(line);
  const opening = "<article>",
    closing = "</article>";
  const marker = "</form>" + opening + "<h2>상품 설명</h2>";
  const left = B.indexOf(marker) + 7;
  const right = B.indexOf(closing, left);
  assert.equal(B.split(marker).length, 2);
  assert.equal(B.split(line).length, 2);
  assert(
    start >= 0 &&
      start < left &&
      right > left &&
      B.slice(right - 4, right) === "</p>",
  );
  // Cut precisely the wrapper added in prepare(). Never edit the native theme.
  const inner = B.slice(left + opening.length, right);
  assert(!inner.includes("<article"));
  const C =
    B.slice(0, start) +
    opening +
    B.slice(start, left) +
    B.slice(left + opening.length);
  const F = B.slice(0, left) + inner + B.slice(right + closing.length);
  assert.equal(C.length, B.length);
  assert.equal(F.length, B.length - opening.length - closing.length);
  let notice = sentence;
  if (name === "stale" && step === 2)
    notice = sentence.replace("2,500원", "4,000원");
  if (name === "phantom" && step === 1)
    notice = sentence.replace("4,000원", "2,500원");
  const D =
    '<!doctype html><html lang="ko"><meta charset="utf-8"><title>단품 배송 안내</title><main><article><h1>단품 배송 안내</h1><p>{quote}</p></article></main></html>'.replace(
      "{quote}",
      notice,
    );
  return { pages: { A, B, C, D, F }, sentence, notice };
}

function select(checks) {
  const pass = (k) =>
    modes.every((mode) => {
      const record = checks[mode + k];
      return record.quotes === 1 && !record.truncated;
    });
  return !pass("B") && pass("C") ? "C" : "B";
}

function trial() {
  const preflight = new Map();
  async function publish(listing, name, step, extract) {
    const result = variants(listing, name, step);
    const { pages, sentence } = result;
    if (step === 0) {
      assert(!preflight.has(name));
      const sample = {};
      for (const mode of modes)
        for (const k of ["B", "C"]) {
          sample[mode + k] = (
            await observeText(extract, pages[k], mode, sentence)
          ).meta;
        }
      preflight.set(name, sample);
    }
    pages.E = pages[select(preflight.get(name))];
    return result;
  }
  return { methods, preflight, publish };
}

async function experiment(run) {
  assert(["first", "repeat"].includes(run));
  const study = trial();
  const data = await withReader(
    (extract) =>
      shopSession((ask) =>
        gateway((home, observe) =>
          runStore(run, ask, home, observe, {
            methods,
            plans,
            observePhase: (...args) => phase(extract, ...args, study),
            key: "channel",
            planPath: "research/markup-shape-plan.ko.md",
          }),
        ),
      ),
    Object.keys(plans).length * 4 +
      (Object.keys(plans).length * 3 - 1) * methods.length,
  );
  assert.equal(study.preflight.size, data.cases.length);
  for (const c of data.cases) c.preflight = study.preflight.get(c.name);
  return data;
}
if (require.main === module) {
  assert.equal(process.argv.length, 3);
  experiment(process.argv[2])
    .then((data) => console.log(JSON.stringify(data)))
    .catch((e) => {
      console.error(e);
      process.exitCode = 1;
    });
}
module.exports = { variants, trial, select, size };
