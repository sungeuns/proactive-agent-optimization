"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const hash = location.hash;
  if (hash && /^#[\w-]+$/.test(hash) && !$(hash.slice(1))) {
    const url = new URL("lab.html", location.href);
    url.search = location.search;
    url.hash = hash;
    location.replace(url.href);
    return;
  }
  const root =
    "https://github.com/sungeuns/proactive-agent-optimization/blob/main/research/catch-renew-";
  const dict = Array.from(document.querySelectorAll("[data-en]"), (e) => [
    e,
    e.textContent,
    e.dataset.en,
  ]);
  const input = new URLSearchParams(location.search).get("lang");
  let en = input === "en",
    topic = "flash",
    frame = null,
    reset = null;
  const t = (ko, english) => (en ? english : ko);
  const cases = {
    scheduled: [100000, 818, 2797],
    lower: [99000, 499, 2802],
    fee: [100001],
    sold: [100000],
    surprise: [100000],
    withdraw: [100000],
  };
  const money = (v) => "₩" + v.toLocaleString("en-US");
  const label = (ms) => (ms / 1000).toFixed(2);
  const progress = (ms) => ms / 30 + "%";
  const current = () => $("scenario").value;
  function result(name, begin) {
    return begin
      ? t(
          "종료 " + label(3000 - begin) + "초 전 표시",
          label(3000 - begin) + "s before expiry",
        )
      : {
          fee: t("예산 초과 · 알림 없음", "Over budget · Silent"),
          sold: t("품절 · 알림 없음", "Sold out · Silent"),
          withdraw: t("동의 철회 · 알림 없음", "Opted out · Silent"),
          surprise: t("다음 확인 전 종료", "Missed between checks"),
        }[name];
  }
  function showRest() {
    if (frame !== null) cancelAnimationFrame(frame);
    frame = null;
    const key = current(),
      [total, begin, end] = cases[key],
      ok = !!begin;
    const out = result(key, begin);
    $("timer").textContent = "03.00";
    $("progress").style.width = "100%";
    $("flag").hidden = !ok;
    $("flag").style.left = progress(begin || 0);
    $("cost").textContent =
      key === "sold" ? t("품절", "Sold out") : money(total);
    $("verdict").textContent = out;
    $("verdict").dataset.state = key === "surprise" ? "miss" : "";
    $("discount").textContent =
      key === "sold"
        ? t("품절", "Sold out")
        : key === "fee"
          ? "₩100,001"
          : key === "lower"
            ? "−20.8%"
            : "−20%";
    $("notice").classList.remove("away");
    $("notice").classList.toggle("quiet", !ok);
    $("elapsed").textContent = ok ? "+" + label(begin) + "s" : "—";
    $("noticeTitle").textContent = ok
      ? t("설정한 한도에 들어왔어요", "Within your budget")
      : t("알림이 표시되지 않았어요", "No alert on screen");
    $("noticeDetail").textContent = ok
      ? t(
          "배송비 포함 " + total.toLocaleString("en-US") + "원",
          money(total) + " including delivery",
        )
      : out;
    $("milestone").textContent = ok
      ? t("알림 표시", "Alert visible")
      : t("알림 없음", "No alert");
    $("playLabel").textContent = t("3초 실험 재생", "Replay 3 seconds");
    $("play").setAttribute("aria-pressed", "false");
  }
  function start() {
    if (frame !== null) {
      showRest();
      return;
    }
    showRest();
    const [, begin, end] = cases[current()];
    const zero = performance.now();
    $("playLabel").textContent = t("재생 중지", "Stop replay");
    $("play").setAttribute("aria-pressed", "true");
    $("verdict").textContent = t("기록 재생 중", "Replaying");
    $("discount").hidden = false;
    function tick(now) {
      const ms = Math.min(3000, Math.max(0, now - zero));
      // Reserve 00.00 for a finished replay, even just before the last frame.
      $("timer").textContent = label(Math.ceil((3000 - ms) / 10) * 10).padStart(
        5,
        "0",
      );
      $("progress").style.width = progress(ms);
      $("notice").classList.toggle(
        "away",
        !(begin && ms >= begin && ms <= end),
      );
      if (ms >= 3000) {
        showRest();
        $("timer").textContent = "00.00";
        $("playLabel").textContent = t("다시 재생", "Replay");
        $("milestone").textContent = t("재생 결과", "Result");
        return;
      }
      frame = requestAnimationFrame(tick);
    }
    tick(zero);
  }
  const studies = ["flash", "sift", "rejoin", "margin", "correct", "scheduled"];
  function study() {
    if (topic === "correct")
      return {
        title: t(
          "방금 보낸 할인 가격이 바뀌었다면?",
          "What if the price changes after the alert?",
        ),
        body: t(
          "가격 인상·취소·품절 6건에서 발표 후 첫 빈 화면까지 중앙값이 2,161.5ms에서 16.5ms로 줄었습니다. 판매자가 변경을 요청한 시점부터는 2,786ms와 638ms였습니다.",
          "For six price increases, cancellations and stockouts, median time from publication to a blank screen fell from 2,161.5 to 16.5 ms. From the start of the store command it fell from 2,786 to 638 ms.",
        ),
        note: t(
          "12건을 사후에 함께 셌습니다. 무효 6건은 150ms 안에 닫고, 마감 단축 2건과 정상 4건은 유효 기한의 마지막 300ms 구간까지 유지한 뒤 제때 닫아야 합니다. 정정 본문은 전체 목록 1,636B, 정정 목록 258B였습니다.",
          "Post-study tally. Clear six invalid prices within 150 ms. For two shortened and four unchanged offers, keep the price into the last 300 ms and clear it by expiry. Update bodies totaled 1,636 B for full lists and 258 B for corrections.",
        ),
        rows: [
          [t("원래 마감까지", "Original timer"), 4, 12, false],
          [t("변경마다 닫기", "Close on any change"), 6, 12, false],
          [t("재고 있는 상품 ID", "In-stock IDs"), 8, 12, false],
          [t("상품 + 총액", "Item + total"), 10, 12, false],
          [t("전체 할인 목록", "Full sale list"), 12, 12, true],
          [t("정정 목록", "Corrections only"), 12, 12, true],
        ],
      };
    if (topic === "margin")
      return {
        title: t(
          "신호를 읽었을 때 350ms만 남았다면?",
          "What if only 350 ms remain?",
        ),
        body: t(
          "할인 신호를 받아 두고 뒤늦게 처리했습니다. 마감까지 550ms 넘게 남은 경우에만 가격을 다시 확인하자 HTML 표와 JSON에서 같은 결과가 나왔습니다. 2초를 요구하면 한 번뿐인 할인도 놓쳤습니다.",
          "We queued the first sale update. Checking the price only if more than 550 ms remained worked equally well with an HTML table and JSON. Requiring two seconds lost sales with no second chance.",
        ),
        note: t(
          "12건 중 10건은 같은 가격의 재할인을 넣었습니다. 550ms는 이 실험의 최종 가격 확인 기준입니다. 실제 유통사 공지를 한 판 늦게 읽는 모형에서는 마감 정보로 조회만 줄었습니다.",
          "Ten of 12 trials included a second sale at the same price. Our final price check required 550 ms to spare. In a separate retail replay with a one-issue delay, expiry information only saved checks.",
        ),
        rows: [
          [t("상품 + 총액", "Item + total") + " · HTML", 2, 12, false],
          [t("상품 + 총액", "Item + total") + " · JSON", 2, 12, false],
          [t("매장이 만료 제외", "Filter at source"), 4, 12, false],
          [t("비서가 만료 제외", "Filter when read"), 8, 12, false],
          ["550 ms · HTML", 12, 12, true],
          ["550 ms · JSON", 12, 12, true],
          ["2 s · JSON", 10, 12, false],
        ],
      };
    if (topic === "sift")
      return {
        title: t(
          "다른 할인에 마지막 조회를 쓰지 않으려면?",
          "Which offer deserves the last check?",
        ),
        body: t(
          "두 상품이 있는 매장에서 3초 행사 12건을 비교했습니다. 비서는 공개 신호를 듣고 한 번만 가격을 다시 확인합니다. 상품과 배송 포함 금액을 함께 보면 다른 상품과 1원 초과 할인을 지나칠 수 있습니다.",
          "In 12 three-second trials with two products, each listening agent could recheck the store once. Matching the product and delivered price locally let it skip unrelated and over-budget sales.",
        ),
        note: t(
          "두 형식에 같은 상품과 총액을 실었습니다. 재입고 한 건은 같은 신호 뒤 가격 응답이 늦어 차이가 났습니다. 한 건 차이로 형식의 우열을 판단할 수 없습니다.",
          "Both formats carried the same offers. One restock recheck returned too late. This one-case gap cannot establish a format advantage.",
        ),
        rows: [
          [t("정기 조회 2회", "Two periodic checks"), 4, 12, false],
          [t("매장 전체 신호", "Any sale"), 3, 12, false],
          [t("상품 번호", "Product ID"), 7, 12, false],
          [t("상품 + 총액", "Item + total") + " · HTML", 11, 12, true],
          [t("상품 + 총액", "Item + total") + " · JSON", 12, 12, true],
        ],
      };
    if (topic === "flash")
      return {
        title: t(
          "매장 변경 신호로 12건을 모두 포착했습니다",
          "Recheck when the store changes",
        ),
        body: t(
          "3초짜리 행사 12건을 비교했습니다. 행사당 등록 1회와 관찰 2회로 요청을 맞추고, 매장 변경 신호가 오면 가격과 재고를 다시 읽었습니다. 두 형식 모두 12건을 제때 알렸습니다.",
          "Across 12 three-second offers, each agent used three requests. After registration, the agent waited for a change and then checked the price and stock. Both formats caught all 12 with a signal.",
        ),
        note: t(
          "오알림 0/20건 · 대기 연결 중앙값 5.24초. 무관한 변경에 먼저 반응하면 할인을 놓칠 수 있습니다. 정기 조회의 한 건 차이로 형식의 우열을 판단할 수 없습니다.",
          "0/20 false alerts. Median wait 5.24s. Unrelated changes can use the check too early. A one-case gap cannot establish a format advantage.",
        ),
        rows: [
          [t("정기 조회", "Periodic") + " · HTML", 2, 12, false],
          [t("정기 조회", "Periodic") + " · JSON", 3, 12, false],
          [t("변경 신호", "Signal") + " · HTML", 12, 12, true],
          [t("변경 신호", "Signal") + " · JSON", 12, 12, true],
        ],
      };
    if (topic === "scheduled")
      return {
        title: t(
          "예약 시각을 알면 그때 다시 확인할 수 있습니다",
          "A start time tells the agent when to return",
        ),
        body: t(
          "30초마다 확인하는 비서에 다음 시작 시각을 알려 줬습니다. 같은 시각을 담은 HTML 표와 JSON이 8건 중 같은 6건을 알렸습니다. 확인 사이에 시작해 끝난 할인은 놓쳤습니다.",
          "At 30-second intervals, a start time helped both the HTML table and JSON catch the same six out of eight sales. Sales that came and went between checks were missed.",
        ),
        note: t(
          "오알림 0/50건 · HTML 표는 동일한 공개 정보를 변환해 만들었습니다. 위의 상품 페이지 시험과 조건이 다릅니다.",
          "0/50 false alerts. This table was built from the same public data. It differs from the storefront HTML in the other test.",
        ),
        rows: [
          [t("정기 조회만", "Interval only") + " · JSON", 0, 8, false],
          [t("예고 시각", "Start time") + " · HTML", 6, 8, true],
          [t("예고 시각", "Start time") + " · JSON", 6, 8, true],
        ],
      };
    return {
      title: t(
        "비서가 꺼져 있을 때 할인됐다면?",
        "What if the agent was offline?",
      ),
      body: t(
        "비서가 다시 켜질 때 마지막 가격이 그대로여도 할인은 이미 끝났을 수 있습니다. 종료 시각을 확인하자 지난 할인에 조회 기회를 쓰지 않고 같은 가격의 새 행사 4건을 더 잡았습니다.",
        "A sale can expire without another price update. Checking its end time on restart saved the last price check for a new sale at the same price in four trials.",
      ),
      note: t(
        "4초 행사 12건 · 복귀 후 GET 2회씩 · 오알림 0/25건. 추가 시험에서 시계가 2초 느리면 효과가 사라졌습니다. 매장이 만료된 행사를 걸러 보낸 경우 6건 모두 제때 표시했습니다.",
        "12 four-second sales, two GETs per restart, 0/25 false alerts. In a separate test a slow clock erased the gain. The store filtered expired sales in time for 6/6 alerts.",
      ),
      rows: [
        [t("복귀 즉시와 4초 뒤", "On return and 4s later"), 7, 12, false],
        [t("새 신호만", "New signals only"), 10, 12, false],
        [t("과거 신호부터 재생", "Replay missed signals"), 6, 12, false],
        [t("마지막 공개판", "Last snapshot"), 8, 12, false],
        [t("공개판 + 종료 시각", "Snapshot + end time"), 12, 12, true],
      ],
    };
  }
  function chart() {
    const { title, body, note, rows } = study();
    for (const id of studies)
      $(id).setAttribute("aria-pressed", String(id === topic));
    $("source").href =
      root + (topic === "scheduled" ? "launch" : topic) + ".ko.md";
    $("finding").textContent = title;
    $("findingText").textContent = body;
    $("measure").textContent =
      topic === "correct"
        ? t("유효한 동안 유지하고 제때 닫음", "Kept and cleared on time")
        : t("마감 전 정확한 표시", "Correct alerts before expiry");
    $("caveat").textContent = note;
    $("bars").replaceChildren();
    for (const [name, count, all, signal] of rows) {
      const title = document.createElement("div");
      title.className = "bar-label";
      title.textContent = name;
      const score = document.createElement("b");
      score.textContent = count + " / " + all;
      title.append(score);
      const bar = document.createElement("meter");
      bar.max = all;
      bar.value = count;
      bar.setAttribute("aria-label", name);
      if (signal) bar.className = "announced";
      $("bars").append(title, bar);
    }
  }
  function model() {
    const sec = Number($("lead").value),
      count = Math.min(300, 29 + sec);
    $("seconds").textContent = t(sec + "초 전", sec + " s");
    $("count").textContent = count;
    $("chance").value = count;
    $("limit").textContent = t(
      "1초 넘게 남았을 때만 셉니다. 응답이 즉시 온다면 271초 전 예고로 300가지 모두 가능합니다. 실제 표시율은 연결 지연과 동시 접속에 따라 달라집니다.",
      "We require more than one second to spare. With instant responses, 271 seconds of notice covers all 300 cases. Latency and concurrent requests can reduce actual delivery.",
    );
  }
  $("lead").oninput = model;

  let choice = "eligible";
  function preview() {
    const row = window.OfferWatchCases.find((item) => item.id === choice);
    const { hint, quote, watch } = row.packet;
    const result = window.OfferWatch.check(JSON.stringify(row.packet));
    $("sampleHint").textContent = hint.data.sku + " · v" + hint.data.version;
    $("sampleRead").textContent =
      "v" + quote.version + " · " + money(quote.total);
    $("sampleLocal").textContent = watch.active
      ? "≤ " + money(watch.ceiling)
      : t("철회됨", "Revoked");
    const descriptions = {
      candidate: t("조건 충족 · 알림 후보", "Eligible candidate"),
      silent: t("알리지 않음", "Stay silent"),
      retry: t("최신 가격 재확인", "Retry the read"),
      reject: t("확인 불가", "Rejected"),
    };
    $("sampleVerdict").textContent = descriptions[result.decision];
    $("sampleResult").dataset.outcome = result.decision;
    for (const b of document.querySelectorAll("[data-case]"))
      b.setAttribute("aria-pressed", String(b.dataset.case === choice));
    for (const link of document.querySelectorAll("[data-guide]")) {
      const tag = link.dataset.guide;
      link.href =
        "spec/0.2/index.html?lang=" +
        (en ? "en" : "ko") +
        (link.id === "sampleResult" ? "&case=" + choice : "") +
        (tag ? "#" + tag : "");
    }
  }
  for (const b of document.querySelectorAll("[data-case]"))
    b.onclick = () => {
      choice = b.dataset.case;
      preview();
    };
  function language() {
    model();
    document.documentElement.lang = en ? "en" : "ko";
    for (const [node, ko, english] of dict)
      node.textContent = en ? english : ko;
    for (const el of document.querySelectorAll(".lab"))
      el.href = "lab.html?lang=" + (en ? "en" : "ko");
    $("trySift").href = "renew-sift.ko.html?lang=" + (en ? "en" : "ko");
    $("tryMargin").href = "renew-margin.ko.html?lang=" + (en ? "en" : "ko");
    $("tryCorrect").href = "renew-correct.ko.html?lang=" + (en ? "en" : "ko");
    $("tryFold").href = "renew-fold.ko.html?lang=" + (en ? "en" : "ko");
    $("tryMarkup").href = "markup.ko.html?lang=" + (en ? "en" : "ko");
    $("tryOrigin").href = "markup-origin.ko.html?lang=" + (en ? "en" : "ko");
    $("tryFlight").href = "markup-flight.ko.html?lang=" + (en ? "en" : "ko");
    $("tryThemes").href =
      "markup-shape.ko.html?lang=" + (en ? "en" : "ko") + "#themes";
    $("tryCheck").href =
      "markup-channel.ko.html?lang=" + (en ? "en" : "ko") + "#check";
    $("language").textContent = en ? "한국어" : "EN";
    $("language").lang = en ? "ko" : "en";
    $("language").setAttribute("aria-label", en ? "한국어" : "English");
    preview();
    showRest();
    chart();
  }
  $("language").onclick = () => {
    en = !en;
    language();
  };
  $("scenario").onchange = showRest;
  $("play").onclick = start;
  for (const key of studies)
    $(key).onclick = () => {
      topic = key;
      chart();
    };
  $("copy").onclick = async () => {
    clearTimeout(reset);
    try {
      await navigator.clipboard.writeText($("command").textContent);
      $("copy").textContent = t("복사됨", "Copied");
    } catch {
      const range = document.createRange();
      range.selectNodeContents($("command"));
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      $("copy").textContent = t("선택됨", "Selected");
    }
    reset = setTimeout(() => {
      $("copy").textContent = t("복사", "Copy");
    }, 2000);
  };
  language();
})();
