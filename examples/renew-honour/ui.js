const $ = (id) => document.getElementById(id),
  fmt = (n) => n.toLocaleString("ko-KR");
function el(tag, text, cls) {
  const x = document.createElement(tag);
  if (text !== undefined) x.textContent = text;
  if (cls) x.className = cls;
  return x;
}
const labels = [
  "현재 HTML",
  "현재 JSON",
  "이력 HTML",
  "이력 JSON",
  "이력 HTML + 상한",
  "이력 JSON + 상한",
  "미리 연동한 비서",
  "상한 + 행동 전 검산",
];
const buttons = Array.from($("conditions").children);
function display(i) {
  buttons.forEach((b, j) => b.setAttribute("aria-pressed", String(i === j)));
  $("scope").textContent = i
    ? "기본 카트로도 살 수 있는 8건과 가격 보호 경로에서 가능한 16건을 나눠 봅니다."
    : "상한 경로에서 실제 담을 수 있었던 16건을 모든 방식의 공통 분모로 썼습니다.";
  $("arms").replaceChildren(
    ...Object.values(data.main).map((v, j) => {
      const count = i ? v.routeEligible : v.eligible;
      const row = el("div", undefined, "result"),
        meter = el("div", undefined, "meter"),
        track = el("div", undefined, "track"),
        bar = el("b", undefined, "bar");
      bar.style.width = (100 * v.success) / count + "%";
      track.append(bar);
      meter.append(track, el("strong", v.success + " / " + count));
      row.append(
        el("span", labels[j]),
        meter,
        el("span", v.failed),
        el("span", v.unsafe),
      );
      return row;
    }),
  );
  $("why").textContent = i
    ? "동일한 기본 카트에서는 빠진 이력을 더해 구매 기회를 4건에서 8건까지 회복했습니다. 상한으로 늘어난 나머지 8건에는 매장의 실제 가격 지원이 필요했습니다."
    : "HTML과 JSON의 성공 수는 같았습니다. 상한 경로를 미리 아는 비서도 16건을 모두 성공했습니다. 행동 전에 재검산하면 실패할 시도 8건을 막았지만 앞서 보인 금액은 남았습니다.";
}
$("old").textContent = data.main["now-html"].success + " / 16";
$("new").textContent = data.main["cap-json"].success + " / 16";
buttons.forEach((b, i) => (b.onclick = () => display(i)));
display(0);
function clearReport() {
  $("output").replaceChildren();
  $("rows").replaceChildren();
  $("report").textContent = "";
  $("msg").textContent = "새로 검사할 자료를 확인하세요.";
}
function draw(example) {
  clearReport();
  let result;
  try {
    result = CartAudit.audit($("log").value);
  } catch {
    $("msg").textContent =
      "검사 보류 · 열 순서, 시각, 금액과 짝이 누락된 행을 확인하세요.";
    return;
  }
  const table = el("table"),
    row = el("tr");
  for (const x of ["방법", "상한 이내", "지원액(원)", "범위 밖", "만료 후"])
    row.append(el("th", x));
  table.append(row);
  const names = new Map([
    ["base", "기본 카트"],
    ["fixed", "고정 쿠폰"],
    ["adjust", "차액 쿠폰"],
    ["cap", "가격 상한"],
  ]);
  const reasons = {
    above: "상한 초과",
    scope: "다른 조건 할인",
    expired: "만료 후 할인",
    excess: "지원액 초과",
  };
  for (const v of result.rows) {
    const label = example ? names.get(v.method) : v.method;
    const r = el("tr");
    for (const value of [
      label,
      v.within + " / " + v.eligible,
      fmt(v.subsidy),
      v.outside,
      v.expired,
    ])
      r.append(el("td", value));
    table.append(r);
    const details = el("details");
    details.append(el("summary", label + " · " + v.issues.length + "건"));
    for (const reason in reasons) {
      const hits = v.issues.filter((x) => x[1] === reason).map((x) => x[0]);
      if (hits.length)
        details.append(el("p", reasons[reason] + "　" + hits.join(", ")));
    }
    $("rows").append(details);
  }
  $("output").append(table);
  $("report").textContent = example
    ? "차액 쿠폰과 가격 상한은 10건 모두 한도 안에 담겼습니다. 차액 쿠폰에서 범위 밖 할인 12건을 발견했습니다."
    : "입력한 " +
      fmt(result.pairs) +
      "묶음의 계산입니다. 만료 후 할인은 범위 밖 할인에 포함됩니다.";
  $("msg").textContent =
    fmt(result.pairs) +
    "묶음 · " +
    result.rows.length +
    "개 방법을 검사했습니다.";
}
$("sample").onclick = () => {
  $("log").value = data.csv;
  draw(true);
};
$("clear").onclick = () => {
  $("log").value = "";
  clearReport();
  $("msg").textContent = "입력과 결과를 지웠습니다.";
};
$("runAudit").onclick = () => draw(false);
$("log").oninput = clearReport;
$("sample").click();
window.addEventListener("pagehide", () => {
  $("log").value = "";
  clearReport();
});
function safety() {
  const r = data.single[Number($("mode").value)][$("policy").value];
  $("changes").replaceChildren(
    ...[
      [
        "정상 할인 성공",
        r.eligible ? r.success + " / " + r.eligible : "대상 없음",
      ],
      ["잘못 열린 카트", r.failed + "건"],
      ["오표시 화면", r.stale + "건"],
    ].map(([label, n]) => {
      const d = el("div", label, "metric");
      d.append(el("strong", n));
      return d;
    }),
  );
  $("risk").textContent =
    "정상 할인 " +
    (r.eligible - r.success) +
    "건을 놓쳤습니다. " +
    (r.stale
      ? "변경 뒤 틀린 금액을 " +
        fmt(r.badFrames) +
        "개 화면 표본에서 관측했습니다. 가장 늦은 관측은 변경 " +
        r.maxLag +
        "ms 뒤였습니다."
      : "변경 뒤 틀린 금액이 남은 표본은 없었습니다.");
}
$("mode").onchange = $("policy").onchange = safety;
safety();
function download(payload, name, type) {
  const a = el("a");
  a.href = URL.createObjectURL(new Blob([payload], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
$("getCSV").onclick = () => download(data.csv, "carts.csv", "text/csv");
if (bundle)
  $("kit").onclick = () =>
    download(
      Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0)),
      "OfferWatch-Honour.zip",
      "application/zip",
    );
