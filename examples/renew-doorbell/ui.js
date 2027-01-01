"use strict";
const DoorbellReplay = (() => {
  const names = {
    clear: "정상",
    gap: "첫 신호 누락",
    late: "신호 지연",
    steady: "계속 할인",
    off: "동의 없음",
    stock: "품절",
    repeat: "같은 신호 반복",
    blocked: "표시 대기",
    crash: "표시 후 중단",
    queue: "마감 뒤 대기 해제",
  };
  const info = {
    clear:
      "예산을 넘은 102,000원에서 다시 100,000원으로 돌아온 시점의 신호입니다.",
    gap: "재할인 첫 신호가 빠졌습니다. 다음 신호에서는 직전 가격도 현재와 같은 100,000원입니다.",
    late: "다음 신호를 시작 약 940ms 뒤에 넣었습니다. 마감까지 1초가 남지 않습니다.",
    steady: "계속 예산 안에 있던 상품입니다. 다시 알릴 조건이 없습니다.",
    off: "처음부터 알림에 동의하지 않아 검산과 알림을 진행하지 않습니다.",
    stock: "매장 검산 시점에 품절인 경우입니다.",
    repeat:
      "같은 가격표가 다시 도착했습니다. 알림 창이 두 번 열리는지 관찰한 기록입니다.",
    blocked:
      "알림 표시를 시작 800ms까지 대기시켰습니다. 요청 후 화면에 나타나기까지 시간이 걸릴 수 있습니다.",
    crash:
      "알림을 요청한 뒤 서비스 워커를 중단했습니다. 마감 뒤에도 글자가 남는지 보세요.",
    queue:
      "마감 뒤인 1,940ms에 대기 중이던 표시를 풀었습니다. 종료 알람 설정에 따라 결과를 비교하세요.",
  };
  const kinds = {
    now: "현재가만",
    last: "직전 가격 포함",
    both: "이력 요약 포함",
  };
  const labels = {
    off: "동의 없음",
    quiet: "재할인 근거 없음",
    late: "시간 부족",
    requested: "알림 요청",
    cart: "카트 조건 불충족",
  };
  const due = 1800;
  function score(row) {
    let first = -1,
      last = null,
      anchor = null,
      prev = -1,
      length = 0,
      after = 0,
      unknown = 0;
    for (const [i, [t, s]] of row.frames.entries()) {
      if (s === "exact" || s === "wrong") {
        if (first < 0) first = i;
        if (t >= due) {
          last = t - due;
          after++;
        }
      }
      if (s === "unknown") unknown++;
      if (s === "exact" && t < due) {
        if (anchor === null || t - prev > 100) anchor = t;
        length = Math.max(length, t - anchor);
      } else anchor = null;
      prev = t;
    }
    return { first, length, after, last, unknown };
  }
  function mount(data, bundle) {
    const el = (id) => document.getElementById(id),
      scene = el("scene"),
      kind = el("kind"),
      format = el("format"),
      source = el("source"),
      backup = el("backup"),
      frame = el("frame");
    const hasExtra = Boolean(data.extension?.length);
    const shortcuts = {
      normal: "clear",
      missed: "gap",
      waited: "blocked",
      halt: "crash",
    };
    let active;
    const isExt = () => source.value === "extension";
    let revision = 0;
    async function references() {
      const token = ++revision;
      if (!el("reference").open) return;
      try {
        const origin = data.calibration[isExt() ? "extension" : "web"];
        for (const key of ["exact", "wrong"]) {
          const canvas = el(key),
            ctx = canvas.getContext("2d");
          const packed = Uint8Array.from(atob(origin[key]), (v) =>
            v.charCodeAt(0),
          );
          const stream = new Blob([packed])
            .stream()
            .pipeThrough(new DecompressionStream("deflate"));
          const bgr = new Uint8Array(await new Response(stream).arrayBuffer());
          if (token !== revision) return;
          const image = ctx.createImageData(620, 170);
          if (bgr.length !== image.data.length) throw Error();
          for (let i = 0; i < bgr.length; i += 4) {
            image.data[i] = bgr[i + 2];
            image.data[i + 1] = bgr[i + 1];
            image.data[i + 2] = bgr[i];
            image.data[i + 3] = 255;
          }
          ctx.putImageData(image, 0, 0);
          canvas.dataset.source = isExt() ? "extension" : "web";
        }
      } catch {
        for (const key of ["exact", "wrong"]) el(key).style.display = "none";
        el("unsupported").hidden = false;
      }
    }
    el("reference").ontoggle = references;
    const priceMode = (r) =>
      isExt() ? (r.backup ? "종료 알람 켬" : "종료 알람 끔") : kinds[r.kind];
    const asText = (n) => n.toLocaleString("ko-KR") + "ms";
    const target = (r) =>
      !isExt() && ["steady", "off", "stock"].includes(r.scene);
    const line = (tag, cls = "") => {
      const node = document.createElement(tag);
      node.className = cls;
      return node;
    };
    function options(sel, items, preferred) {
      const before = preferred ?? sel.value;
      sel.replaceChildren(
        ...Object.entries(items).map(([k, v]) => new Option(v, k)),
      );
      if (Object.hasOwn(items, before)) sel.value = before;
      sel.disabled = sel.options.length === 1;
    }
    function show(i) {
      frame.value = String(i);
      const [t, state] = active.frames[i],
        late = t >= due,
        displayed = state === "exact" || state === "wrong";
      el("cursor").style.left = (100 * t) / active.frames.at(-1)[0] + "%";
      el("elapsed").textContent =
        asText(t) + " · " + (i + 1) + "/" + active.frames.length;
      el("panel").dataset.state = displayed ? (late ? "stale" : "seen") : state;
      el("label").textContent = {
        blank: "표시된 알림 없음",
        exact: "Mug · 100,000원",
        wrong: "가격이 다른 알림",
        unknown: "판독할 수 없는 표본",
      }[state];
      el("position").textContent =
        t === due
          ? "마감 시점"
          : late
            ? "마감 후 " + asText(t - due)
            : "마감까지 " + asText(due - t);
      frame.setAttribute(
        "aria-valuetext",
        asText(t) + " · " + el("label").textContent,
      );
    }
    function paint(r) {
      const m = score(r),
        frames = r.frames,
        max = frames.at(-1)[0];
      active = r;
      references();
      el("reason").textContent = info[r.scene];
      el("scope").textContent = isExt()
        ? "별도 확장 기능 실험입니다. 종료 알람을 켜면 비서가 중단된 뒤에도 브라우저가 알림 닫기를 다시 시도할 수 있습니다."
        : "탭을 닫고 웹 서비스 워커를 정지한 뒤 개발 도구로 푸시 이벤트를 넣었습니다. 같은 상품을 검산할 기회는 한 번입니다.";
      el("duration").textContent = asText(m.length);
      el("duration").classList.toggle("warn", !target(r) && m.length < 1000);
      el("passed").textContent = target(r)
        ? m.first < 0
          ? "알림 제외 대상 · 표시 없음"
          : "대상 밖 표시"
        : m.length >= 1000
          ? "1초 이상 관측"
          : "1초 미만 관측";
      el("stale").textContent = m.after
        ? "표본 " + m.after + "개"
        : "관측되지 않음";
      el("stale").classList.toggle("warn", m.after > 0);
      el("tail").textContent = m.after
        ? "마감 후 " + asText(m.last) + "에도 표시"
        : "관측 종료 · " + asText(max);
      const pieces = [];
      if (!isExt()) {
        pieces.push(
          "신호 입력 " + asText(r.result.sent - r.start),
          "워커 재시작 " + asText(r.result.woke - r.start),
          labels[r.result.status] + " " + asText(r.result.at - r.start),
          "검산 " + r.calls.length + "회",
        );
        if (r.stopped !== null)
          pieces.push("워커 중단 " + asText(r.stopped - r.start));
      }
      pieces.push(
        m.first < 0
          ? "표시 관측 없음"
          : "첫 표시 " + asText(frames[m.first][0]),
      );
      if (m.unknown) pieces.push("판독 불가 " + m.unknown + "개");
      el("details").textContent = pieces.join(" · ");
      frame.max = String(frames.length - 1);
      el("cut").style.left = (100 * due) / max + "%";
      const dots = document.createDocumentFragment();
      for (const [t, s] of frames)
        if (s !== "blank") {
          const marker = line(
            "i",
            s === "unknown" ? "unknown" : t >= due ? "stale" : "",
          );
          marker.style.left = (100 * t) / max + "%";
          dots.append(marker);
        }
      el("dots").replaceChildren(dots);
      const deadline = frames.findIndex(([at]) => at >= due);
      el("first").disabled = m.first < 0;
      el("first").onclick = () => show(m.first);
      el("deadline").onclick = () => show(deadline);
      el("end").onclick = () => show(frames.length - 1);
      show(m.after ? deadline : m.first >= 0 ? m.first : deadline);
    }
    function refresh(want = {}) {
      const ext = isExt(),
        rows = ext ? data.extension : data.samples;
      el("kindBox").hidden = ext;
      el("backupBox").hidden = !ext;
      options(
        scene,
        Object.fromEntries(
          Object.entries(names).filter(([k]) =>
            rows.some((r) => r.scene === k),
          ),
        ),
        want.scene,
      );
      const group = rows.filter((r) => r.scene === scene.value);
      const field = ext ? backup : kind;
      const key = (r) => String(ext ? r.backup : r.kind);
      const byOption = Object.fromEntries(
        group.map((r) => [key(r), priceMode(r)]),
      );
      options(field, byOption, want.option);
      const selected = group.filter((r) => key(r) === field.value);
      options(
        format,
        Object.fromEntries(
          selected.map((r) => [
            r.html ? "html" : "json",
            r.html ? "HTML 표" : "JSON",
          ]),
        ),
        want.format,
      );
      const r = selected.find((q) => q.html === (format.value === "html"));
      paint(r);
      for (const [id, k] of Object.entries(shortcuts))
        el(id).setAttribute("aria-pressed", String(!ext && scene.value === k));
      const peers = el("peers");
      peers.replaceChildren();
      for (const item of group
        .slice()
        .sort((a, b) => Number(b.html) - Number(a.html))) {
        const m = score(item),
          block = line("div", "row" + (item === r ? " selected" : ""));
        const title = line("strong"),
          result = line("span");
        title.textContent =
          (item.html ? "HTML" : "JSON") + " · " + priceMode(item);
        result.textContent =
          asText(m.length) +
          " · " +
          (m.after ? "마감 뒤 " + m.after + "개" : "마감 뒤 표시 없음");
        block.append(title, result);
        peers.append(block);
      }
    }
    for (const [id, k] of Object.entries(shortcuts))
      el(id).onclick = () => {
        source.value = "web";
        refresh({ scene: k, option: "both" });
      };
    frame.oninput = () => show(frame.valueAsNumber);
    el("sourceBox").hidden = !hasExtra;
    for (const control of [kind, backup, format, scene])
      control.onchange = () => refresh();
    source.onchange = () =>
      refresh({ scene: "crash", option: isExt() ? "true" : "both" });
    el("kit").hidden = !bundle;
    el("kitInfo").hidden = !bundle;
    el("kit").onclick = () => {
      if (!bundle) return;
      const link = line("a");
      link.href = URL.createObjectURL(
        new Blob([Uint8Array.from(atob(bundle), (x) => x.charCodeAt(0))], {
          type: "application/zip",
        }),
      );
      link.download = "OfferWatch-Doorbell.zip";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 20000);
    };
    refresh({ scene: "clear", option: "both", format: "html" });
  }
  return { score, mount };
})();
if (typeof module === "object") module.exports = DoorbellReplay;
else DoorbellReplay.mount(data, bundle);
