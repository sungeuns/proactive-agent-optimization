// Four synthetic substitutes, one private in-memory grant. No requests or delivery.
(() => {
  "use strict";
  const names = Object.freeze({
    A: "유리 조명",
    B: "도자기 조명",
    C: "나무 조명",
    D: "금속 조명",
  });
  const ids = Object.keys(names);
  const floors = Object.freeze({ A: 104200, B: 96200, C: 94200, D: 89500 });
  const states = {
    new: "새로 적용",
    old: "등록 때부터 적용",
    none: "대상 아님",
    unknown: "적용 여부 불명",
    multiple: "쿠폰 여러 개",
    error: "새 대상 · 카트 오류",
  };
  const isPrice = (p) => Number.isSafeInteger(p) && p > 0 && p <= 999999999;
  function number(value) {
    return typeof value === "string" && /^[1-9][0-9]{0,8}$/.test(value)
      ? Number(value)
      : null;
  }

  // Check the synthetic seller's setup separately from opening a guest cart.
  // A contradictory fixture cannot supply an approved minimum.
  function simulated(id, state, total) {
    const floor = floors[id];
    return Object.freeze({
      state,
      total,
      minimum: isPrice(total) && total >= floor ? floor : null,
    });
  }

  function begin(order, target, limit, guaranteed = false) {
    if (
      !Array.isArray(order) ||
      order.length !== ids.length ||
      !ids.every((id) => order.includes(id)) ||
      !isPrice(target) ||
      typeof guaranteed !== "boolean" ||
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > 4
    ) {
      throw new RangeError(
        "서로 다른 네 상품의 순서와 목표가, 허용 횟수를 확인하세요.",
      );
    }
    const priority = order.slice();
    let used = 0,
      winner = null,
      revoked = false;
    function run(scope, items) {
      const trace = [];
      const start = used;
      const finish = (status) => ({
        status,
        trace,
        winner,
        revoked,
        target,
        limit,
        used,
        remaining: limit - used,
        carts: used - start,
        added: status === "found" ? 1 : 0,
        alerts: winner === null ? 0 : 1,
      });
      if (revoked) return finish("revoked");
      if (winner) return finish("spent");
      if (used === limit) return finish("limit");
      if (scope !== "full") return finish("partial");
      for (const id of priority) {
        const row = items?.[id];
        const state = row?.state;
        if (state === "old" || state === "none") {
          trace.push({ id, reason: state });
          continue;
        }
        if (state !== "new" && state !== "error") {
          const reason = state === "multiple" ? "multiple" : "unknown";
          trace.push({ id, reason });
          return finish(reason);
        }
        if (guaranteed && state === "new") {
          const minimum = row.minimum;
          if (minimum !== floors[id]) {
            trace.push({ id, reason: "invalid" });
            return finish("invalid");
          }
          if (minimum > target) {
            trace.push({ id, reason: "skip", minimum });
            continue;
          }
        }
        if (used === limit) {
          trace.push({ id, reason: "limit" });
          return finish("limit");
        }
        // A guest cart counts even when the result never arrives or cannot be used.
        used++;
        const total = state === "error" ? null : row.total;
        if (!isPrice(total)) {
          trace.push({ id, reason: "error" });
          return finish("error");
        }
        if (total > target) {
          trace.push({ id, reason: "over", total });
          continue;
        }
        winner = Object.freeze({ id, total, rank: priority.indexOf(id) + 1 });
        trace.push({ id, reason: "found", total });
        return finish("found");
      }
      return finish("empty");
    }
    return Object.freeze({
      run,
      revoke() {
        revoked = true;
        return run();
      },
    });
  }

  function move(order, id, rank) {
    if (
      !Array.isArray(order) ||
      order.length !== ids.length ||
      !ids.every((k) => order.includes(k)) ||
      !ids.includes(id) ||
      !Number.isInteger(rank) ||
      rank < 1 ||
      rank > ids.length
    ) {
      throw new RangeError("상품 순서를 확인하세요.");
    }
    const next = order.slice(),
      old = next.indexOf(id);
    [next[old], next[rank - 1]] = [next[rank - 1], next[old]];
    return next;
  }
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { begin, move, names, number, simulated, floors };
    return;
  }

  const $ = (id) => document.getElementById(id);
  const money = (v) => v.toLocaleString("ko-KR") + "원";
  const initial = {
    A: ["new", 104200],
    B: ["old", 96200],
    C: ["new", 94200],
    D: ["new", 89500],
  };
  const explanations = {
    invalid:
      "카트 총액이 비어 있거나 판매자가 보장한 최소 금액보다 낮습니다. 이 상품의 설정을 바로잡고 다시 확인하세요.",
    found:
      "새로 적용되는 쿠폰과 배송비를 반영해 목표가 안에 든 첫 상품입니다. 나머지 상품은 확인하지 않습니다.",
    spent:
      "이미 한 건을 골랐습니다. 남은 횟수가 있어도 더 확인하거나 알리지 않습니다.",
    partial:
      "쿠폰 목록이 일부만 보입니다. 더 앞선 상품을 놓칠 수 있어 카트를 열지 않습니다.",
    multiple:
      "여러 쿠폰이 겹칩니다. 한 장을 임의로 고르거나 다음 순위로 넘어가지 않습니다.",
    unknown:
      "우선순위가 높은 상품의 적용 여부를 확인할 수 없어 여기에서 멈췄습니다.",
    error:
      "카트를 열었지만 총액을 확인하지 못했습니다. 한 번을 사용했고 다음 상품은 확인하지 않습니다.",
    limit:
      "이 위임에서 허용한 카트 횟수를 모두 썼습니다. 다시 확인해도 횟수는 늘어나지 않습니다.",
    revoked:
      "동의를 철회했습니다. 새 목록을 읽거나 카트를 열거나 알림을 추가하지 않습니다.",
    empty:
      "이번에는 조건을 충족하는 새 할인이 없습니다. 남은 횟수가 있으면 다시 확인할 수 있습니다.",
  };
  const titles = {
    invalid: "최소 금액 확인 보류",
    spent: "중복 알림 차단",
    partial: "전체 목록 대기",
    multiple: "쿠폰 선택 보류",
    unknown: "적용 확인 보류",
    error: "카트 확인 보류",
    limit: "허용 횟수 소진",
    revoked: "위임 종료",
    empty: "새 후보 없음",
  };
  const reason = {
    skip: "미리 제외",
    invalid: "금액 불일치",
    over: "목표가 초과",
    found: "한 건 선택",
    limit: "횟수 소진",
    error: "카트 오류",
    old: "기존 할인",
    none: "대상 아님",
    multiple: "복수 후보",
    unknown: "확인 불명",
  };
  let order = ids.slice(),
    grant = null;

  function setupRows() {
    for (const id of ids) {
      $("floor-" + id).textContent = "최소 " + money(floors[id]);
      for (const index of ids.keys())
        $("rank-" + id).add(new Option(index + 1 + "순위", String(index + 1)));
      for (const [value, text] of Object.entries(states))
        $("state-" + id).add(new Option(text, value));
      $("rank-" + id).addEventListener("change", () => {
        order = move(order, id, Number($("rank-" + id).value));
        arrange();
        $("rank-" + id).focus();
        $("tip").textContent =
          "변경한 순서 · " + order.map((k) => names[k]).join(" → ");
      });
    }
  }
  function arrange() {
    for (const [idx, id] of order.entries()) {
      $("rank-" + id).value = String(idx + 1);
      $("items").append($("row-" + id));
    }
  }
  function lock(terminal) {
    $("guarantee").disabled = Boolean(grant);
    $("catalog").dataset.guaranteed = String($("guarantee").checked);
    $("target").disabled = $("limit").disabled = Boolean(grant);
    $("scope").disabled = terminal;
    for (const id of ids) {
      $("rank-" + id).disabled = Boolean(grant);
      $("state-" + id).disabled = terminal;
      $("total-" + id).disabled = terminal || $("state-" + id).value !== "new";
    }
  }
  function clearRows() {
    for (const id of ids) {
      $("row-" + id).dataset.status = "idle";
      $("out-" + id).textContent = "미확인";
    }
  }
  function reset(defaults) {
    grant = null;
    if (defaults) {
      $("guarantee").checked = false;
      order = ids.slice();
      $("scope").value = "full";
      $("target").value = "100000";
      $("limit").value = "3";
      for (const id of ids) {
        $("state-" + id).value = initial[id][0];
        $("total-" + id).value = String(initial[id][1]);
      }
    }
    arrange();
    clearRows();
    lock(false);
    $("summary").dataset.status = "idle";
    $("decision").textContent = "첫 상품부터 확인해 보세요";
    $("details").textContent =
      "쿠폰은 한 장만 적용합니다. 카트에서 목표가를 넘으면 다음 순위를 확인합니다.";
    $("tip").textContent =
      "순위를 바꾸면 두 상품의 자리를 맞바꿉니다. 횟수는 이번 위임 전체에 적용됩니다.";
    $("used").textContent = $("alerts").textContent = "0";
    $("remaining").textContent = $("limit").value;
    $("delta").textContent = "확인 전";
    $("check").textContent = "한 번 확인";
    $("revoke").disabled = false;
  }
  function check(revoke) {
    if (!grant) {
      const target = number($("target").value);
      if (!target && !revoke) {
        $("decision").textContent = "목표가를 확인하세요";
        $("details").textContent =
          "1원부터 999,999,999원까지 숫자만 입력하세요. 카트는 열리지 않았습니다.";
        $("target").focus();
        return;
      }
      grant = begin(
        order,
        target || 1,
        Number($("limit").value),
        $("guarantee").checked,
      );
    }
    const entries = {};
    for (const id of ids)
      entries[id] = {
        get state() {
          return $("state-" + id).value;
        },
        get minimum() {
          return simulated(id, this.state, this.total).minimum;
        },
        get total() {
          return number($("total-" + id).value);
        },
      };
    const result = revoke
      ? grant.revoke()
      : grant.run($("scope").value, entries);
    const { status, winner } = result;
    const terminal =
      result.revoked || Boolean(winner) || result.remaining === 0;
    lock(terminal);
    clearRows();
    for (const step of result.trace) {
      $("row-" + step.id).dataset.status = step.reason;
      $("out-" + step.id).textContent = reason[step.reason];
    }
    if (winner && status === "spent") {
      $("row-" + winner.id).dataset.status = "found";
      $("out-" + winner.id).textContent = "선택 완료";
    }
    $("summary").dataset.status = status;
    $("decision").textContent =
      status === "found"
        ? winner.rank + "순위 " + names[winner.id] + " · " + money(winner.total)
        : titles[status];
    $("details").textContent = explanations[status];
    const skipped = result.trace.filter(
      (step) => step.reason === "skip",
    ).length;
    if (skipped)
      $("details").textContent +=
        " 최소 금액이 목표가를 넘은 상품 " +
        skipped +
        "개는 카트를 열지 않았습니다.";
    $("delta").textContent =
      "이번 확인 · 카트 " +
      result.carts +
      "회 · 모의 알림 " +
      result.added +
      "건";
    $("tip").textContent = !terminal
      ? "매장 상황을 바꾸고 다시 확인해 보세요. 새 확인은 매번 1순위부터 시작합니다."
      : !result.remaining && !winner && !result.revoked
        ? "허용 횟수를 모두 썼습니다. 카트를 더 열려면 새 위임을 시작하세요."
        : "순서나 한도를 바꾸려면 새 위임을 시작하세요.";
    $("used").textContent = String(result.used);
    $("remaining").textContent = String(result.remaining);
    $("alerts").textContent = String(result.alerts);
    $("check").textContent = "다시 확인";
    $("revoke").disabled = result.revoked;
  }
  setupRows();
  $("settings").addEventListener("input", () => {
    if (!grant) $("remaining").textContent = $("limit").value;
    lock(false);
    clearRows();
    if (grant) {
      $("decision").textContent = "매장 상황이 바뀌었습니다";
      $("details").textContent =
        "다시 확인을 누르면 남은 횟수로 처음부터 비교합니다.";
      $("delta").textContent = "재확인 대기";
    }
  });
  $("check").addEventListener("click", () => check(false));
  $("revoke").addEventListener("click", () => check(true));
  $("restart").addEventListener("click", () => reset(false));
  $("reset").addEventListener("click", () => reset(true));
  reset(true);
})();
