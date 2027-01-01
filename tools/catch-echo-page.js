(function echoOpenings() {
  const { openings } = lab.closing.echo;
  const panel = el("div", "");
  panel.id = "echo-openings";
  panel.style.borderTop = "1px solid #dce5df";
  panel.style.marginTop = "20px";
  const title = el("h3", "목록을 저장한 뒤 할인이 더 시작됐다면?");
  const intro = el(
    "p",
    "별도 매장 시험입니다. 방문 8초 전에 일부 할인이, 3초 전에 나머지가 시작됐습니다. 두 방식 모두 같은 최신 목록을 받았습니다.",
  );
  const choices = el("div", "");
  choices.className = "switch";
  choices.style.gridTemplateColumns = "repeat(2, minmax(0, 1fr))";
  choices.setAttribute("role", "group");
  choices.setAttribute("aria-label", "먼저 할인을 시작한 상품 수");
  const result = el("div", "");
  result.id = "echo-opening-result";
  result.setAttribute("aria-live", "polite");
  const criteria = el(
    "small",
    "방문 후 1초 안에 정확한 합계가 처음 나타나 3초 이상 유지된 격리 화면을 셌습니다.",
  );
  panel.append(title, intro, choices, result, criteria);
  $("echo").append(panel);

  function show(row, selected) {
    const { eligible, retained, rebuilt } = row;
    for (const button of choices.children)
      button.setAttribute("aria-pressed", String(button === selected));
    const heading = el("strong", `정확한 첫 표시 ${retained}건 → ${rebuilt}건`);
    heading.style.display = "block";
    heading.style.marginTop = "16px";
    result.replaceChildren(heading);
    meter(
      result,
      "기존 후보만 확인",
      `${retained}/${eligible}건`,
      retained / eligible,
      "#64796e",
    );
    meter(
      result,
      "관심 상품 전체에서 다시 선택",
      `${rebuilt}/${eligible}건`,
      rebuilt / eligible,
      "#00705e",
    );
    const note = el(
      "p",
      `처음 후보가 ${retained}개였고 장바구니를 ${row.new}회 더 확인해 새 할인 ${row.new}개를 찾았습니다. 이 조건에서 정확한 첫 표시가 ${fmt(rebuilt / retained)}배가 됐습니다.`,
    );
    note.className = "caption";
    result.append(note);
  }
  for (const row of openings) {
    const button = el("button", `먼저 ${row.retained}개 시작`);
    button.id = "echo-start-" + row.retained;
    button.onclick = () => show(row, button);
    choices.append(button);
  }
  show(openings[0], choices.firstElementChild);
})();
