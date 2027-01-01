"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const set = (id, text) => {
    el(id).textContent = text;
  };
  const { cases, scores, control, discovery, runs } = JSON.parse(
    el("data").textContent,
  );
  const names = {
    steady: [
      "여유 있는 쿠폰",
      "기다려도 같은 배송 포함 총액을 확인할 수 있었습니다.",
    ],
    short: [
      "쿠폰이 3초 뒤 종료",
      "쿠폰 자체가 3초 뒤 만료됐습니다. 희망 시각에는 이미 할인을 받을 수 없었습니다.",
    ],
    openEnd: [
      "만료일을 정하지 않음",
      "공개 정보의 수명은 10초입니다. 쿠폰에 종료일이 없어서 별도의 마감을 만들지 않았습니다.",
    ],
    shortView: [
      "관측 정보만 3초 뒤 만료",
      "처음 받은 정보는 3초 뒤에 쓸 수 없지만 쿠폰은 12초 동안 유효합니다. 4초 뒤 새로 확인해도 같은 가격입니다.",
    ],
    oneSpent: [
      "한 번 남은 뒤 소진",
      "처음에는 쿠폰을 쓸 수 있었지만 희망 시각 전에 다른 사용으로 한도가 소진됐습니다.",
    ],
    oneLeft: [
      "한 번 남은 채로 유지",
      "한 번만 더 쓸 수 있다는 사실로 소진될 시각까지 알 수는 없습니다. 4초 뒤에도 같은 가격이었습니다.",
    ],
    twoSpent: [
      "두 번 남았지만 모두 소진",
      "두 번 남은 상태에서 모두 소진됐습니다. 한 번 남은 경우만 감지하면 놓치는 기회입니다.",
    ],
    heldSpent: [
      "임시 점유 중 나머지도 소진",
      "전체 두 번 중 한 번은 다른 카트가 임시로 점유했습니다. 나머지 한 번도 희망 시각 전에 소진됐습니다.",
    ],
    released: [
      "다른 카트의 임시 점유 해제",
      "처음에는 한 번만 남았지만 다른 카트가 임시 점유를 풀었습니다. 기다려도 괜찮았습니다.",
    ],
    private: [
      "사용 한도 신호 비공개",
      "매장이 남은 사용 한도 신호를 공개하지 않았습니다. 기다리는 동안 쿠폰이 소진됐습니다.",
    ],
    hiddenEnd: [
      "종료 시각 비공개",
      "매장이 쿠폰 종료 시각을 공개하지 않았습니다. 이 사례에서는 관측 정보와 쿠폰이 함께 만료됐습니다.",
    ],
    laterOnly: [
      "일찍 알리기 거부",
      "사용자가 조기 확인을 허용하지 않았습니다. 어떤 기준을 골라도 희망 시각까지 기다립니다.",
    ],
    noSignal: [
      "사용 한도 신호 사용 거부",
      "사용자가 사용 한도에 따른 조기 확인을 거절했습니다. 마감만 고려하면 이번 소진을 알 수 없습니다.",
    ],
    noSignalShort: [
      "한도 신호 거부 · 마감 임박",
      "한도 신호를 쓰지 않아도 공개된 만료 시각을 기준으로 앞당길 수 있습니다.",
    ],
    revoked: [
      "기다리는 동안 감시 철회",
      "처음 확인한 뒤 사용자가 감시를 취소했습니다. 철회 후에는 매장 확인과 표시를 중단했습니다.",
    ],
    racing: [
      "카트 확인 중 소진",
      "카트에 할인이 적용된 뒤 최종 확인 전에 한도가 소진됐습니다. 어떤 방식에서도 알리지 않았습니다.",
    ],
  };
  const methods = {
    scheduled: "희망 시각에만",
    end: "만료가 임박하면 앞당김",
    json: "만료와 사용 한도 모두 고려",
    immediate: "첫 기회에 바로",
  };
  const num = (n) => n.toLocaleString("ko-KR");
  const sel = el("case");
  for (const c of cases) sel.add(new Option(names[c.name][0], c.name));
  sel.value = "oneSpent";
  let mode = "scheduled";
  const rows = new Map(),
    buttons = new Map();
  for (const [k, title] of Object.entries(methods)) {
    const b = document.createElement("button");
    b.textContent = title;
    b.type = "button";
    b.value = k;
    b.addEventListener("click", () => {
      mode = k;
      render();
    });
    el("choices").append(b);
    buttons.set(k, b);
    const s = scores[k],
      tr = document.createElement("tr");
    const th = document.createElement("th");
    th.scope = "row";
    th.textContent = title;
    tr.append(th);
    for (const n of [s.hit, s.avoidable, s.carts]) {
      const td = document.createElement("td");
      td.textContent = n;
      tr.append(td);
    }
    el("scores").append(tr);
    rows.set(k, tr);
  }
  function render() {
    const c = cases.find((x) => x.name === sel.value),
      m = c.modes[mode],
      now = c.now[mode],
      s = scores[mode],
      stopped = !now && !c.later;
    for (const [k, b] of buttons) {
      b.setAttribute("aria-pressed", String(k === mode));
      rows.get(k).classList.toggle("chosen", k === mode);
    }
    set("view", c.view + "초");
    set("expiry", c.expiry === null ? "알 수 없음" : c.expiry + "초 뒤");
    set("last", c.last === null ? "비공개" : c.last ? "예" : "아니요");
    el("t0").classList.toggle("active", now);
    el("t1").classList.toggle("active", !now && !stopped);
    el("notice").classList.toggle("hit", m.visible >= 500);
    set(
      "result",
      m.total
        ? (now ? "지금" : "4초 뒤") + " · " + num(m.total) + "원"
        : stopped
          ? "감시 종료"
          : "알림 미표시",
    );
    set(
      "record",
      m.visible
        ? "배송 포함 · 연속 " + num(m.visible) + "ms 표시"
        : stopped
          ? "희망 시각 전에 동의 철회"
          : m.cart
            ? "카트 확인 뒤 공개 조건이 바뀜"
            : "희망 시각에 쿠폰을 쓸 수 없음",
    );
    set("why", names[c.name][1]);
    set(
      "summary",
      methods[mode] +
        "　·　" +
        s.hit +
        "/" +
        (s.hit + s.missed) +
        "건 표시, " +
        s.early +
        "건은 일찍 표시",
    );
  }
  sel.addEventListener("change", render);
  render();
  function compare() {
    const model = el("model").value,
      locale = el("locale").value,
      wording = el("wording").value,
      arms = discovery.models[model][locale],
      result = arms[wording],
      example = locale === "all" ? "ko" : locale;
    for (const [id, score] of [
      ["original", arms.current],
      ["hits", result],
    ]) {
      const bar = el(id + "-bar");
      bar.max = score.target;
      bar.value = score.hits;
      set(id, score.hits + "/" + score.target);
    }
    set("false", result.false + "/" + result.other + "건");
    set(
      "retrieval",
      "모델과 별개로 글자와 단어가 겹치는 순서로 두 후보만 남기면 두 순서 모두 쿠폰 도구가 포함된 요청은 " +
        result.shortlist +
        "/" +
        result.target +
        "건입니다.",
    );
    set(
      "protocol",
      model === "panel"
        ? "Codex는 조건과 순서별로 별도 대화에서 48문장을 한 번에 읽었습니다. 요청 작성에도 같은 계열 모델이 참여했습니다."
        : "로컬 모델은 한 번에 한 요청만 읽었습니다. 네 도구를 모두 보여 주고 선택만 기록했습니다.",
    );
    set(
      "description-label",
      locale === "all"
        ? "한국어 요청에 표시한 설명"
        : "이 요청 언어에 표시한 설명",
    );
    el("description").lang = ["current", "specific"].includes(wording)
      ? "en"
      : example;
    set("description", discovery.descriptions[example][wording]);
  }
  for (const key of ["model", "locale", "wording"])
    el(key).addEventListener("change", compare);
  compare();
  const needs = {
    end: ["만료 시각", "만료 시각을 활용해도 되는지 확인하세요."],
    global: [
      "매장 전체",
      "전체 한도를 근거로 확인 시각을 앞당겨도 되는지 물어보세요.",
    ],
    personal: ["개인 한도", "개인별 잔여 횟수는 이 도구로 확인할 수 없습니다."],
    uncertain: [
      "범위 불명",
      "매장 전체에서 한 번인가요, 내 계정에서 한 번인가요?",
    ],
    reminder: ["고정 시각", "매장 조회 없이 지정 시각 알람을 검토하세요."],
    delivery: ["배송", "이 요청은 주문 배송에 관한 것입니다."],
    price: ["정가", "정가를 조회하는 도구가 필요합니다."],
    none: ["조회 불필요", "도구를 사용하지 않습니다."],
  };
  const tools = {
    price: "정가",
    delivery: "배송",
    reminder: "고정 알람",
    none: "선택 안 함",
    timing: "쿠폰 시점",
  };
  const query = el("scope-query");
  for (const item of discovery.questions)
    query.add(new Option(item.id + " · " + needs[item.need][0], item.id));
  query.value = "S03";
  set("scope-card", discovery.contract);
  function inspect() {
    const answers = discovery.choices[el("scope-model").value];
    const pair = (row) => answers[row.id][el("scope-mode").value];
    const row = discovery.questions.find((r) => r.id === query.value);
    const { normal, reverse } = pair(row);
    set("scope-quote", "“" + row.text + "”");
    set(
      "scope-choices",
      "기본 순서 · " + tools[normal] + "　역순 · " + tools[reverse],
    );
    set("scope-next", needs[row.need][1]);
    let right = 0,
      wrong = 0,
      unresolved = 0;
    for (const r of discovery.questions) {
      const match = Object.values(pair(r)).filter((k) => k === "timing").length;
      if (["end", "global"].includes(r.need)) right += Number(match === 2);
      else if (match) {
        wrong++;
        if (["personal", "uncertain"].includes(r.need)) unresolved++;
      }
    }
    set(
      "scope-score",
      "두 순서 모두 적중 " +
        right +
        "/8건 · 다른 요청에서 한 번 이상 오선택 " +
        wrong +
        "/16건 · 그중 개인 한도 또는 범위 불명 " +
        unresolved +
        "건",
    );
  }
  for (const key of ["scope-query", "scope-mode", "scope-model"])
    el(key).addEventListener("change", inspect);
  inspect();
  function resume() {
    const [action, reason] = {
      end: ["희망 시각까지 대기", "앞당길 근거가 될 만료 시각이 없습니다."],
      global: [
        "지금 카트 확인",
        "매장 전체에 한 번 남았고 조기 확인을 허용했습니다.",
      ],
      unsure: [
        "조회 보류",
        "개인 잔여 횟수는 알 수 없습니다. 먼저 어떤 한도인지 확인합니다.",
      ],
      revoked: [
        "감시 중지",
        "철회한 감시를 위해 매장에 조회를 요청하지 않습니다.",
      ],
    }[el("purpose").value];
    set("action", action);
    set("reason", reason);
  }
  el("purpose").addEventListener("change", resume);
  resume();
  function group() {
    const kind = el("group").value,
      first = runs[0];
    set(
      "count",
      "공개 조회 " +
        first[kind].reads +
        "회 · 지금 " +
        first.now +
        "건 · 대기 " +
        first.later +
        "건",
    );
    set(
      "elapsed",
      "두 임시 매장의 처리 시간 " +
        runs
          .map((r) => (r[kind].elapsedMs / 1000).toFixed(3) + "초")
          .join(" / "),
    );
  }
  el("group").addEventListener("change", group);
  group();
  set(
    "release",
    "두 매장 모두 첫 응답의 유효 시간이 " +
      Math.min(...runs.map((r) => r.change.left)) +
      "초 남았을 때 임시 점유가 풀린 것을 확인했습니다. 이전 응답대로라면 지금 확인하지만 새로 조회한 결과에 따르면 기다립니다. 나중에 들어온 감시에는 새 관측이 필요합니다.",
  );
  set(
    "formats",
    "관측 기한을 마감으로 사용하면 " +
      scores.ttl.hit +
      "건을 표시했고 그중 " +
      scores.ttl.avoidable +
      "건은 기다려도 됐습니다. 만료와 한도 신호를 함께 제공하면 HTML은 " +
      scores.html.hit +
      "건, JSON은 " +
      scores.json.hit +
      "건을 표시했습니다.",
  );
  set(
    "race",
    "비회원 카트 " +
      control.matched +
      "개가 같은 할인 총액을 확인했지만, 매장에서 따로 임시 점유를 " +
      control.attempted +
      "번 시도했을 때 " +
      control.held +
      "번만 성공했습니다.",
  );
  const a = el("download");
  a.href = URL.createObjectURL(
    new Blob([Uint8Array.from(atob(a.dataset.zip), (x) => x.charCodeAt(0))], {
      type: "application/zip",
    }),
  );
})();
