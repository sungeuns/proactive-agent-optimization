"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const labels = [...document.querySelectorAll("[data-en]")].map((node) => [
    node,
    node.textContent,
  ]);
  let en = new URLSearchParams(location.search).get("lang") === "en";
  const t = (ko, english) => (en ? english : ko);
  const number = (v) => v.toLocaleString("en-US");
  const won = (v) => "₩" + number(v);
  const seconds = (v) => (v / 1000).toFixed(2) + t("초", "s");
  const budget = () => {
    const s = $("budget").value.trim();
    if (!/^(?:[0-9]{1,6}|[0-9]{1,3},[0-9]{3})$/.test(s)) return null;
    const value = Number(s.replace(",", ""));
    return value > 0 && value < 125000 ? value : null;
  };
  const watched = {
    id: 10,
    sku: "CL-01",
    price: 120000,
    available: true,
    active: false,
    at: 0,
  };
  const total = (item) => item.price + 5000;
  function offers() {
    const sale = (at, id, sku, price, enabled = true) => ({
      at,
      id,
      sku,
      price,
      active: enabled,
      available: true,
    });
    return [
      sale(1000, 11, "CL-02", 82000, $("other").checked),
      sale(
        2000,
        10,
        $("swap").checked ? "CL-X" : "CL-01",
        95001,
        $("early").checked,
      ),
      sale(3000, 10, "CL-01", Number($("price").value)),
    ];
  }
  function current(events, at) {
    let item = watched;
    for (const event of events) {
      if (event.id === watched.id && event.active && event.at <= at)
        item = event;
    }
    return $("cancel").checked && at >= 3200 ? watched : item;
  }
  function verdict(item, cap) {
    if (item.sku !== watched.sku) return "sku";
    if (!item.active || !item.available) return "inactive";
    return total(item) <= cap ? "alert" : "over";
  }
  function evaluate(events, cap, clock) {
    const filters = [
      () => true,
      (e) => e.id === watched.id,
      (e) => e.id === watched.id && verdict(e, cap) === "alert",
    ];
    return filters.map((match) => {
      if (cap === null) return { state: "invalid" };
      const pick = events.find(
        (e) => e.active && e.available && e.at <= clock && match(e),
      );
      if (!pick && clock < 4000) return { state: "waiting" };
      const at = pick ? pick.at + 250 : 4000;
      if (clock < at) return { pick, state: "checking" };
      const item = current(events, at);
      return { pick, at, item, state: verdict(item, cap) };
    });
  }

  function element(tag, cls, text) {
    const node = document.createElement(tag);
    node.className = cls;
    node.textContent = text;
    return node;
  }
  function render(clock = 4000) {
    const cap = budget(),
      events = offers();
    const playing = clock < 4000;
    $("budget").setAttribute("aria-invalid", String(cap === null));
    $("less").disabled = cap === null || cap === 1;
    $("more").disabled = cap === null || cap === 124999;
    $("play").disabled = cap === null;
    $("play").setAttribute("aria-pressed", String(playing));
    $("play").querySelector("span").textContent = playing
      ? t("결과 보기", "Finish")
      : t("재생하기", "Replay");
    $("swap").disabled = !$("early").checked;
    $("offers").replaceChildren(
      ...events.map((e, i) => {
        const tile = element("li", "offer", "");
        tile.dataset.stage =
          clock < e.at ? "later" : !e.active ? "off" : "seen";
        const cancelled = i === 2 && $("cancel").checked && clock >= 3200;
        tile.append(
          element("span", "time", "+" + seconds(e.at)),
          element("b", "sku", e.sku),
          element(
            "strong",
            "total",
            e.active ? won(total(e)) : t("행사 없음", "No offer"),
          ),
          element("span", "note", note(e, cancelled, cap)),
        );
        return tile;
      }),
    );
    const results = evaluate(events, cap, clock);
    const names = [
      t("첫 할인", "First sale"),
      t("상품 ID 일치", "Same ID"),
      t("ID · 코드 · 한도 일치", "ID, SKU & budget"),
    ];
    const tags = {
      invalid: t("한도 입력", "Set budget"),

      waiting: t("대기 중", "Waiting"),
      checking: t("확인 중", "Checking"),
      inactive: t("할인 없음", "No sale"),
      sku: t("코드 불일치", "Wrong SKU"),
      over: t("한도 초과", "Over budget"),
      alert: t("알림 가능", "Alert eligible"),
    };
    $("decisions").replaceChildren(
      ...results.map(({ pick, state, at, item }, i) => {
        const row = element("li", "decision", "");
        row.dataset.state = state;
        row.dataset.trigger = pick ? String(pick.at) : item ? "timeout" : "";
        const reason = element("div", "reason", "");
        reason.append(element("strong", "", names[i]));
        const signal = pick
          ? "+" + seconds(pick.at) + " " + pick.sku
          : t("대기 종료", "Timeout");
        const trace = item
          ? signal +
            " → " +
            seconds(at) +
            " " +
            item.sku +
            " " +
            won(total(item))
          : pick
            ? signal + " → " + t("재확인 중", "Checking")
            : "—";
        reason.append(element("span", "trace", trace));
        row.append(
          element("span", "index", "0" + (i + 1)),
          reason,
          element("span", "status", tags[state]),
        );
        return row;
      }),
    );
    $("insight").textContent = insight(results, cap, playing);
  }
  function note(item, cancelled, cap) {
    if (!item.active) return "—";
    if (cancelled) return t("3.20초에 취소", "Off at 3.20s");
    if (item.id !== watched.id) return t("다른 상품", "Other item");
    if (item.sku !== watched.sku) return t("다른 코드", "Wrong SKU");
    if (cap === null) return "—";
    const over = total(item) - cap;
    return over > 0
      ? won(over) + t(" 초과", " over")
      : t("한도 이내", "In budget");
  }
  function insight(results, cap, playing) {
    if (cap === null)
      return t(
        "한도를 1~124,999원 사이의 정수로 입력하세요.",
        "Enter a whole budget from ₩1 to ₩124,999.",
      );
    if (playing)
      return t(
        "각 비서가 고른 신호를 따라가 보세요.",
        "Follow the signal each agent chooses.",
      );
    const last = results[2];
    if (!last.pick)
      return t(
        "세 번째 비서는 맞는 신호가 없어 4초에 한 번 확인했습니다. 이때도 조건이 맞지 않아 알림을 보내지 않습니다.",
        "With no matching signal, the third agent checked at 4s. The offer still did not qualify.",
      );
    if (last.state === "inactive")
      return t(
        "신호를 받은 뒤 할인이 취소됐습니다. 세 번째 비서는 정상가로 돌아온 것을 확인하고 알림을 보류합니다.",
        "The offer was cancelled after the signal. The third agent sees the regular price and stays silent.",
      );
    const success = results.filter((r) => r.state === "alert").length;
    if (success === 3)
      return t(
        "세 방식 모두 같은 기회를 잡았습니다. CL-02의 할인을 먼저 열어 보세요.",
        "All three caught the same offer. Try an earlier sale on CL-02.",
      );
    return t(
      "세 방식 중 " +
        success +
        "개가 알림 조건을 충족했습니다. 세 번째 비서는 " +
        won(total(last.item)) +
        " 행사까지 기다렸습니다.",
      success +
        " of 3 agents confirmed an eligible offer. The third waited for " +
        won(total(last.item)) +
        ".",
    );
  }
  let timers = [];
  function stop() {
    timers.forEach(clearTimeout);
    timers = [];
    render();
  }
  function language() {
    document.documentElement.lang = en ? "en" : "ko";
    document.title =
      t("마지막 가격 확인 한 번", "One price check left") + " — OfferWatch";
    labels.forEach(([node, ko]) => (node.textContent = t(ko, node.dataset.en)));
    $("language").textContent = t("EN", "KO");
    $("language").lang = t("en", "ko");
    $("language").setAttribute("aria-label", t("English", "한국어"));
    $("less").setAttribute(
      "aria-label",
      t("한도 1원 줄이기", "Decrease budget by one won"),
    );
    $("more").setAttribute(
      "aria-label",
      t("한도 1원 늘리기", "Increase budget by one won"),
    );
    $("home").href = "index.html" + (en ? "?lang=en" : "");
    $("lab").href = $("home").href + "#evidence";
    stop();
  }
  let copyTimer;
  $("copy").onclick = async () => {
    const code = $("command");
    const label = $("copy").querySelector("span");
    try {
      await navigator.clipboard.writeText(code.textContent);
      label.textContent = t("복사했습니다", "Copied");
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      label.textContent = t(
        "선택한 명령어를 복사하세요",
        "Copy the selected command",
      );
    }
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => {
      label.textContent = t("명령어 복사", "Copy command");
    }, 4000);
  };
  $("play").onclick = () => {
    if (timers.length || budget() === null) return stop();
    render(0);
    timers = [1000, 1250, 2000, 2250, 3000, 3200, 3250, 4000].map((ms) =>
      setTimeout(() => {
        if (ms === 4000) timers = [];
        render(ms);
      }, ms),
    );
  };
  $("language").onclick = () => {
    en = !en;
    language();
  };
  $("budget").onfocus = (e) => e.target.select();
  $("budget").onblur = (e) => {
    if (budget() !== null) e.target.value = number(budget());
  };
  for (const node of document.querySelectorAll("input,select"))
    node.oninput = stop;
  for (const [id, step] of [
    ["less", -1],
    ["more", 1],
  ]) {
    $(id).onclick = () => {
      $("budget").value = number(budget() + step);
      stop();
    };
  }
  $("reset").onclick = () => {
    $("budget").value = $("budget").defaultValue;
    for (const box of document.querySelectorAll('input[type="checkbox"]'))
      box.checked = box.defaultChecked;
    $("price").selectedIndex = 1;
    stop();
  };
  language();
})();
