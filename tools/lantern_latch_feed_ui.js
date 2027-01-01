"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const text = (id, value) => {
    $(id).textContent = value;
  };
  const elem = (tag, label) => {
    const el = document.createElement(tag);
    el.textContent = label;
    return el;
  };
  const krw = (n) => n.toLocaleString("ko-KR") + "원";
  const examples = [4000, 5001, 3000, 5000].map(
    (fee, i) =>
      [
        "id,price,availability,shipping",
        "LOC01,95000 KRW,in_stock,KR:::" + fee + " KRW",
        "BAG02," +
          [121000, 112000, 106000, 99000][i] +
          " KRW,in_stock,KR:::0 KRW",
        "CUP03,18000 KRW,in_stock,KR:::3000 KRW",
        "PEN04,30000 KRW,in_stock,",
      ]
        .map(
          (line, n) =>
            line +
            "," +
            (n ? "2026-05-07T17:0" + i + ":00+09:00" : "observed_at"),
        )
        .join("\r\n") + "\r\n",
  );
  let generation = 0,
    files = [],
    products = [],
    current = [],
    series = "",
    preferred = "",
    selected = null;
  function download(name, content, type) {
    const a = document.createElement("a");
    const url = URL.createObjectURL(new Blob([content], { type }));
    a.download = name;
    a.href = url;
    a.rel = "noopener";
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 20000);
  }
  $("kit").onclick = () =>
    download(
      "OfferWatch-Latch.zip",
      Uint8Array.from(atob(embeddedKit), (c) => c.charCodeAt(0)),
      "application/zip",
    );
  examples.forEach((data, i) => {
    const b = elem("button", "예시 " + (i + 1) + "번 CSV ↓");
    b.className = "soft";
    b.onclick = () =>
      download("example-0" + (i + 1) + ".csv", data, "text/csv");
    $("templates").append(b);
  });
  for (const [id, key, name, type] of [
    ["json", "publicJson", "public.json", "application/json"],
    ["html", "publicHtml", "public.html", "text/html"],
    ["private", "watchJson", "watch.json", "application/json"],
  ]) {
    $(id).onclick = () => {
      if (selected && !selected.reason) download(name, selected[key], type);
    };
  }
  $("catalog").onclick = () => {
    if (current.some((p) => !p.reason))
      download(
        "catalog.jsonl",
        LatchFeed.catalog(current),
        "application/x-ndjson",
      );
  };
  $("watches").onclick = () => {
    text("watchError", "");
    try {
      const data = LatchFeed.watches(current, $("wishlist").value);
      download("watches.jsonl", data, "application/x-ndjson");
    } catch (e) {
      text("watchError", e.message);
    }
  };
  $("wishlist").oninput = () => text("watchError", "");
  $("add").onclick = () => {
    if (!selected) return;
    text("watchError", "");
    const old = $("wishlist").value.replace(/\n$/, "");
    const next = (old ? old + "\n" : "") + selected.id + " " + $("cap").value;
    try {
      LatchFeed.watches(current, next);
      $("wishlist").value = next;
    } catch (e) {
      text("watchError", e.message);
    }
  };
  const followCmd = "python3 -I -B OfferWatch-Latch.zip follow ";
  let anchors = null,
    linkToken = 0,
    updated = null;
  function fingerprints(texts) {
    return Promise.all(
      [texts[0], texts.at(-1)].map(LatchChain.fingerprint),
    ).catch(() => null);
  }
  function resetChain() {
    linkToken++;
    updated = null;
    $("continued").hidden = true;
    $("previous").value = "";
    $("seller").disabled = false;
    $("fresh").hidden = false;
    for (const id of ["linked", "nextCommand", "finishNext", "linkError"])
      text(id, "");
  }
  function binary(name, content) {
    download(name, content, "application/json");
  }
  $("baseline").onclick = () => {
    if (selected) binary("first.json", LatchChain.first(selected));
  };
  $("seller").onclick = async () => {
    const token = linkToken;
    const pair = await anchors;
    if (token !== linkToken || !selected) return;
    if (!pair) {
      text("linkError", "현재 브라우저에서 파일을 식별할 수 없습니다.");
      return;
    }
    binary(
      "seller-" + selected.totals.length + ".json",
      LatchChain.start(selected, pair[1]),
    );
  };
  $("previous").onchange = async () => {
    const file = $("previous").files[0];
    resetChain();
    if (!file || !selected) return;
    const token = linkToken;
    try {
      if (file.size > 4096) throw new Error();
      const raw = new TextDecoder("utf-8", {
        fatal: true,
        ignoreBOM: true,
      }).decode(await file.arrayBuffer());
      const hashes = await anchors;
      if (token !== linkToken || !selected) return;
      updated = LatchChain.extend(raw, selected, ...hashes);
      const n = updated.seq;
      text("linked", selected.id + " · " + n + "번째 기록까지 연결했습니다.");
      text(
        "nextCommand",
        followCmd + "sync my.db " + n + " < next-" + n + ".json",
      );
      text("finishNext", followCmd + "ack my.db " + n);
      $("fresh").hidden = true;
      $("continued").hidden = false;
      $("seller").disabled = true;
    } catch {
      if (token === linkToken)
        text(
          "linkError",
          "이력을 연결하지 못했습니다. 판매자 파일, 상품 ID, 이전 마지막 원본과 현재 첫 원본이 같은지 확인하세요.",
        );
    }
  };
  $("nextBoard").onclick = () => {
    if (updated) binary("next-" + updated.seq + ".json", updated.publicJson);
  };
  $("nextSeller").onclick = () => {
    if (updated) binary("seller-" + updated.seq + ".json", updated.seller);
  };
  function resetDetail() {
    resetChain();
    selected = null;
    $("add").disabled = true;
    $("exports").hidden = true;
    for (const id of [
      "publicText",
      "privateText",
      "expected",
      "selected",
      "why",
      "decision",
      "trail",
    ])
      text(id, "");
  }
  function detail() {
    resetDetail();
    const row = current[$("item").selectedIndex];
    if (!row) return;
    preferred = row.id;
    if (row.reason) {
      text("decision", row.issueAt + "번 파일에서 비교 보류");
      text("why", LatchFeed.reasons[row.reason]);
      return;
    }
    selected = row;
    $("add").disabled = false;
    const { id, prices, fees, totals, origin } = row;
    const cap = Number($("cap").value);
    const end = totals.at(-1);
    if (origin) {
      const i = origin - 1;
      const cause =
        prices[i] === prices[i - 1]
          ? "배송비가 내려"
          : fees[i] === fees[i - 1]
            ? "상품가가 내려"
            : "상품가와 배송비가 바뀌어";
      text(
        "decision",
        origin +
          "번째 파일에서 " +
          cause +
          " " +
          krw(totals[i]) +
          "이 됐습니다.",
      );
      text(
        "why",
        (!row.latestOnly ? "처음과 끝만 보면 놓칩니다. " : "") +
          (!row.lastTwo ? "최근 두 합계도 모두 예산 이내입니다. " : "") +
          "마지막 합계는 " +
          krw(end) +
          "입니다.",
      );
    } else {
      text(
        "decision",
        end > cap
          ? "마지막 합계가 예산을 넘습니다."
          : "모든 관측 시점에 예산 안이었습니다.",
      );
      text("why", "새로 확인할 가격 하락이 없습니다.");
    }
    totals.forEach((sum, i) => {
      const li = elem("li", "");
      const entered = origin === i + 1;
      li.className = sum > cap ? "over" : entered ? "enter" : "inside";
      li.append(
        elem(
          "span",
          i +
            1 +
            " · " +
            (entered ? "재확인" : sum > cap ? "예산 초과" : "예산 이내"),
        ),
        elem("strong", krw(sum)),
        elem("small", "상품 " + krw(prices[i])),
        elem("small", "배송 " + krw(fees[i])),
      );
      $("trail").append(li);
    });
    text("selected", "선택 상품 · " + id);
    text("privateText", row.watchJson);
    text("publicText", row.publicJson);
    text(
      "expected",
      origin
        ? "예상 결과는 recheck, origin " +
            origin +
            "입니다. 이 상품의 " +
            origin +
            "번째 기록부터 다시 확인하세요."
        : "예상 결과는 no_entry입니다. 새 재확인 후보가 없습니다.",
    );
    text(
      "startCommand",
      followCmd +
        "init my.db watch.json 1 < first.json\n" +
        followCmd +
        "sync my.db " +
        totals.length +
        " < public.json",
    );
    text("completeCommand", followCmd + "ack my.db " + totals.length);
    $("bridge").hidden = !LatchChain.dated(row);
    $("undated").hidden = LatchChain.dated(row);
    $("exports").hidden = false;
  }
  function hide() {
    current = [];
    resetDetail();
    $("report").hidden = true;
    $("multi").hidden = true;
    text("catalogCount", "");
    text("watchError", "");
    for (const id of ["error", "hits", "lost", "held", "item"]) text(id, "");
  }
  function render() {
    hide();
    if (!products.length) return;
    try {
      const input = $("cap").value;
      const cap = /^[1-9]\d{0,11}$/.test(input) ? Number(input) : 0;
      current = LatchFeed.score(products, cap, series);
      const rank = (p) => (p.origin ? 0 : p.reason ? 2 : 1);
      current.sort((a, b) => rank(a) - rank(b));
      const hits = current.filter((p) => p.origin);
      text("hits", hits.length + "개");
      text("lost", hits.filter((p) => !p.latestOnly).length + "개");
      text("held", current.filter((p) => p.reason).length + "개");
      for (const row of current) {
        const opt = elem(
          "option",
          row.id + " · " + ["재확인", "새 진입 없음", "보류"][rank(row)],
        );
        opt.value = row.id;
        $("item").append(opt);
      }
      if (current.some((p) => p.id === preferred)) $("item").value = preferred;
      $("report").hidden = false;
      const usable = current.filter((p) => !p.reason).length;
      text(
        "catalogCount",
        "전체 " +
          current.length +
          "개 중 " +
          usable +
          "개를 저장합니다. 보류된 상품은 빠집니다.",
      );
      $("multi").hidden = !usable;
      detail();
    } catch (e) {
      hide();
      text("error", e.message);
    }
  }
  function reset() {
    ++generation;
    products = [];
    series = "";
    preferred = "";
    anchors = null;
    $("wishlist").value = "";
    $("multi").open = false;
    hide();
    $("queue").hidden = files.length === 0;
    $("confirm").checked = false;
    $("confirm").disabled = files.length < 2;
    $("run").disabled = true;
    $("files").value = "";
    text("order", "");
    text(
      "source",
      files.length
        ? files.length + "장 선택 · 아래에서 순서를 바꿀 수 있습니다."
        : "선택한 파일이 없습니다.",
    );
  }
  function stage() {
    reset();
    files.forEach((file, i) => {
      const li = elem("li", ""),
        row = elem("div", "");
      row.className = "file";
      row.append(
        elem(
          "span",
          file.name.replace(
            /[\x00-\x1f\u200b-\u200f\u202a-\u202e\u2066-\u2069]/gu,
            "�",
          ),
        ),
      );
      for (const [label, description, delta] of [
        ["↑", "위로", -1],
        ["↓", "아래로", 1],
        ["삭제", "삭제", 0],
      ]) {
        const button = elem("button", label);
        button.className = delta ? "soft" : "plain";
        button.setAttribute("aria-label", i + 1 + "번 파일 " + description);
        button.disabled = !files[i + delta];
        button.onclick = () => {
          files.splice(i, 1);
          if (delta) files.splice(i + delta, 0, file);
          stage();
          (
            $("order").children[i + delta]?.querySelector("button:enabled") ||
            $("open")
          ).focus();
        };
        row.append(button);
      }
      li.append(row);
      $("order").append(li);
    });
  }
  $("open").onclick = () => $("files").click();
  $("files").onchange = () => {
    const batch = Array.from($("files").files);
    if (!batch.length) return;
    if (files.length + batch.length > LatchFeed.maxFiles) {
      stage();
      text(
        "error",
        "새 파일은 추가되지 않았습니다. 33장까지 비교할 수 있습니다.",
      );
      return;
    }
    files.push(...batch);
    stage();
  };
  $("confirm").onchange = () => {
    ++generation;
    products = [];
    hide();
    $("run").disabled = !$("confirm").checked || files.length < 2;
    text(
      "source",
      files.length +
        "장 선택 · " +
        (files.length < 2
          ? "한 장 이상 더 넣어 주세요."
          : "순서를 확인하고 비교하세요."),
    );
  };
  $("run").onclick = async () => {
    if (!$("confirm").checked || files.length < 2) return;
    const token = ++generation,
      batch = files.slice();
    products = [];
    hide();
    const input = [];
    $("run").disabled = true;
    text("source", "이 기기에서 읽는 중…");
    try {
      if (
        batch.some((f) => f.size > LatchFeed.limit) ||
        batch.reduce((n, f) => n + f.size, 0) > 4 * LatchFeed.limit
      )
        throw new Error("파일당 4 MiB, 전체 16 MiB까지 가능합니다.");
      for (const file of batch) {
        let value;
        try {
          value = new TextDecoder("utf-8", {
            fatal: true,
            ignoreBOM: true,
          }).decode(await file.arrayBuffer());
        } catch {
          throw new Error(
            input.length + 1 + "번 파일을 UTF-8로 읽을 수 없습니다.",
          );
        }
        if (token !== generation) return;
        input.push(value);
      }
      series =
        "Local" +
        Array.from(crypto.getRandomValues(new Uint8Array(12)), (n) =>
          n.toString(16).padStart(2, "0"),
        ).join("");
      products = LatchFeed.read(input);
      anchors = fingerprints(input);
      text(
        "source",
        "내 파일 " +
          files.length +
          "장 · " +
          products.length +
          "개 상품 · 예산을 바꾸면 다시 계산됩니다.",
      );
      render();
    } catch (e) {
      if (token !== generation) return;
      text("source", "비교를 완료하지 못했습니다.");
      text("error", e.message);
    } finally {
      if (token === generation) $("run").disabled = false;
    }
  };
  $("example").onclick = () => {
    files = [];
    reset();
    series = "FeedExample";
    $("cap").value = "100000";
    products = LatchFeed.read(examples);
    anchors = fingerprints(examples);
    text("source", "가상 예시 4장 · 상품 4개 · 예산을 바꾸면 다시 계산됩니다.");
    render();
  };
  $("clear").onclick = () => {
    files = [];
    reset();
    $("cap").value = "";
    $("open").focus();
  };
  $("cap").oninput = render;
  $("item").onchange = detail;
  $("example").click();
})();
