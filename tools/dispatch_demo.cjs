"use strict";
// Local rehearsal only. No files, orders, external calls or permanent grants.
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const S = require("./stamp.js");
const R = require("./rung.js");
const { dispatch } = require("./stamp_agent.cjs");
const { readyFirst } = require("./dispatch_first.cjs");

const help = `node tools/dispatch_demo.cjs
node tools/dispatch_demo.cjs profile --allow-local [등록수 [가상한도]] < offer.json

첫 명령은 연결을 한 번 놓친 예시를 재생합니다.
두 번째 명령에는 출처를 확인한 Rung 총액 상한 JSON 한 장만 넣으세요.
기본 형식 T, 최대 400,000바이트, 공지 시각은 0보다 커야 합니다.
가상 등록 1~2,000개를 파일 첫 행부터 차례로 배정하고 끝에서 처음으로 돌아갑니다.
기본 등록 수는 128개, 한도는 원 또는 미국 센트 단위로 10000입니다.
실제 등록, 장바구니 조회, 주문과 외부 전송은 없습니다.`;

function registration(i, market, item, budget, g, registered, until) {
  return {
    approved: true,
    localId: "demo" + i,
    market,
    item,
    budget,
    method: R.method("totalJSON", g),
    checks: 1,
    registered,
    until,
    maxAge: 60000,
    feeAge: 60000,
    reserve: 0,
  };
}

// Advance the same simulated clock for each checkpoint. Check a new copy
// of each watch on every reception, including a replay of a complete file.
async function scenario(run, remaining) {
  const market = ["local", "today", "KRW", "one"];
  const at = 10000,
    until = at + remaining;
  const items = ["Cup", "Tea", "Box"];
  const prices = [9700, 11700, 11700];
  const fees = [
    [301, 301, 301],
    [300, 300, 300],
    [299, 300, 299],
  ];
  const grants = [
    ["Cup", 9500],
    ["Cup", 9999],
    ["Cup", 10000],
    ["Cup", 10000],
    ["Tea", 12000],
    ["Box", 12000],
  ];
  let state = null;
  const docs = fees.map((f, j) => {
    state = S.next(state, {
      approved: true,
      market,
      at: at - (2 - j) * 4000,
      until,
      rows: items.map((item, i) => [item, prices[i], f[i]]),
    });
    return R.pack(state, R.spec("totalJSON", 500));
  });
  const saved = new Map(),
    checked = new Set(),
    amounts = [];
  let now = 2000;
  async function receive(index) {
    const entries = grants.map(([item, budget], i) => {
      const config = registration(i, market, item, budget, 500, 1000, until);
      const signal =
        index === 2 && i === 2
          ? AbortSignal.abort()
          : new AbortController().signal;
      return {
        config,
        saved: saved.get(i),
        signal,
        clock: () => now,
        save(snapshot) {
          signal.throwIfAborted();
          saved.set(i, structuredClone(snapshot));
          now += 400;
        },
        quote(request, stop) {
          stop.throwIfAborted();
          assert(
            !checked.has(i) &&
              saved.get(i).state.spent === 1 &&
              request.item === item &&
              now < request.before,
          );
          checked.add(i);
          const n = items.indexOf(item),
            p = prices[n],
            fee = fees[index][n];
          const row =
            item === "Box" ? [item, null, null, null] : [item, p, p + fee, fee];
          return { forRequest: request, observedAt: now, row };
        },
        report(notice, stop) {
          stop.throwIfAborted();
          assert(
            now < notice.before &&
              notice.localId === config.localId &&
              notice.total <= budget,
          );
          amounts.push(notice.total);
        },
      };
    });
    return run({ text: docs[index], entries, parallel: 1, order: "upper" });
  }
  assert((await receive(0)).every((s) => s === "held"));
  assert((await receive(0)).every((s) => s === "duplicate"));
  now = at;
  const outcome = await receive(2);
  assert.equal(outcome[2], "aborted");
  assert(!checked.has(2) && !outcome.includes("failed"));
  const totals = [...amounts],
    checks = checked.size;
  const replay = await receive(2);
  assert(!replay.includes("reported") && !replay.includes("failed"));
  assert.deepEqual(amounts, totals);
  assert.equal(checked.size, checks);
  return {
    totals,
    checks,
    unavailable: outcome.filter((x) => x === "unavailable").length,
  };
}

async function demo() {
  const serial = await scenario(dispatch, 2200);
  const prioritized = await scenario(readyFirst, 2200);
  const relaxed = await scenario(dispatch, 6000);
  assert.deepEqual(relaxed, await scenario(readyFirst, 6000));
  return { serial, prioritized, relaxed };
}

function positive(s, max) {
  assert(/^[1-9][0-9]{0,11}$/.test(s) && Number(s) <= max);
  return Number(s);
}

async function readOffer(input) {
  let text = "";
  for await (const part of input) {
    assert(text.length + part.length <= 400000);
    text += part.toString("latin1");
  }
  return text.replace(/\r?\n$/, "");
}

// Compare the two local schedulers on the same synthetic input, not a live
// seller's response time. No price is fabricated from a published ceiling.
async function profile(text, n, budget) {
  const spec = R.spec("totalJSON", JSON.parse(text)[7]);
  const [, , market, , at, end, rows] = R.decode(text, spec);
  assert(at > 0);
  async function measure(run) {
    const saved = new Map();
    let candidates = 0;
    const entries = Array.from({ length: n }, (_, i) => {
      const item = rows[i % rows.length][0];
      return {
        config: registration(
          i,
          market,
          item,
          budget,
          spec.g,
          at - 1,
          Math.min(end, at + 60000),
        ),
        signal: new AbortController().signal,
        clock: () => at,
        save(snapshot) {
          saved.set(i, snapshot);
        },
        quote(request) {
          candidates++;
          return {
            forRequest: request,
            observedAt: at,
            row: [item, null, null, null],
          };
        },
        report() {
          throw Error();
        },
      };
    });
    const start = performance.now();
    const out = await run({ text, entries, parallel: 4, order: "upper" });
    const elapsed = performance.now() - start;
    assert(
      out.every((s) => s === "held" || s === "unavailable") && saved.size === n,
    );
    assert.equal(out.filter((s) => s === "unavailable").length, candidates);
    return { elapsed, out };
  }
  const reference = (await measure(dispatch)).out;
  assert.deepEqual((await measure(readyFirst)).out, reference);
  const times = [[], []];
  for (const order of [
    [0, 1],
    [1, 0],
    [1, 0],
    [0, 1],
  ]) {
    for (const i of order) {
      const { elapsed, out } = await measure(i === 0 ? dispatch : readyFirst);
      assert.deepEqual(out, reference);
      times[i].push(elapsed);
    }
  }
  const medians = times.map((v) => {
    v.sort((a, b) => a - b);
    return ((v[1] + v[2]) / 2).toFixed(2);
  });
  return [
    "내 기기에서 공지 시각으로 재생 · 실제 조회와 발송 없음",
    `상품 ${rows.length}개 · 가상 등록 ${n}개 · 확인 후보 ${reference.filter((s) => s === "unavailable").length}개`,
    `등록 순서 ${medians[0]}ms · 예산에 맞는 상품 우선 ${medians[1]}ms`,
    "각 방식 한 번 예열 후 순서를 바꿔 네 번 측정한 중앙값입니다.",
    "공지와 등록 검사, 후보 판단, 메모리 저장까지 포함합니다.",
    "후보에는 금액 없이 응답합니다. 파일 읽기와 등록 생성, 매장 응답과 알림 시간은 제외합니다.",
  ].join("\n");
}

async function main(args, input) {
  if (args.length === 1 && args[0] === "--help") return help;
  if (args.length) {
    assert(
      args[0] === "profile" && args[1] === "--allow-local" && args.length <= 4,
    );
    const n = positive(args[2] ?? "128", 2000),
      budget = positive(args[3] ?? "10000", 999999999999);
    return profile(await readOffer(input), n, budget);
  }
  const { serial, prioritized, relaxed } = await demo();
  const describe = (v) =>
    v.totals.map((x) => x.toLocaleString("ko-KR") + "원").join(", ");
  return [
    "공지 한 장으로 관심 등록 6개 확인 · 모의 장바구니와 가상 시계",
    "첫 공지에서는 모두 기다렸습니다. 두 번째는 놓쳤고 한 명이 승인을 철회했습니다.",
    "세 번째 공지에 2.2초 남음 · 한 번 저장할 때마다 0.4초가 걸린다고 가정합니다.",
    `등록 순서로 확인하면 ${describe(serial)} 안내`,
    `배송 포함 상한이 예산에 맞는 상품부터 확인하면 ${describe(prioritized)} 안내`,
    `먼저 확인한 장바구니 ${prioritized.checks}개 중 ${prioritized.unavailable}개는 품절이었습니다.`,
    `6초가 남으면 두 방식 모두 ${describe(relaxed)} 안내`,
    "등록별 조회는 최대 한 번 · 같은 공지를 다시 받아도 추가 조회와 중복 안내는 없습니다.",
  ].join("\n");
}
async function cli(args, input) {
  try {
    return { status: 0, output: await main(args, input) };
  } catch {
    return {
      status: 1,
      output:
        "실습 보류 · --help로 승인 옵션, 입력 형식과 숫자 범위를 확인하세요.",
    };
  }
}
module.exports = { demo, cli };
if (require.main === module)
  cli(process.argv.slice(2), process.stdin).then(({ status, output }) => {
    if (status) console.error(output);
    else console.log(output);
    process.exitCode = status;
  });
