"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const { cases, totals, sha, csv } = JSON.parse($("records").textContent);
  const modes = {
    take: "먼저 인출",
    reply: "번호 확인",
    timer: "1초 대기",
    seen: "화면 확인",
  };
  const data = {
    paused: [
      "알림 일시정지",
      "첫 요청에 알림 번호가 나왔지만 화면은 비어 있었습니다. 실험 장치가 첫 요청을 닫고 일시정지를 푼 뒤 화면을 확인하는 방식만 재시도했습니다.",
    ],
    after: [
      "보낸 직후 종료",
      "발신자가 번호를 받자마자 멈췄습니다. 번호 확인과 시간 대기 방식은 아직 장부에서 인출하지 못했습니다. 두 방식에서 같은 알림을 두 번 띄웠고, 별도 관측기가 있으면 첫 표시를 확인했습니다.",
    ],
    brief: [
      "금방 닫힌 알림",
      "첫 알림이 1초 전에 닫혔습니다. 화면 확인은 두 번째 시도에서 1초를 채웠습니다. 첫 번째의 짧은 표시도 사용자가 봤을 수 있습니다.",
    ],
    before: [
      "보내기 전 종료",
      "첫 발신자가 멈추자 이미 인출한 한 방식만 재시도할 기회를 잃었습니다.",
    ],
    blind: [
      "관측기 중단",
      "처음 1.7초 동안 확인을 중단하자 같은 알림이 두 번 떴습니다. 실험 기록에는 두 표시가 모두 남았습니다.",
    ],
    late: [
      "기한 임박",
      "첫 발신자가 멈춘 뒤 재시도까지 남은 시간이 부족했습니다. 실험 기한인 2.47초까지 1초를 채울 수 없어 전부 놓쳤습니다.",
    ],
    renew: [
      "같은 금액의 새 판",
      "첫 알림은 4판입니다. 같은 99,000원인 6판으로 교체됐습니다. 새 판이 뜬 시간만 성공으로 셉니다.",
    ],
    revoke: [
      "구독 철회",
      "첫 표시가 1초를 채우기 전에 철회하고 실험 장치가 알림을 닫았습니다. 이후 재등장은 없었습니다. 이 회차는 성공률에서 뺐습니다.",
    ],
    normal: [
      "정상 표시",
      "중단이 없으면 네 방식 모두 한 번씩 보였습니다. 실제 장애 빈도에 따라 전체 이점이 달라집니다.",
    ],
  };
  function element(tag, parent, text, cls) {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    parent.append(n);
    return n;
  }
  for (const [id, title] of Object.entries(modes)) {
    const stat = element("div", $("stats"));
    const t = totals[id];
    element("span", stat, title);
    element("b", stat, t.success + " / " + (t.success + t.miss + t.duplicate));
  }
  for (const [id, [name]] of Object.entries(data))
    $("scene").add(new Option(name, id));
  function draw() {
    const scene = $("scene").value,
      turn = Number($("turn").value);
    const record = cases.find((r) => r.scene === scene && r.turn === turn);
    $("why").textContent = data[scene][1];
    $("frame").replaceChildren();
    $("details").replaceChildren();
    const axis = element("div", $("frame"), null, "axis");
    element("span", axis, "시작 후");
    const labels = element("div", axis);
    labels.style.position = "relative";
    labels.style.height = "22px";
    for (let i = 0; i < 4; i++) {
      const n = element("span", labels, i + "초");
      n.style.position = "absolute";
      n.style.left = (i / 3.55) * 100 + "%";
      if (i) n.style.transform = "translateX(-50%)";
    }
    element("span", axis, "판정");
    for (const [mode, title] of Object.entries(modes)) {
      const r = record.by[mode],
        t = totals[mode];
      const lane = element("div", $("frame"), null, "lane");
      element("strong", lane, title);
      const strip = element("div", lane, null, "strip");
      const notes = [];
      let seen = false;
      for (const [key, a, b] of r.runs) {
        const old = key === "a" && ["renew", "revoke"].includes(scene);
        const kind = old ? "old" : b - a < 1000 ? "short" : seen ? "extra" : "";
        if (kind === "") seen = true;
        const n = element("span", strip, null, "mark " + kind);
        n.style.left = a / 35.5 + "%";
        n.style.width = (b - a) / 35.5 + "%";
        n.title =
          (key === "a" ? "4" : "6") +
          "판 " +
          a +
          "~" +
          b +
          "ms (" +
          (b - a) +
          "ms)";
        if (b - a >= 1000 && strip.clientWidth > 210)
          n.textContent = ((b - a) / 1000).toFixed(2) + "초";
        notes.push(n.title);
      }
      if (scene === "late") {
        const line = element("i", strip);
        line.style.cssText =
          "position:absolute;left:69.58%;inset-block:0;border-left:2px dashed #ab461d";
      }
      element(
        "strong",
        lane,
        r.success ? "성공" : r.duplicate ? "중복" : r.miss ? "누락" : "철회",
        r.success ? "ok" : r.miss || r.duplicate ? "bad" : "",
      );
      element(
        "li",
        $("details"),
        title +
          " · " +
          (notes.join(", ") || "표시 없음") +
          (r.ack ? " · 확인 " + r.ack + "ms" : "") +
          " · 전체 누락 " +
          t.miss +
          "건, 중복 " +
          t.duplicate +
          "건",
      );
    }
  }
  $("scene").onchange = $("turn").onchange = draw;
  draw();
  const won = (x) => x.toLocaleString("ko-KR") + "원";
  function scan() {
    try {
      const r = inspectOffer($("input").value);
      const labels = {
        incomplete: "빠진 판이 있어 한도 초과 여부를 판단할 수 없습니다.",
        none_observed: "기록된 가격에서 재진입한 구간이 없습니다.",
        unavailable: "처음 또는 마지막에 구매할 수 없었던 상품입니다.",
      };
      const range =
        r.status === "observed"
          ? won(r.minimum) +
            (r.maximum === r.minimum ? "" : "~" + won(r.maximum)) +
            " 한도에서 재진입했습니다. " +
            r.revision +
            "판의 배송 포함 " +
            won(r.maximum + 1) +
            "이 근거입니다."
          : labels[r.status];
      $("range").textContent =
        range + (r.missing ? " 누락된 판 " + r.missing + "개." : "");
    } catch {
      $("range").textContent =
        "CSV 형식을 확인하세요. 한 구역의 연속된 시각과 증가하는 판 번호가 필요합니다.";
    }
  }
  function load(text) {
    $("input").value = text;
    scan();
  }
  $("island").onclick = () => load(csv["63122"]);
  $("city").onclick = () => load(csv["04524"]);
  $("gap").onclick = () =>
    load(
      csv["63122"]
        .split("\n")
        .filter((_, i) => i !== 3)
        .join("\n"),
    );
  $("input").oninput = () => {
    $("range").textContent = "계산할 새 가격표가 있습니다.";
  };
  $("inspect").onclick = scan;
  $("erase").onclick = () => {
    $("input").value = "";
    $("range").textContent = "입력을 지웠습니다.";
  };
  $("island").click();
  function compare() {
    const which = $("kind").value;
    const result = JSON.parse($("records").textContent).pairs[which];
    $("pairs").replaceChildren();
    for (const [mode, label] of Object.entries({
      html: "HTML",
      offers: "HTML + JSON-LD",
      text: "HTML에 이력 추가",
      marked: "JSON-LD에 이력 추가",
    })) {
      const t = result[mode];
      const row = element("tr", $("pairs"));
      element("td", row, label);
      element("td", row, t.hit + " / " + t.eligible, t.hit ? "ok" : "bad");
      element("td", row, t.bytes.toLocaleString("ko-KR") + " B");
    }
    $("reason").textContent =
      which === "first"
        ? "등록 당시 이미 예산 밖이었습니다. 복귀할 때 현재가만 있어도 두 구역 모두 한도 안에 들어온 사실을 확인했습니다. 각 방식의 문서 2개를 합친 크기입니다."
        : "중간에 한도를 넘긴 기록이 필요했습니다. 이력이 있으면 문장과 전용 속성 모두 대상 3건을 확인했습니다. 나머지 5건에서 잘못 띄운 알림은 없었습니다. 각 방식의 문서 8개를 합친 크기입니다.";
  }
  $("kind").onchange = compare;
  compare();
  const card = $("card");
  let timer;
  $("hide").onclick = () => {
    clearTimeout(timer);
    card.style.visibility = "hidden";
    timer = setTimeout(() => {
      card.style.visibility = "visible";
    }, 480);
  };
  $("probe").onclick = async () => {
    const until = Date.now() + 6000;
    const h = {
      status: "claimed",
      lease_until: until,
      message: {
        sku: "CL-101",
        status: "ready",
        currency: "KRW",
        total: 100000,
        revision: 4,
        until,
      },
    };
    card.textContent = OfferDisplay.text(h);
    $("probe").disabled = true;
    $("hide").disabled = false;
    $("reading").textContent = "1초 동안 연속해서 보이는지 확인하고 있습니다.";
    card.scrollIntoView({ block: "center" });
    const samples = await OfferDisplay.observe(card, h);
    $("reading").textContent = samples.length
      ? "연속 " +
        (samples.at(-1) - samples[0]) +
        "ms · 화면 안의 카드 상태 " +
        samples.length +
        "회 확인. 실제 열람 여부는 알 수 없습니다."
      : "6초 안에 연속 1초를 확인하지 못했습니다.";
    $("probe").disabled = false;
    $("hide").disabled = true;
  };
  $("sha").textContent = "SHA-256 · " + sha;
  $("download").onclick = () => {
    const bytes = Uint8Array.from(atob($("binary").textContent.trim()), (c) =>
      c.charCodeAt(0),
    );
    const url = URL.createObjectURL(
      new Blob([bytes], { type: "application/octet-stream" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = "OfferWatch-Show.pyz";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  };
})();
