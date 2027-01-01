"use strict";
(() => {
  const $ = (id) => document.getElementById(id),
    root = document.documentElement;
  const demo = root.dataset.mode === "demo",
    tape = demo ? JSON.parse(decodeURIComponent(root.dataset.receipts)) : null;
  const fields = ["store", "edition", "item", "price", "total"];
  const amount = (p) => Number(p).toLocaleString("ko-KR") + "원";
  let link = null,
    count = 0,
    timer = null,
    last = -1;
  const set = (id, value) => {
    $(id).textContent = value;
  };
  function log(text) {
    const ol = $("events");
    if (!ol.querySelector("time")) ol.replaceChildren();
    const li = document.createElement("li"),
      t = document.createElement("time");
    t.textContent = new Date().toTimeString().slice(0, 8);
    li.append(t, document.createTextNode(text));
    ol.prepend(li);
    while (ol.children.length > 4) ol.lastElementChild.remove();
  }
  function status(label, active = false) {
    set("badge", label);
    $("badge").classList.toggle("on", active);
  }
  function show(title, detail, sum = "") {
    clearInterval(timer);
    timer = null;
    set("time", "");
    set("outcome", title);
    set("detail", detail);
    set("sum", sum);
  }
  function close() {
    if (link) link.close();
    link = null;
    for (const id of fields) $(id).disabled = false;
    set("connect", "다시 연결");
  }
  function disconnect() {
    close();
    status("연결 끊김");
    show("잠시 멈췄습니다", "다시 연결하면 현재 할인 목록부터 확인합니다.");
    log("연결을 끊었습니다.");
  }
  function reset() {
    close();
    last = -1;
    count = 0;
    $("watch").reset();
    $("events").replaceChildren();
    const li = document.createElement("li");
    li.textContent = "받은 공지가 없습니다.";
    $("events").append(li);
    set("count", "공지 0건");
    set("connect", "연결 시작");
    status("연결 전");
    show("조건을 확인해 주세요", "연결을 시작하면 현재 할인 후보를 확인합니다.");
    if (demo) {
      set("mode", "실습 · 매장 기록 재생");
      $("scope").hidden = true;
      ["shop", "winter", "A0", "97000", "100000"].forEach((v, i) => ($(fields[i]).value = v));
      set(
        "intro",
        "임시 매장의 배송비와 재고를 약 4초마다 바꿉니다. 같은 상품 가격에서도 결제액이 달라집니다.",
      );
      set("guide", "직접 실험하기");
      set(
        "hint",
        "A0의 상품가는 97,000원입니다. 연결을 끊고 5초 뒤에 다시 연결해 배송비가 달라졌는지 비교해 보세요. A3는 중간에 품절됩니다. 예시는 일곱 회차를 반복합니다.",
      );
    }
  }
  function start() {
    const [store, edition, item, price, total] = fields.map((k) => $(k).value.trim());
    const scope = Frontier.context({ store, country: "KR", currency: "KRW", edition });
    Frontier.validateRows([[item, price, price]]);
    if (!/^[1-9]\d{0,11}$/.test(total) || (demo && (!/^A[0-4]$/.test(item) || +price >= 110000)))
      throw Error();
    const handle = (link = new EventSource("/offers"));
    for (const id of fields) $(id).disabled = true;
    last = -1;
    status("연결 중");
    set("connect", "연결 끊기");
    show("매장에 연결하고 있습니다", "조건은 기기에서 직접 비교합니다.");
    handle.onopen = () => {
      if (link !== handle) return;
      status("연결됨", true);
      show(
        "할인 소식을 기다립니다",
        "연결 중에는 상품가나 총액이 내려가거나 재입고되면 다시 확인합니다.",
      );
      log("매장에서 현재 할인 목록 확인을 시작했습니다.");
    };
    handle.onerror = () => {
      if (link !== handle) return;
      if (handle.readyState === EventSource.CLOSED) {
        disconnect();
        return;
      }
      status("재연결 중");
      show("연결이 끊겼습니다", "브라우저가 다시 연결을 시도합니다.");
      log("연결이 끊겨 재시도합니다.");
    };
    handle.addEventListener("stop", () => {
      if (link !== handle) return;
      close();
      status("종료");
      show("매장이 발행을 중지했습니다", "새로 승인한 뒤 연결하세요.");
      log("매장 발행 중지");
    });
    handle.onmessage = (e) => {
      if (link !== handle) return;
      try {
        if (e.data.length > 16384) throw Error();
        const [, , , step, observedAt, validUntil, depth] = JSON.parse(e.data);
        const { rows } = Frontier.readMeter(e.data, {
          scope,
          registeredStep: 0,
          step,
          observedAt,
          validUntil,
          depth,
          approved: true,
        });
        const now = Date.now();
        if (
          now < observedAt ||
          now >= validUntil ||
          validUntil - observedAt > 86400000 ||
          step <= last
        )
          return;
        last = step;
        set("count", "공지 " + ++count + "건");
        const row = rows.find((x) => x[0] === item);
        const hit = row && +row[1] <= +price && +row[2] <= +total;
        let result;
        if (!row) {
          result = "다른 상품 소식";
          show("다음 소식을 기다립니다", "이번 공지에 선택한 상품이 없습니다.");
        } else {
          const [, p, t] = row;
          const explanation = item + " · 상품가 " + amount(p) + " + 배송비 " + amount(+t - +p);
          if (!hit) result = "한도 초과";
          else if (!demo) result = "확인할 후보";
          else {
            const cart = tape[((step - 1) % (tape.length - 1)) + 1][item];
            if (!cart || cart[0] !== +p || cart[1] !== +t) throw Error();
            result = "예시 카트와 일치";
          }
          show(
            !hit
              ? "금액이 한도를 넘습니다"
              : demo
                ? "예시 카트와 일치합니다"
                : "조건에 맞는 후보입니다",
            explanation,
            amount(t),
          );
          const update = () => {
            const left = validUntil - Date.now();
            if (left <= 0) {
              show("확인 시간이 끝났습니다", "이전 금액은 지웠습니다. 다음 공지를 기다립니다.");
              return;
            }
            set(
              "time",
              "이 후보의 남은 시간 " + Math.ceil(left / 1000).toLocaleString("ko-KR") + "초",
            );
          };
          timer = setInterval(update, 100);
          update();
        }
        log(step + "회차 · 상품 " + rows.length + "개 · " + result);
      } catch {
        close();
        status("확인 필요");
        show("공지를 확인할 수 없습니다", "매장 코드, 등록판과 상품 정보를 확인하세요.");
      }
    };
  }
  $("watch").addEventListener("submit", (event) => {
    event.preventDefault();
    if (link) return disconnect();
    try {
      start();
    } catch {
      close();
      status("입력 확인");
      show(
        "입력값을 확인하세요",
        demo
          ? "A0부터 A4까지 선택할 수 있습니다. 단품 한도는 등록가 11만 원 미만이어야 합니다."
          : "정확한 매장과 상품 코드, 두 금액을 확인하세요.",
      );
    }
  });
  $("clear").addEventListener("click", reset);
  window.addEventListener("pagehide", reset);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && link) disconnect();
  });
  reset();
})();
