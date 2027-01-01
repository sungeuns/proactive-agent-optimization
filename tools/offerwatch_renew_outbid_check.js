/* Local evidence only. Never mutate the store or export a feed automatically. */
"use strict";
const OutbidCheck = (() => {
  const engine =
    typeof module === "object" && module.exports
      ? require("./offerwatch_renew_outbid.js")
      : Outbid;
  const strategy =
    typeof module === "object" && module.exports
      ? require("./offerwatch_renew_outbid_choice.js")
      : OutbidChoice;
  function need(ok, why = "값과 단위를 확인하세요.") {
    if (!ok) throw new TypeError(why);
  }
  const integer = (x) => Number.isSafeInteger(x) && x >= 0 && x <= 1e9;
  function inspect(scope, micros, settings, carts) {
    need(scope === "national" || scope === "postcodes");
    need(
      typeof micros === "string" && /^(0|[1-9]\d{0,15})$/.test(micros),
      "amountMicros에 쉼표 없는 정수를 입력하세요.",
    );
    const raw = BigInt(micros);
    need(
      raw % 1000000n === 0n && raw <= 1000000000000000n,
      "원 단위로 정확히 나눌 수 없습니다. 1원은 1,000,000 micros입니다.",
    );
    const amount = Number(raw / 1000000n);
    for (const arr of [settings, carts])
      need(
        Array.isArray(arr) &&
          arr.length === 2 &&
          integer(arr[0]) &&
          integer(arr[1]),
      );
    need(
      scope !== "national" || settings[0] === settings[1],
      "전국 정액은 두 지역 설정이 같아야 합니다.",
    );
    const matches = carts.map((x) => x === amount),
      checked = settings.every((v, i) => v === carts[i]);
    const status = !checked
      ? "conflict"
      : scope === "postcodes"
        ? "zone"
        : !matches.every(Boolean)
          ? "amount"
          : "sample";
    const proposed = checked
      ? settings.slice(0, scope === "national" ? 1 : 2).map((value, i) => ({
          "@type": "OfferShippingDetails",
          shippingDestination: [
            {
              "@type": "DefinedRegion",
              addressCountry: "KR",
              ...(scope === "national"
                ? {}
                : { postalCode: [["04524", "63122"][i]] }),
            },
          ],
          shippingRate: { "@type": "MonetaryAmount", currency: "KRW", value },
        }))
      : null;
    return { status, amount, matches, proposed };
  }
  function evaluate(open, items, observed, verified) {
    need(
      Array.isArray(verified) &&
        verified.length === 2 &&
        verified.every(integer),
    );
    const actual = items.map((p, i) => p + verified[i]);
    need(integer(actual[0]) && integer(actual[1]));
    const baseline = engine.choose(open, items, [null, null]);
    const choices = [
      engine.choose(open, items, [0, 0]),
      baseline,
      engine.choose(open, items, observed),
      strategy.choose(open, items, observed),
      engine.choose(open, items, verified),
    ];
    const best = Math.min(...actual);
    return {
      goal: baseline.goal,
      best,
      actual,
      paths: choices.map(({ pick, goal, projected }) => ({
        pick,
        expected: projected[pick],
        confirmed: actual[pick],
        eligible: actual[pick] < goal,
        missed: best < goal && actual[pick] >= goal,
        extra: actual[pick] - best,
      })),
    };
  }
  // An illustrative plan for a fixed public roster. Both revision counters
  // are local to their own merchant. Missing histories never certify savings.
  function plan(open, items, registered, current, lastChange) {
    const { goal } = engine.choose(open, items, [null, null]);
    for (const v of [registered, current, lastChange]) {
      need(Array.isArray(v) && v.length === 2);
      for (const x of v) need(Number.isSafeInteger(x) && x >= 0 && x <= 1e15);
    }
    const candidates = [];
    for (let j = 0; j < 2; j++) {
      need(current[j] > registered[j] && lastChange[j] <= current[j]);
      const changed = lastChange[j] > registered[j];
      const floor = items[j] + (changed ? 0 : open[j].shipping);
      if (floor < goal) candidates.push({ index: j, changed, floor });
    }
    candidates.sort(
      (a, b) => a.changed - b.changed || a.floor - b.floor || a.index - b.index,
    );
    const unclear =
      candidates.length === 2 && candidates.every((x) => x.changed);
    return {
      goal,
      pick: candidates.length ? "AB"[candidates[0].index] : "none",
      status: !candidates.length
        ? "shadowSkip"
        : unclear
          ? "ambiguous"
          : candidates[0].changed
            ? "unknownFee"
            : "stableFee",
    };
  }
  return { inspect, evaluate, plan };
})();
if (typeof module === "object" && module.exports) module.exports = OutbidCheck;
