(() => {
  const el = (id) => document.getElementById("try" + id);
  function draw() {
    const { watch, links, doc, snapshot } = JSON.parse(el("Data").textContent);
    const mode = el("Mode").value,
      state = el("State").value;
    const link = links[1];
    switch (el("Page").value) {
      case "store":
        link["data-coverage"] = "store";
        delete link["data-sku"];
        delete link["data-id"];
        break;
      case "duplicate":
        links.push({ ...link, "data-id": "18" });
        break;
      case "body":
        links.pop();
        break;
    }
    if (mode === "wrong") doc.endpoint += "?sku=OW-0";
    if (state === "empty") snapshot.items[0][3] = 0;
    if (state === "changed") snapshot.items[0][2] = 69000;
    if (state === "outside") snapshot.items.shift();
    const now = snapshot.observed + (state === "stale" ? 30 : 1);
    const plan = Signpost.discover(watch, links, now);
    const input = { watch, links, now };
    const published = state !== "stop";
    let reads = 0,
      price = "조회 중단",
      why = "";
    if (!plan) {
      why = "문서 머리에 일치하는 안내가 정확히 하나 있어야 합니다.";
    } else if (
      mode !== "inline" &&
      !Signpost.verify(plan, (input.doc = published ? doc : null), now)
    ) {
      reads = 1;
      why = published
        ? "설명 문서와 페이지의 가격표 주소가 다릅니다."
        : "매장이 안내 게시를 중단했습니다.";
    } else {
      reads = mode === "inline" ? 1 : 2;
      input.snapshot = published ? snapshot : null;
      const chosen = Signpost.pick(plan, input.snapshot, now);
      if (chosen) {
        price = chosen.unit.toLocaleString("ko-KR") + "원";
        why =
          "상품과 단가가 확인됐습니다. 배송 포함 총액을 확인하고 사용자의 조건과 비교해야 합니다.";
      } else {
        why =
          {
            empty: "재고 조건을 충족하지 못합니다.",
            outside: "이 상품은 공개 목록에 없습니다.",
            stale: "가격표가 만료됐습니다.",
            stop: "매장이 가격표 게시를 중단했습니다.",
          }[state] || "유효한 가격을 찾지 못했습니다.";
      }
    }
    el("Reads").textContent = "추가 조회 " + reads + "회";
    el("Price").textContent = price;
    el("Why").textContent = why;
    el("Result").classList.toggle("blocked", price === "조회 중단");
    el("Input").textContent = JSON.stringify(input, null, 2);
  }
  for (const control of ["Page", "State", "Mode"])
    el(control).addEventListener("change", draw);
  draw();
})();
