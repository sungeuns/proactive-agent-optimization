// One public offer on one merchant page. No HTML parser, DOM insertion or fetch.
(() => {
  "use strict";
  const item = /^([1-9][0-9]{0,8}) ([A-Z][A-Z0-9]{1,14}-[0-9]{1,8})$/;
  const code = /^[A-Z]{4}[0-9]{4}$/;
  const stamp = /^20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}$/;
  const start = "<h3>공개 쿠폰</h3>";
  const opening =
    /^<p>할인 코드 <strong( data-ow-code(?:="")?)?>([A-Z]{4}[0-9]{4})<\/strong><\/p>$/;
  const deadline = /^<p>사용 기한 ([0-9: -]{19}) KST<\/p>$/;
  const count = /^<p>대상 상품 ([1-9][0-9]{0,2})개<\/p>$/;
  const max = 442;
  const offset = 9 * 3600 * 1000;

  function epoch(text) {
    if (!stamp.test(text) || text < "2002") return null;
    // Parse the wall clock in UTC, then apply the fixed KST offset exactly once.
    const iso = text.replace(" ", "T") + ".000Z";
    const wall = Date.parse(iso);
    if (!Number.isFinite(wall) || new Date(wall).toISOString() !== iso)
      return null;
    return (wall - offset) / 1000;
  }

  function parse(html) {
    if (typeof html !== "string" || html.length > 32768) return null;
    const lines = html
      .replace(/^[ \t\r\n]+|(?<=>)[ \t\r\n]+(?=<|$)/g, "")
      .split(/(?<=>)(?=<(?:p|ul|li|\/ul)>)/);
    if (
      lines.length < 7 ||
      lines.length > max + 6 ||
      lines[0] !== start ||
      lines[4] !== "<ul>" ||
      lines.at(-1) !== "</ul>"
    )
      return null;
    const coupon = opening.exec(lines[1]);
    const when = deadline.exec(lines[2]);
    const n = count.exec(lines[3]);
    if (!coupon || !when || !n || Number(n[1]) !== lines.length - 6)
      return null;
    const end = epoch(when[1]);
    if (end === null) return null;
    const items = [];
    const skus = new Set();
    for (const line of lines.slice(5, -1)) {
      if (!line.startsWith("<li>") || !line.endsWith("</li>")) return null;
      const pair = item.exec(line.slice(4, -5));
      if (!pair || skus.has(pair[2])) return null;
      const id = Number(pair[1]);
      if (items.length && id <= items.at(-1)[0]) return null;
      skus.add(pair[2]);
      items.push([id, pair[2]]);
    }
    return { code: coupon[2], end, items, marked: !!coupon[1] };
  }

  // Render only reviewed public data. A pasted spreadsheet may have tab-separated
  // or comma-separated columns. The output always uses one ASCII space.
  function build({ approved, coupon, time, products, marked }) {
    if (approved !== true) throw Error("공개 가능한 자료인지 먼저 확인하세요.");
    if (typeof coupon !== "string" || !code.test(coupon))
      throw Error("할인 코드에 영문 대문자 4자와 숫자 4자를 입력하세요.");
    if (typeof time !== "string" || epoch(time) === null)
      throw Error("2002년부터 2099년까지의 정확한 날짜와 시각을 입력하세요.");
    if (typeof marked !== "boolean") throw Error("표시 방식을 선택하세요.");
    if (typeof products !== "string" || products.length > 32768)
      throw Error("상품표가 너무 깁니다. 상품 번호와 SKU 두 열만 넣으세요.");
    const rows = products
      .replace(/\r\n?/g, "\n")
      .replace(/\n$/, "")
      .split("\n");
    if (!products || rows.length > max)
      throw Error("상품은 1개부터 442개까지 입력하세요.");
    const ids = new Set();
    const skus = new Set();
    const items = rows.map((row, i) => {
      const fields = row.split(/[ \t]+|,/);
      const pair = fields.length === 2 && item.exec(fields.join(" "));
      if (!pair)
        throw Error(
          `${i + 1}행의 상품 번호와 SKU를 확인하세요. 예시는 123 BEAM-17입니다.`,
        );
      const id = Number(pair[1]);
      if (ids.has(id) || skus.has(pair[2]))
        throw Error(`${i + 1}행의 상품 번호 또는 SKU가 중복됩니다.`);
      ids.add(id);
      skus.add(pair[2]);
      return [id, pair[2]];
    });
    items.sort(([a], [b]) => a - b);
    return [
      start,
      `<p>할인 코드 <strong${marked ? " data-ow-code" : ""}>${coupon}</strong></p>`,
      `<p>사용 기한 ${time} KST</p>`,
      `<p>대상 상품 ${items.length}개</p>`,
      "<ul>",
      ...items.map(([id, sku]) => `<li>${id} ${sku}</li>`),
      "</ul>",
    ].join("\n");
  }

  globalThis.LanternBoard = Object.freeze({ parse, build });
})();

// Bind only on the offline exercise, never when imported by an agent.
if (globalThis.document?.currentScript?.hasAttribute("data-board")) {
  const $ = (id) => document.getElementById(id);
  const { parse, build } = globalThis.LanternBoard;
  const source = $("source"),
    approve = $("approve"),
    make = $("make"),
    copy = $("copy");
  const ticket = document.querySelector(".ticket");
  const note = $("author-note");
  let generated = null;
  let timer;
  let manual = false;

  function verdict(state, result, reason, value = "") {
    ticket.dataset.state = state;
    $("result").textContent = result;
    $("reason").textContent = reason;
    $("value").textContent = value;
  }

  function read() {
    clearTimeout(timer);
    copy.disabled = true;
    if (!source.value)
      return verdict(
        "empty",
        "공지 대기 중",
        "공지 HTML을 만들거나 직접 붙여 넣으세요.",
      );
    const board = parse(source.value);
    if (!board)
      return verdict(
        "hold",
        "형식을 확인하세요",
        "정해진 본문 형식과 상품 수, 번호 순서, 중복 여부를 확인하세요. 제목과 목록은 하나씩만 허용합니다.",
      );
    const { code, end, items, marked } = board;
    const detail =
      (marked ? "코드 표시 있음" : "일반 HTML") +
      " · 상품 " +
      items.length +
      "개";
    const remaining = end * 1000 - Date.now();
    if (remaining < 600)
      return verdict(
        "hold",
        "기한 확인 필요",
        detail + ". 사용 기한이 지났거나 남은 시간이 0.6초 미만입니다.",
      );
    timer = setTimeout(read, Math.min(remaining - 599, 2147483647));
    copy.disabled = !(approve.checked && generated === source.value);
    const pair = $("watch").value.split(/[ \t]+/);
    if (
      pair.length !== 2 ||
      !/^[1-9][0-9]{0,8}$/.test(pair[0]) ||
      !/^[A-Z][A-Z0-9]{1,14}-[0-9]{1,8}$/.test(pair[1])
    )
      return verdict(
        "hold",
        "관심 상품을 확인하세요",
        detail + ". 상품 번호와 SKU를 공백으로 구분해 입력하세요.",
      );
    const index = items.findIndex(
      ([id, sku]) => id === Number(pair[0]) && sku === pair[1],
    );
    if (index < 0)
      return verdict(
        "hold",
        "일치하는 상품 없음",
        detail + ". 같은 행에서 상품 번호와 SKU가 모두 일치해야 합니다.",
      );
    verdict(
      "found",
      "관심 상품을 찾았어요",
      detail +
        " 중 " +
        (index + 1) +
        "번째 행이 일치합니다. 쿠폰 사용 가능 여부는 아직 확인하지 않았습니다.",
      code,
    );
  }

  function setSource(value, origin, pasted = false) {
    manual = pasted;
    if (!pasted) source.value = value;
    $("origin").textContent = origin;
    $("copy-note").textContent = "";
    read();
  }

  function resetApproval() {
    approve.checked = false;
    make.disabled = true;
    generated = null;
    note.textContent = "";
    note.className = "";
  }

  for (const input of document.querySelectorAll(
    "#seller input:not(#approve),#products",
  ))
    input.addEventListener("input", () => {
      resetApproval();
      if (!manual) setSource("", "");
    });
  approve.addEventListener("change", () => {
    make.disabled = !approve.checked;
    if (!approve.checked) {
      resetApproval();
      if (!manual) setSource("", "");
    }
  });

  function load(n) {
    resetApproval();
    const coupon = n ? "BEAM3172" : "";
    const time = n
      ? new Date(Date.now() + (7 * 24 + 9) * 3600000)
          .toISOString()
          .slice(0, 10) + " 23:59:59"
      : "";
    const products = (
      n === 3
        ? ["123 BEAM-17", "184 MINT-32", "205 TEA-7"]
        : Array.from({ length: n }, (_, i) =>
            i === 122 ? "123 BEAM-17" : i + 1 + " TEA-" + (i + 1),
          )
    ).join("\n");
    $("code").value = coupon;
    $("time").value = time.replace(" ", "T");
    $("products").value = products;
    $("marked").checked = true;
    $("watch").value = n ? "123 BEAM-17" : "";
    // Only these built-in synthetic fixtures are public by construction.
    setSource(
      n ? build({ approved: true, coupon, time, products, marked: true }) : "",
      n ? "가상 매장 예시" : "",
    );
  }

  $("small").onclick = () => load(3);
  $("large").onclick = () => load(442);
  $("clear").onclick = () => {
    load(0);
    $("code").focus();
  };
  make.onclick = () => {
    const wall = $("time").value.replace("T", " ");
    try {
      const html = build({
        approved: approve.checked,
        coupon: $("code").value,
        time: wall.length === 16 ? wall + ":00" : wall,
        products: $("products").value,
        marked: $("marked").checked,
      });
      const board = parse(html);
      if (!board || board.end * 1000 - Date.now() < 600)
        throw Error("미래의 사용 기한을 입력하세요.");
      generated = html;
      setSource(html, "작성한 공지");
      note.className = "";
      note.textContent =
        "상품 " +
        board.items.length +
        "개를 담았습니다. 검산 결과와 원문을 확인하세요.";
      source.focus();
    } catch (error) {
      note.className = "error";
      note.textContent = error.message;
    }
  };
  $("watch").addEventListener("input", read);
  source.addEventListener("input", () => {
    resetApproval();
    setSource("", source.value ? "직접 입력한 본문" : "", true);
  });
  copy.onclick = async () => {
    read();
    if (copy.disabled) return;
    const html = generated;
    try {
      await navigator.clipboard.writeText(html);
      if (html === generated)
        $("copy-note").textContent = "공지 HTML을 복사했습니다.";
    } catch {
      if (html !== generated) return;
      source.focus();
      source.select();
      $("copy-note").textContent =
        "본문을 선택했습니다. 기기의 복사 기능을 사용하세요.";
    }
  };
  load(3);
}
