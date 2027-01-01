"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const db = JSON.parse($("records").textContent);
  const labels = {
    html: "현재가 HTML",
    offers: "현재가 JSON-LD",
    early: "HTML + 초반 방문",
    late: "HTML + 후반 방문",
    both: "HTML + 두 번 방문",
    text: "이력 문단",
    marked: "JSON-LD + 이력",
    csv: "이력 CSV",
  };
  const scenes = {
    early_fee: "초반에 배송비 1원 인상",
    late_fee: "후반에 배송비 1원 인상",
    early_unit: "초반에 상품가 인상",
    late_unit: "후반에 상품가 인상",
    split: "단가와 배송비 고점이 다름",
    held: "높은 가격일 때 재고 보류",
    release: "재고가 풀린 뒤 한도 초과",
    opposite: "두 구역의 인상 시점이 다름",
    first: "등록 당시 한도 초과",
    drift: "장바구니 직전에 다시 인상",
    revoked: "알림 동의 철회",
    expensive: "복귀 시 예산 초과",
  };
  const won = (v) => v.toLocaleString("ko-KR") + "원";
  const ms = (v) => (v / 1000).toFixed(3) + "초";
  let area = "63122";
  function node(parent, tag, label, cls) {
    const n = document.createElement(tag);
    if (label != null) n.textContent = label;
    if (cls) n.className = cls;
    parent.append(n);
    return n;
  }
  for (const [i, c] of db.cases.entries())
    $("scenario").add(new Option(scenes[c.name], i));
  for (const [mode, label] of Object.entries(labels))
    $("pick").add(new Option(label, mode));
  $("pick").value = "csv";
  const selected = () => db.cases[Number($("scenario").value)];
  function result(r) {
    if (r.wrong) return ["오표시", "miss"];
    if (r.hit) return ["표시 확인", "positive"];
    if (r.expected) return ["놓침", "miss"];
    return ["표시 안 함", ""];
  }
  function stage(r) {
    if (r.quote === "skip") return "카트 초과";
    if (r.quote === "ready") return "카트 일치";
    return { skip: "대상 아님", revoked: "철회", incomplete: "근거 부족" }[
      r.outcome
    ];
  }
  function trace() {
    const r = selected().zones[area].lanes[$("pick").value];
    const root = $("trace");
    root.replaceChildren();
    node(root, "b", labels[r.mode] + " · " + result(r)[0]);
    node(
      root,
      "span",
      r.ack
        ? "첫 표시 " +
            ms(r.first) +
            " · 연속 " +
            ms(r.span) +
            " · 확인 기록 " +
            ms(r.elapsed)
        : stage(r) + " · 표시 확인 기록 없음",
    );
  }
  function draw() {
    const c = selected(),
      z = c.zones[area],
      paths = $("path");
    const rows = z.csv
      .trim()
      .split("\n")
      .slice(1)
      .map((x) => x.split(","));
    $("a").setAttribute("aria-pressed", area === "63122");
    $("b").setAttribute("aria-pressed", area === "04524");
    paths.replaceChildren();
    const cost = z.carts.slice(0, 4);
    for (const [i, v] of cost.entries()) {
      const n = node(
        paths,
        "div",
        null,
        "plate " +
          (v == null ? "off" : v > 100000 ? "peak" : i === 3 ? "final" : ""),
      );
      node(n, "span", ["관심 등록", "부재 초반", "부재 후반", "비서 복귀"][i]);
      node(n, "strong", v == null ? "구매 불가" : won(v));
      node(
        n,
        "small",
        v == null
          ? "재고 보류"
          : Number(rows[i][5]).toLocaleString("ko-KR") +
              " + " +
              Number(rows[i][6]).toLocaleString("ko-KR"),
      );
    }
    const special = {
      split:
        "서로 다른 시점의 상품가와 배송비를 더하면 104,000원입니다. 실제 장바구니는 한 번도 10만 원을 넘지 않았습니다.",
      held: "비싼 가격표가 있었지만 장바구니에 담을 수 없었습니다. 보류된 두 판은 초과 근거에서 제외했습니다.",
      drift:
        "복귀 직후 합계가 " +
        (z.carts[4] ? won(z.carts[4]) : "") +
        "으로 바뀌었습니다. 마지막 카트가 알림을 막았습니다.",
      revoked:
        "사용자가 복귀 전에 알림을 철회했습니다. 비서는 카트 확인과 화면 표시를 모두 멈췄습니다.",
      expensive:
        "중간에 한도를 넘었고 복귀 때도 한도 밖입니다. 아직 알릴 때가 아닙니다.",
      first:
        "처음부터 예산보다 비쌌습니다. 부재 후반에 한도 안에 들어왔고, 복귀한 뒤에도 살 수 있었습니다.",
    };
    $("meaning").textContent =
      special[c.name] ||
      (z.lanes.csv.expected
        ? "한도를 넘겼다가 다시 10만 원 안으로 돌아왔습니다. 복귀 때 알려야 합니다."
        : "구매할 수 있었던 가격은 줄곧 10만 원 이내였습니다. 재알림 조건이 없습니다.");
    $("state").textContent = [
      "비서가 실행된 채로 대기했습니다.",
      "관심 등록 뒤 비서가 종료돼 복귀 전에 다시 시작했습니다.",
      "판정 직후 비서를 종료하고 같은 장부로 다시 시작했습니다.",
    ][c.restart];
    const size = $("view").value === "size";
    [1, 2, 3].forEach(
      (n, i) =>
        ($("field" + n).textContent = (
          size
            ? ["조회", "카트 확인", "본문 크기"]
            : ["판정", "화면 지속", "결과"]
        )[i]),
    );
    const lines = $("lines");
    lines.replaceChildren();
    for (const [mode, label] of Object.entries(labels)) {
      const r = z.lanes[mode],
        row = node(lines, "tr", null, mode === "csv" ? "emphasis" : "");
      node(row, "td", label);
      node(row, "td", size ? r.visits + "회" : stage(r));
      node(row, "td", size ? r.ask + "회" : r.span ? ms(r.span) : "—");
      const last = node(row, "td");
      if (size) last.textContent = r.bytes.toLocaleString("ko-KR") + " B";
      else {
        const [msg, cls] = result(r);
        node(last, "span", msg, "badge " + cls);
      }
    }
    $("note").textContent = size
      ? "등록 후 읽은 문서만 합쳤습니다. 추가 방문에는 매장에서 미리 읽어 둔 HTML을 썼습니다. 전송 헤더, 압축과 카트 본문은 제외했습니다."
      : z.lanes.csv.hit && !z.lanes.html.hit
        ? "과거 이력이 있으면 복귀할 때 한 번만 읽어도 됩니다. 현재 가격만 본 비서에게는 중간에 한도를 넘긴 근거가 없습니다."
        : c.name === "held"
          ? "이력 문단에 구매할 수 없던 판을 빼자 근거가 부족했습니다. 재고 보류까지 기록한 CSV에서는 대상이 아님을 확정했습니다."
          : "근거 부족은 과거 가격을 확인할 수 없다는 뜻입니다. 알릴 조건이 없다고 확인한 경우와 구분합니다.";
    trace();
  }
  $("scenario").onchange = $("view").onchange = draw;
  $("a").onclick = () => {
    area = "63122";
    draw();
  };
  $("b").onclick = () => {
    area = "04524";
    draw();
  };
  $("pick").onchange = trace;
  draw();
  for (const [id, title] of [
    ["html", "현재가 HTML"],
    ["both", "HTML + 두 번 방문"],
    ["csv", "이력 CSV"],
  ]) {
    const t = db.totals[id];
    const item = node($("grade"), "div", null, "score");
    node(item, "span", title);
    node(item, "b", t.hit + " / " + t.expected);
    node(node(item, "div", null, "bar"), "div").style.width =
      (t.hit * 100) / t.expected + "%";
    node(item, "small", "조회 " + t.visits + "회 · 카트 " + t.ask + "회");
  }
  function save(name, bytes, type) {
    const url = URL.createObjectURL(new Blob([bytes], { type }));
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
  $("download").onclick = () =>
    save(
      "OfferWatch-Runner.zip",
      Uint8Array.from(atob($("binary").textContent.trim()), (c) =>
        c.charCodeAt(0),
      ),
      "application/zip",
    );
  $("csv").onclick = () =>
    save(
      selected().name + "-" + area + ".csv",
      selected().zones[area].csv,
      "text/csv",
    );
  $("hash").textContent = "ZIP SHA-256 · " + db.sha;
})();
