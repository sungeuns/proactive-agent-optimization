// SPDX-License-Identifier: Apache-2.0
"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const cases = window.OfferWatchCases;
  const query = new URLSearchParams(location.search);
  let en = query.get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const labels = [...document.querySelectorAll("[data-en]")].map((n) => [
    n,
    n.textContent.trim(),
    n.dataset.en,
  ]);
  const titles = {
    eligible: ["한도에 맞는 할인", "Eligible price"],
    revoked: ["동의 철회", "Revoked"],
    "sold-out": ["재고 소진", "Out of stock"],
    "over-budget": ["한도 초과", "Above budget"],
    expired: ["견적 만료", "Expired quote"],
    behind: ["이전 가격", "Stale quote"],
    duplicate: ["처리한 변경 번호", "Seen revision"],
    newer: ["더 최신인 견적", "Newer quote"],
    "wrong-scope": ["다른 상품", "Wrong SKU"],
    announced: ["더 높은 변경 번호 수신", "Higher revision announced"],
    "replayed-id": ["같은 이벤트 재수신", "Replayed event"],
    completed: ["이미 사용한 승인", "Already completed"],
    "grant-expired": ["승인 만료", "Expired grant"],
    "newer-withdrawn": ["할인 종료", "Withdrawn discount"],
    "age-299": ["299초 경과", "299 seconds old"],
    "age-300": ["300초 경과", "300 seconds old"],
    future: ["미래 시각", "Future timestamp"],
    "another-merchant": ["다른 매장 연동", "Another bound merchant"],
    "wrong-merchant": ["매장 불일치", "Wrong merchant"],
    "invalid-date": ["잘못된 날짜", "Invalid date"],
    "price-in-hint": ["변경 신호에 가격 포함", "Price in hint"],
    "dot-id": ["점으로 된 ID", "Dot identifier"],
    currency: ["다른 통화", "Wrong currency"],
    "unknown-total": ["총액 불명", "Missing total"],
    "invalid-watch": ["승인 정보 오류", "Malformed watch"],
    "extra-field": ["추가 필드", "Extra field"],
    "no-current-quote": ["견적 없음", "Missing quote"],
    "stale-and-revoked": ["지난 신호와 철회", "Stale and revoked"],
    "confirmed-revision": ["최신 변경 확인", "Revision confirmed"],
    "disallowed-watch-data": [
      "공개 신호 내 개인 정보",
      "Private field in hint",
    ],
  };
  const reasons = {
    eligible: [
      "총액이 한도 이내이고 재고와 동의가 유효합니다. 알림 후보입니다.",
      "Within budget and in stock with active permission. Eligible for a final check.",
    ],
    revoked: [
      "사용자가 동의를 철회했습니다. 알리지 않습니다.",
      "The user revoked consent. Do not notify.",
    ],
    "sold-out": [
      "재고가 없어 알리지 않습니다.",
      "No stock is available. Do not notify.",
    ],
    "over-budget": [
      "배송 포함 총액이 한도를 넘었습니다.",
      "The delivered total exceeds the private ceiling.",
    ],
    expired: [
      "현재 시각이 견적 만료 시각에 도달했습니다.",
      "The quote has reached its exclusive expiry.",
    ],
    behind: [
      "견적이 받은 변경 번호보다 오래됐습니다. 기록을 확정하지 말고 다시 조회하세요.",
      "The quote trails a known revision. Retry the read without committing this observation.",
    ],
    duplicate: [
      "이미 처리한 신호 또는 변경 번호입니다.",
      "The event or revision was already processed.",
    ],
    completed: [
      "이미 사용한 1회 알림입니다.",
      "The one-time watch has already been used.",
    ],
    "grant-expired": [
      "알림을 허용한 시간이 지났습니다.",
      "The grant has expired.",
    ],
    scope: [
      "매장 또는 상품 옵션이 승인과 다릅니다.",
      "The merchant or SKU differs from the grant.",
    ],
    time: [
      "신호가 미래 시각이거나 300초 이상 지났습니다.",
      "The hint is from the future or at least 300 seconds old.",
    ],
    json: [
      "JSON 문법, 중복 키, 정수 표기, 크기와 깊이를 확인하세요.",
      "Check JSON syntax, duplicate keys, integer spelling, size and nesting.",
    ],
    packet: [
      "hint, quote, watch, now만 필요합니다. 시각은 Unix 초입니다.",
      "Supply exactly hint, quote, watch and now. Use Unix seconds for now.",
    ],
    quote: [
      "필수 비용을 포함한 원화 총액, 재고, 버전과 만료 형식을 확인하세요.",
      "Check the quote fields, delivered KRW total, stock, revision and expiry.",
    ],
    hint: [
      "변경 신호의 필드, 식별자와 UTC 시각을 확인하세요.",
      "Check the hint fields, identifiers and UTC timestamp.",
    ],
    watch: [
      "기기 내 승인 정보의 값과 형식을 확인하세요.",
      "Check the fields and types in the private watch.",
    ],
  };
  const pretty = (data) => JSON.stringify(data, null, 2);
  const selected = () => cases.find((c) => c.id === $("case").value);
  const matches = (a, b) => a.decision === b.decision && a.reason === b.reason;
  let view = "packet";
  const drafts = new Map();
  const modes = document.querySelectorAll("[data-view]");
  function evaluate() {
    const value = $("packet").value;
    const verdict =
      view === "packet"
        ? window.OfferWatch.check(value)
        : window.OfferWatch.validate(value, view);
    $("decision").textContent = verdict.decision;
    $("reason").textContent = verdict.reason;
    $("meaning").textContent =
      verdict.decision === "valid"
        ? t(
            "메시지 형식이 유효합니다. 출처, 시각의 유효성과 알림 조건은 확인하지 않았습니다.",
            "Valid message shape. Source, freshness and eligibility are unchecked.",
          )
        : t(...reasons[verdict.reason]);
    if (view !== "packet") {
      $("comparison").textContent = t(
        "단일 메시지 형식 검사",
        "Single message format check",
      );
      return;
    }
    const sample = selected();
    $("comparison").textContent =
      $("packet").value === pretty(sample.packet)
        ? matches(verdict, sample.expected)
          ? t("예제의 기댓값과 일치", "Matches this example")
          : t("예제의 기댓값과 다름", "Example mismatch")
        : t("직접 수정한 입력", "Edited input");
  }
  function reset() {
    const { packet } = selected();
    $("packet").value =
      drafts.get(view) ??
      pretty(view === "packet" ? packet : packet[view]) ??
      "";
    $("packet").scrollTop = 0;
    evaluate();
  }
  function remember() {
    if (!/^https?:$/.test(location.protocol)) return;
    const url = new URL(location.href);
    url.search = "";
    url.searchParams.set("lang", en ? "en" : "ko");
    url.searchParams.set("case", $("case").value);
    history.replaceState(null, "", url);
  }
  function run() {
    const errors = cases.filter(
      (c) =>
        !matches(window.OfferWatch.check(JSON.stringify(c.packet)), c.expected),
    );
    $("tally").textContent =
      cases.length -
      errors.length +
      "/" +
      cases.length +
      " " +
      (errors.length
        ? errors.map((c) => c.id).join(", ")
        : t("일치", "matched"));
  }
  function locale() {
    document.documentElement.lang = en ? "en" : "ko";
    labels.forEach(([e, ko, eng]) => (e.textContent = t(ko, eng)));
    $("language").textContent = t("English", "한국어");
    $("language").lang = t("en", "ko");
    for (const option of $("case").options)
      option.textContent = t(...titles[option.value]);
    $("home").href =
      "https://sungeuns.github.io/proactive-agent-optimization/?lang=" +
      (en ? "en" : "ko");
    if ($("tally").textContent) run();
    evaluate();
  }
  const first = cases[0].packet;
  $("hintBody").textContent = pretty(first.hint);
  $("quoteBody").textContent = pretty(first.quote);
  for (const c of cases)
    $("case").add(new Option(c.id, c.id, false, c.id === query.get("case")));
  $("case").onchange = () => {
    drafts.clear();
    reset();
    remember();
  };
  for (const button of modes) {
    button.onclick = () => {
      drafts.set(view, $("packet").value);
      view = button.dataset.view;
      for (const b of modes)
        b.setAttribute("aria-pressed", String(b === button));
      reset();
    };
  }
  $("restore").onclick = () => {
    drafts.delete(view);
    reset();
  };
  $("packet").oninput = evaluate;
  $("runSuite").onclick = run;
  $("language").onclick = () => {
    en = !en;
    locale();
    remember();
  };
  for (const b of document.querySelectorAll("[data-copy]")) {
    const source = $(b.dataset.copy);
    const initial = b.textContent.trim();
    let timer;
    b.onclick = async () => {
      clearTimeout(timer);
      try {
        await navigator.clipboard.writeText(source.textContent);
        b.textContent = t("복사됨", "Copied");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(source);
        getSelection().removeAllRanges();
        getSelection().addRange(range);
        b.textContent = t("선택됨", "Selected");
      }
      timer = setTimeout(
        () => (b.textContent = t(initial, b.dataset.en)),
        1800,
      );
    };
  }
  reset();
  locale();
})();
