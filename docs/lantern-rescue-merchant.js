"use strict";

const rescueMerchant = (() => {
  const sample = [
    "shop,ID,post_status,discount_type,limit_usage_to_x_items,expires_at\ntea-demo,719,publish,fixed_product,2,2026-12-28T22:00:00+09:00",
    "shop,ID,status,operation,limit_usage_to_x_items,scheduled_at\ntea-demo,719,scheduled,limit_only,unlimited,2026-12-28T20:00:00+09:00",
    "shop,ID,approved,old_limit,new_limit,scheduled_at,revisit_at,expires_at\ntea-demo,719,yes,2,unlimited,2026-12-28T11:00:00Z,2026-12-28T20:00:05+09:00,2026-12-28T13:00:00Z",
  ];
  const requireOk = (ok, message = "검사용 CSV의 열과 값을 확인하세요.") => {
    if (!ok) throw Error(message);
  };
  function instant(s) {
    // Zone is required. Date.parse alone silently normalizes the 31st of April.
    requireOk(
      /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))$/.test(
        s,
      ) && !s.endsWith("-00:00"),
      "날짜와 시간대 표기를 확인하세요.",
    );
    const civil = s.slice(0, 19);
    const date = new Date(civil + "Z");
    requireOk(
      Number.isFinite(date.getTime()) &&
        date.toISOString().slice(0, 19) === civil,
      "실제 달력에 있는 시각을 입력하세요.",
    );
    const stamp = Date.parse(s);
    requireOk(stamp >= 1e12 && stamp < 1e13);
    return stamp;
  }
  function number(s) {
    requireOk(
      /^[1-9][0-9]{0,18}$/.test(s) && BigInt(s) < 2n ** 63n,
      "쿠폰 번호와 개수를 확인하세요. 한도 해제는 두 파일 모두 unlimited로 명시해야 합니다.",
    );
    return BigInt(s);
  }
  function read(v, i) {
    requireOk(
      typeof v === "string" && new TextEncoder().encode(v).length <= 4096,
    );
    const lines = v
      .replace(/^\uFEFF/, "")
      .replaceAll("\r\n", "\n")
      .replace(/\n$/, "")
      .split("\n");
    requireOk(
      lines.length === 2 && lines.every((l) => /^[ -~]+$/.test(l)),
      "각 입력에는 머리글과 자료 한 줄만 필요합니다.",
    );
    const [names, values] = lines.map((l) =>
      l.split(",").map((field) => {
        if (/^"[^"]*"$/.test(field)) return field.slice(1, -1);
        requireOk(!field.includes('"'));
        return field;
      }),
    );
    requireOk(
      names.join(",") === sample[i].split("\n")[0] &&
        values.length === names.length,
    );
    const rec = Object.fromEntries(names.map((key, k) => [key, values[k]]));
    requireOk(/^[a-z][a-z0-9-]{0,31}$/.test(rec.shop));
    number(rec.ID);
    return rec;
  }
  function check(files, now) {
    requireOk(
      Array.isArray(files) &&
        files.length === 3 &&
        Number.isSafeInteger(now) &&
        now >= 1e12 &&
        now < 1e13,
    );
    const [state, change, approval] = files.map(read);
    requireOk(
      [change, approval].every(
        (v) => state.shop === v.shop && state.ID === v.ID,
      ),
      "세 자료의 매장과 쿠폰이 같아야 합니다.",
    );
    requireOk(approval.approved === "yes", "시각 공개 승인이 필요합니다.");
    requireOk(
      state.post_status === "publish" &&
        state.discount_type === "fixed_product" &&
        change.status === "scheduled" &&
        change.operation === "limit_only",
      "게시 중인 상품별 정액 쿠폰의 개수 변경 예약만 다룹니다.",
    );
    const from = state.limit_usage_to_x_items,
      to = change.limit_usage_to_x_items;
    requireOk(
      from === approval.old_limit && to === approval.new_limit,
      "변경 전후 개수와 승인이 일치하지 않습니다.",
    );
    const old = number(from);
    requireOk(
      to === "unlimited" || number(to) > old,
      "기존보다 할인 개수가 늘어야 합니다.",
    );
    const start = instant(change.scheduled_at),
      end = instant(state.expires_at),
      at = instant(approval.revisit_at);
    requireOk(
      start === instant(approval.scheduled_at) &&
        end === instant(approval.expires_at),
      "예약 또는 만료 시각과 승인이 다릅니다.",
    );
    requireOk(
      now < start && start <= at && at <= end - 600,
      "현재와 예약, 재확인, 만료 시각의 순서를 확인하세요.",
    );
    return {
      start,
      at,
      html: "<p>다시 확인할 시각 " + at + "밀리초 (Unix) · 할인 미확정</p>",
      json: '<pre>{"revisit_ms":' + at + "}</pre>",
      supported: from === "2" && to === "unlimited",
    };
  }
  return { sample, instant, check };
})();
if (typeof module !== "undefined") module.exports = rescueMerchant;

if (typeof document !== "undefined") {
  const el = (id) => document.getElementById(id);
  const fields = ["state", "change", "approval"].map(el);
  let demo = false,
    deadline = 0,
    alarm;
  const wipe = (msg = "입력 내용을 대조하세요.") => {
    clearTimeout(alarm);
    deadline = 0;
    el("line-html").textContent = "";
    el("line-json").textContent = "";
    el("advice").hidden = true;
    el("notice").textContent = msg;
  };
  const expire = () => {
    clearTimeout(alarm);
    if (!deadline || demo) return;
    const left = deadline - Date.now();
    if (left <= 0) wipe("예약 시각이 지났습니다. 현재 설정을 다시 확인하세요.");
    else alarm = setTimeout(expire, Math.min(left, 60000));
  };
  const preview = () => {
    wipe();
    try {
      const rec = rescueMerchant.check(
        fields.map((f) => f.value),
        demo ? rescueMerchant.instant("2026-12-28T19:00:00+09:00") : Date.now(),
      );
      const mode = demo
        ? "예제 시각으로 재현했습니다. "
        : "기기 시계로 확인했습니다. ";
      el("notice").textContent =
        mode +
        (rec.supported
          ? "할인 개수와 시각이 승인과 일치합니다."
          : "일정만 일치합니다. 현재 실험용 쿠폰 판독기는 두 개에서 한도 해제로 바뀌는 경우를 지원합니다.");
      el("line-html").textContent = rec.html;
      el("line-json").textContent = rec.json;
      deadline = rec.start;
      el("advice").hidden = false;
      expire();
    } catch (e) {
      wipe(e.message);
    }
  };
  const switchMode = (useSample) => {
    demo = useSample;
    wipe();
    fields.forEach((field, i) => {
      field.value = demo ? rescueMerchant.sample[i] : "";
      field.readOnly = demo;
      field.placeholder = rescueMerchant.sample[i].split("\n")[0];
    });
    el("seller-mode").textContent = demo
      ? "예제 전용 · 2026년 12월 28일 오후 7시 한국 시각"
      : "내 자료 · 기기 현재 시각";
    if (demo) preview();
    else fields[0].focus();
  };
  fields.forEach((f) =>
    f.addEventListener("input", () =>
      wipe("자료가 바뀌었습니다. 다시 대조하세요."),
    ),
  );
  el("use-example").addEventListener("click", () => switchMode(true));
  el("use-local").addEventListener("click", () => switchMode(false));
  el("inspect").addEventListener("click", preview);
  document.addEventListener("visibilitychange", expire);
  window.addEventListener("pageshow", expire);
  switchMode(true);
}
