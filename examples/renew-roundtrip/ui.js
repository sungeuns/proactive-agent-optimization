"use strict";
const $ = (id) => document.getElementById(id);
const add = (parent, tag, text = "", cls = "") => {
  const el = document.createElement(tag);
  el.textContent = text;
  if (cls) el.className = cls;
  parent.append(el);
  return el;
};
const krw = (n) => (n ? n.toLocaleString("ko-KR") + "원" : "구매 불가");
const stories = {
  front:
    "처음 99,000원이 되기 전에 102,000원까지 올랐습니다. 다음 98,000원은 더 싸지만 이미 시작한 할인입니다.",
  back: "99,000원은 이어지던 할인입니다. 이후 102,000원까지 올랐다가 98,000원으로 내려온 순간에 한 번만 알려야 합니다.",
  same: "두 시점 모두 직전 합계가 10만 원 이내였습니다. 가격이 더 내려가도 재할인 알림은 필요 없습니다.",
  held: "102,000원으로 게시됐지만 예약 재고 때문에 그 가격에 담을 수 없었습니다. 직전 구매 가능 여부를 확인한 비서만 그 신호를 걸러냈습니다.",
  edit: "첫 확인을 요청한 사이 배송비가 1원 올랐습니다. 확인을 중단해 잘못된 금액은 막았지만 다음 행사에 쓸 기회도 사라졌습니다.",
  stock:
    "첫 확인을 요청한 사이 재고가 사라졌습니다. 나중에 확인하던 비서만 다음 행사 때 기회가 남았습니다.",
  late: "첫 신호가 1.65초 늦게 왔습니다. 표시할 시간이 부족하면 확인 기회를 아낍니다. 두 번째는 다시 한도를 넘었다가 내려온 별개 행사입니다.",
  off: "알림 동의가 없어 어느 비서도 이 두 가격을 장바구니에 담거나 알리지 않았습니다.",
  withdraw:
    "첫 가격의 확인 요청 직후에 동의를 철회했습니다. 가격이 일치해도 화면에 표시하지 않았습니다.",
};
let selected = "back";
const eligible = (e) =>
  e.allowed && !e.revoked && e.previous > 100000 && e.final === e.offer;
function show(kind) {
  selected = kind;
  for (const id of ["front", "back"])
    $(id).setAttribute("aria-pressed", String(id === kind));
  $("extra").value = ["front", "back"].includes(kind) ? "" : kind;
  $("story").textContent = stories[kind];
  const offset = data.events.findIndex((e) => e.kind === kind),
    pair = data.events.slice(offset, offset + 2),
    fmt = $("format").value;
  const prices = $("prices"),
    traces = $("traces");
  prices.replaceChildren();
  traces.replaceChildren();
  pair.forEach((e, j) => {
    const panel = add(
      prices,
      "div",
      "",
      eligible(e) ? "price target" : "price",
    );
    add(
      panel,
      "em",
      (j ? "둘째" : "첫째") + " · " + (eligible(e) ? "알림 대상" : "대상 아님"),
    );
    add(panel, "strong", krw(e.offer));
    add(panel, "span", "직전 공시 " + krw(e.public));
    if (e.previous !== e.public)
      add(panel, "span", "직전 확인 " + krw(e.previous));
    if (e.final !== e.offer) add(panel, "span", "최종 확인 " + krw(e.final));
  });
  const policies = [
    "첫 가격에서 확인",
    "둘째에서 확인",
    "직전 공시 활용",
    "직전 장바구니 활용",
  ];
  const statuses = {
    off: "동의 없음",
    spent: "기회 소진",
    same: "재할인 미확인",
    late: "시간 부족",
    skip: "건너뜀",
    reject: "구매 조건 변경",
  };
  for (const [i, name] of policies.entries()) {
    const line = add(traces, "div", "", "timeline");
    add(line, "b", name);
    const times = add(line, "div", "", "times");
    for (const e of pair) {
      const r = e.reports[2 * i + Number(fmt === "json")];
      const cell = add(
        times,
        "div",
        "",
        r.first !== null && !eligible(e) ? "miss" : "",
      );
      const track = add(cell, "div", "", "track");
      let label = statuses[r.status];
      if (r.first !== null) {
        const bar = add(track, "i");
        bar.style.left = (100 * r.first) / data.due + "%";
        bar.style.width = (100 * (r.last - r.first)) / data.due + "%";
        label =
          (eligible(e) ? "제때 표시" : "같은 할인 반복") +
          " · " +
          r.first +
          "~" +
          r.last +
          "ms";
      }
      add(cell, "span", label);
    }
  }
  const bytes = pair.map((e) => e.reports[Number(fmt === "json")].bytes);
  $("evidence").textContent =
    "배송비 4,000원은 별도 정보로 양쪽에 더했습니다. 현재가만 쓰는 비서가 읽은 문서와 부가 정보는 각각 " +
    bytes.join(", ") +
    "바이트입니다. 직전 합계는 별도 필드입니다.";
  $("raw").textContent = pair
    .map((e) => data.native[e.offer][fmt])
    .join("\n\n");
}
for (const k of ["front", "back"]) $(k).onclick = () => show(k);
$("extra").onchange = (e) => show(e.target.value || "back");
$("format").onchange = () => show(selected);
$("jump").onclick = () => {
  $("shop").scrollIntoView();
  $("shopTitle").tabIndex = -1;
  $("shopTitle").focus({ preventScroll: true });
};
const bytes64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
async function draw(k, v) {
  const screen = $("p" + k);
  try {
    const input = new Blob([bytes64(v)])
      .stream()
      .pipeThrough(new DecompressionStream("deflate"));
    const src = new Uint8Array(await new Response(input).arrayBuffer());
    const ctx = screen.getContext("2d"),
      out = ctx.createImageData(620, 170);
    if (src.length !== out.data.length) throw Error();
    for (let i = 0; i < src.length; i += 4) {
      out.data[i] = src[i + 2];
      out.data[i + 1] = src[i + 1];
      out.data[i + 2] = src[i];
      out.data[i + 3] = 255;
    }
    ctx.putImageData(out, 0, 0);
  } catch {
    screen.replaceWith("이 브라우저에서는 기준 이미지를 열 수 없습니다.");
  }
}
for (const [k, v] of Object.entries(data.images)) draw(k, v);
function save(name, parts, mime) {
  const url = URL.createObjectURL(new Blob(parts, { type: mime }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 15000);
}
if (bundle)
  $("kit").onclick = () =>
    save("OfferWatch-Roundtrip.zip", [bytes64(bundle)], "application/zip");
const reasons = {
  revoked: "동의 없음",
  refused: "카트 거절",
  changed: "금액 변경",
  above: "한도 초과",
  unavailable: "직전 구매 불가",
  same: "기존 할인",
  eligible: "재할인",
};
const outcomes = {
  both: "둘 다 성공",
  onlyA: "A만 성공",
  onlyB: "B만 성공",
  unknown: "비교 미확인",
  neither: "둘 다 실패",
  controls: "대상 밖",
};
function brief(x) {
  if (x.unknown) return "미확인";
  if (!x.shown) return "표시 없음";
  if (x.match) return "제때 표시";
  const flags = [];
  if (x.unwanted) flags.push("대상 밖");
  if (x.stale) flags.push("마감 초과");
  if (x.wrong) flags.push("금액 오류");
  if (x.duplicate) flags.push("중복");
  return flags.join("·") || "시간 부족";
}
function invalidate(msg = "") {
  $("result").hidden = true;
  $("detail").hidden = true;
  $("error").textContent = msg;
  $("result").replaceChildren();
  $("rows").replaceChildren();
  $("example").hidden =
    $("shopCsv").value !== data.shop || $("notes").value !== data.observations;
}
function calculate() {
  invalidate();
  try {
    const value = $("limit").value;
    if (!/^[1-9][0-9]{0,11}$/.test(value)) throw Error("limit");
    const {
      totals: t,
      byArm,
      detail,
    } = ReceiptAudit.audit($("shopCsv").value, $("notes").value, Number(value));
    const result = $("result");
    add(result, "h3", "게시 " + t.events + "건 중 재할인 " + t.eligible + "건");
    add(
      result,
      "p",
      "둘 다 성공 " +
        t.both +
        " · A만 " +
        t.onlyA +
        " · B만 " +
        t.onlyB +
        " · 둘 다 실패 " +
        t.neither +
        " · 비교 미확인 " +
        t.unknown,
    );
    for (const [k, b] of Object.entries(byArm)) {
      add(
        result,
        "p",
        k +
          "  ─  제때 표시 " +
          b.match +
          "건 · 대상 중 미확인 " +
          b.unknownTarget +
          "건 · 대상 밖 표시 " +
          b.unwanted +
          "건",
      );
      add(
        result,
        "small",
        "전체 미확인 " +
          b.unknown +
          " · 동의 없음 표시 " +
          b.revoked +
          " · 금액 오류 " +
          b.wrong +
          " · 마감 초과 " +
          b.stale +
          " · 중복 " +
          b.duplicate,
      );
    }
    for (const d of detail)
      add(
        $("rows"),
        "div",
        d.event +
          "  /  " +
          reasons[d.reason] +
          " · " +
          outcomes[d.outcome] +
          "  /  A " +
          brief(d.A) +
          " · B " +
          brief(d.B),
      );
    result.hidden = false;
    $("detail").hidden = false;
  } catch (e) {
    const errors = {
      limit: "한도를 양의 정수로 입력하세요.",
      join: "화면 기록의 사건 번호와 A·B 구분을 확인하세요.",
      duplicate: "매장 사건 번호가 겹칩니다.",
      size: "파일당 1MB, 1만 행까지 읽습니다.",
      conflict: "같은 사건에 표시와 미확인 또는 빈 화면이 섞였습니다.",
      header: "첫 줄의 열 이름과 순서를 확인하세요.",
    };
    invalidate(
      errors[e.message] ||
        "CSV를 읽지 못했습니다. 예시의 6개 열, 시간, 숫자와 빈칸을 확인하세요.",
    );
  }
}
// Each input can have a pending read or a failed replacement. Receipt IDs
// are local to one shop batch, even when the next file has the same name.
const reads = new Map();
function clearReceipts() {
  reads.delete("notes");
  $("notes").value = "";
}
function edited() {
  $("run").disabled = reads.size > 0;
  const failed = [...reads].find(([, state]) => state === "failed");
  if (failed) {
    const label = failed[0] === "shopCsv" ? "매장 가격" : "화면 기록";
    invalidate(
      label + " 파일을 읽지 못했습니다. 1MB 이하의 UTF-8 CSV를 선택하세요.",
    );
  } else if (reads.size) invalidate("파일을 읽고 있습니다.");
  else invalidate("기록이 바뀌었습니다. 결과 확인을 눌러주세요.");
}
for (const id of ["shopCsv", "notes", "limit"])
  $(id).oninput = () => {
    reads.delete(id);
    if (id === "shopCsv") clearReceipts();
    edited();
  };
for (const [picker, target] of [
  ["shopFile", "shopCsv"],
  ["noteFile", "notes"],
]) {
  $(picker).onchange = async () => {
    const file = $(picker).files[0];
    if (!file) return;
    $(picker).value = "";
    if (target === "shopCsv") clearReceipts();
    $(target).value = "";
    const ticket = Symbol();
    reads.set(target, ticket);
    edited();
    try {
      if (file.size > 1e6) throw Error();
      const content = new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      );
      if (reads.get(target) !== ticket) return;
      $(target).value = content;
      reads.delete(target);
    } catch {
      if (reads.get(target) !== ticket) return;
      reads.set(target, "failed");
      if (target === "shopCsv") clearReceipts();
    }
    edited();
  };
}
$("run").onclick = calculate;
$("clear").onclick = () => {
  clearReceipts();
  edited();
  if (!reads.size) calculate();
};
$("reset").onclick = () => {
  reads.clear();
  $("run").disabled = false;
  $("shopCsv").value = data.shop;
  $("notes").value = data.observations;
  $("limit").value = "100000";
  calculate();
};
function historyResult() {
  const box = $("market"),
    h = data.history,
    [hits, checks, days] = h.options[$("policy").value];
  box.replaceChildren();
  const panel = add(box, "div", "", "grid");
  for (const [name, val] of [
    ["당일 확인", hits],
    ["조회 사용", checks],
  ]) {
    const item = add(panel, "div", "", "price");
    add(item, "em", name);
    add(item, "strong", val.toLocaleString("ko-KR") + "건");
    add(
      item,
      "span",
      name === "당일 확인"
        ? ((100 * val) / h.events).toFixed(1) + "% 적중"
        : "학습 방식 " + h.options.learned[1].toLocaleString("ko-KR") + "건",
    );
  }
  add(
    box,
    "p",
    days === null
      ? "한도 이내 인하 두 번당 한 번 확인합니다. 과거 패턴을 학습하면 66.1%, 직전 관측가를 활용하면 73.7%입니다."
      : "인하 두 번당 한 번만 확인하던 제한을 풀고, 매장이 직전 가격을 활용해 공개 조회를 배분합니다. 학습 방식보다 더 많이 조회한 점포·일은 " +
          days.toLocaleString("ko-KR") +
          "건입니다. 매장별 분기 조회 상한은 넘지 않았습니다.",
    "desc",
  );
}
$("policy").onchange = historyResult;
historyResult();
show(selected);
$("reset").click();
