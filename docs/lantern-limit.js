// A strict, single-paragraph exercise. Never parse pasted markup as a document.
(() => {
  "use strict";

  const defaults = {
    2: "이번 주문에서 할인은 두 개까지만 적용됩니다.",
    0: "이번 주문에서 대상 상품은 수량 제한 없이 모두 할인됩니다.",
  };
  const standard = { 2: "할인 적용은 최대 2개", 0: "대상 전부 할인" };

  function checkLimit(limit) {
    if (limit !== 0 && limit !== 2)
      throw new RangeError("할인 개수를 확인하세요.");
  }

  function receipt(limit) {
    checkLimit(limit);
    const subtotal = 104200 * 2 + 104300;
    const units = limit === 0 ? 3 : 2;
    const discount = units * 5000;
    const total = subtotal - discount;
    return { subtotal, units, discount, total, over: total - 297700 };
  }

  function wordingError(text) {
    if (
      typeof text !== "string" ||
      !text ||
      text.length > 320 ||
      [...text].length > 160
    )
      return "문구를 1자에서 160자 사이로 입력하세요.";
    if (/[<>&'"\p{C}]/u.test(text) || /\p{Z}/u.test(text.replaceAll(" ", "")))
      return "꺾쇠, 앰퍼샌드, 따옴표, 제어 문자, 특수 공백과 줄바꿈은 쓸 수 없습니다.";
    return text.trim() === text ? "" : "문구 앞뒤의 공백을 지워 주세요.";
  }

  function draft({ limit, mode, text, confirmed }) {
    checkLimit(limit);
    if (!["default", "custom", "standard"].includes(mode))
      throw new RangeError("문구 형식을 확인하세요.");
    const body =
      mode === "custom"
        ? text
        : (mode === "standard" ? standard : defaults)[limit];
    const error = wordingError(body);
    if (error || (mode === "custom" && confirmed !== true)) {
      return { body, error, line: "" };
    }
    const attribute = mode === "standard" ? "" : ` data-ow-limit="${limit}"`;
    return { body, error, line: `<p${attribute}>${body}</p>` };
  }

  function compare(saved, settings) {
    const expected = draft(settings);
    if (saved === "") return "empty";
    if (typeof saved !== "string" || saved.length > 350) return "invalid";
    const match = /^<p(?: data-ow-limit="([02])")?>(.*)<\/p>$/u.exec(saved);
    if (!match || wordingError(match[2])) return "invalid";
    if (!expected.line) return "pending";
    if (saved === expected.line) return "same";
    const [, attribute, body] = match;
    if (settings.mode === "standard")
      return attribute === undefined ? "body" : "extra";
    if (attribute === undefined) return "missing";
    if (attribute === String(settings.limit)) return "body";
    return body === expected.body ? "attribute" : "both";
  }

  if (typeof module !== "undefined" && module.exports) {
    module.exports = { receipt, wordingError, draft, compare };
    return;
  }

  const byId = (id) => document.getElementById(id);
  const selected = (name) =>
    document.querySelector(`input[name="${name}"]:checked`).value;
  const won = (n) => n.toLocaleString("ko-KR") + "원";
  const custom = byId("custom");
  const confirm = byId("confirm");
  const saved = byId("saved");
  const output = byId("line");
  const examples = byId("examples");
  const messages = {
    empty: [
      "대조할 한 줄을 기다리고 있어요.",
      "아래 예시로도 실습할 수 있습니다.",
    ],
    invalid: [
      "허용하지 않는 형식입니다.",
      "태그나 속성을 더 넣지 말고 이 화면에서 만든 p 문단 한 줄만 붙여넣으세요. 문구 길이와 금지 문자도 확인하세요.",
    ],
    pending: [
      "현재 문구를 먼저 확인하세요.",
      "자유 문구를 완성한 뒤 현재 할인 개수와 뜻이 맞는지 직접 확인하세요.",
    ],
    same: [
      "현재 만든 한 줄과 일치합니다.",
      "문자열만 대조했습니다. 실제 쿠폰 설정과 문구의 의미는 직접 확인하세요.",
    ],
    missing: [
      "할인 개수 속성이 빠졌습니다.",
      "편집기가 속성을 지웠는지 확인하세요. 속성을 쓰기 어렵다면 표준 문구를 선택해 다시 만드세요.",
    ],
    extra: [
      "표준 문구에는 속성이 필요 없습니다.",
      "표준 문구 한 줄을 그대로 사용하거나 속성이 있는 형식을 선택하세요.",
    ],
    attribute: [
      "속성만 현재 설정과 다릅니다.",
      "본문은 같습니다. data-ow-limit 값이 이전 설정으로 남았는지 확인하세요.",
    ],
    body: [
      "공지 본문이 다릅니다.",
      "저장한 문구를 현재 문구와 글자 단위로 대조하세요.",
    ],
    both: [
      "본문과 속성이 모두 다릅니다.",
      "이전 문단이 통째로 남았을 수 있습니다. 현재 설정으로 만든 한 줄을 다시 확인하세요.",
    ],
  };

  function settings() {
    return {
      limit: Number(selected("limit")),
      mode: selected("mode"),
      text: custom.value,
      confirmed: confirm.checked,
    };
  }

  function check() {
    const state = compare(saved.value, settings());
    const [title, detail] = messages[state];
    byId("result").dataset.state = state;
    byId("verdict").textContent = title;
    byId("detail").textContent = detail;
    saved.setAttribute("aria-invalid", String(state === "invalid"));
  }

  function render() {
    const current = settings();
    const { limit, mode } = current;
    const { units, discount, total, over } = receipt(limit);
    byId("discount").textContent = `${units}개 × 5,000원 = ${won(discount)}`;
    byId("total").textContent = won(total);
    byId("gap").textContent = over
      ? `예산 ${won(over)} 초과`
      : "예산에 딱 맞아요";
    byId("meaning").textContent =
      limit === 2 ? "한 주문에 최대 두 개" : "수량 제한 없이 대상 전부";
    byId("custom-panel").hidden = mode !== "custom";
    byId("preview").hidden = mode === "custom";
    const { body, error, line } = draft(current);
    byId("preview").textContent = mode === "custom" ? "" : body;
    byId("error").textContent = error;
    custom.setAttribute("aria-invalid", String(!!error));
    confirm.disabled = !!error;
    output.value = line;
    output.placeholder = line
      ? ""
      : error || "문구의 뜻을 확인하면 한 줄이 만들어집니다.";
    byId("select").disabled = !line;
    byId("selection").textContent = "";
    examples.disabled = !line;
    byId("marked-examples").hidden = mode === "standard";
    check();
  }

  function edit() {
    confirm.checked = false;
    render();
  }
  document.querySelectorAll('input[type="radio"]').forEach((input) => {
    input.addEventListener("change", edit);
  });
  custom.addEventListener("input", edit);
  confirm.addEventListener("change", render);
  saved.addEventListener("input", check);
  byId("select").addEventListener("click", () => {
    output.focus();
    output.select();
    byId("selection").textContent =
      "한 줄을 선택했습니다. 기기의 복사 기능을 사용하세요.";
  });
  examples.addEventListener("click", (event) => {
    const example = event.target.dataset.example;
    if (!example || examples.disabled) return;
    const current = settings();
    const { body, line } = draft(current);
    const other = current.limit === 2 ? 0 : 2;
    const previous = draft({
      limit: other,
      mode: current.mode === "standard" ? "standard" : "default",
    });
    saved.value = {
      current: line,
      attribute: `<p data-ow-limit="${other}">${body}</p>`,
      missing: `<p>${body}</p>`,
      previous: previous.line,
      invalid: "<p><strong>할인 안내</strong></p>",
    }[example];
    check();
  });
  byId("reset").addEventListener("click", () => {
    byId("two").checked = true;
    byId("default").checked = true;
    custom.value = "";
    saved.value = "";
    edit();
    byId("two").focus();
  });
  edit();
})();
