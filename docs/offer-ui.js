"use strict";
window.offerPanel = function(t, save, transfer) {
  const $ = id => document.getElementById("o-" + id);
  const root = document.getElementById("offer");
  const reader = window.OfferReader;
  const value = id => $(id).value.trim();
  const reject = code => { throw Object.assign(new Error("Check product"), {code}); };
  const usd = () => value("scope") === "USD";
  const amount = n => reader.major(n, value("scope"));
  const format = n => n == null ? t("unknown","미상") :
    usd() ? "$" + amount(Math.abs(n)) : "₩" + n.toLocaleString("en-US");
  let input = null, result = null, problem = null;
  const message = code => {
    const strings = {
      sku:["Enter the exact SKU (1–64 letters A–Z, digits, dot, underscore or hyphen).","옵션 코드는 영문, 숫자, 점, 밑줄, 하이픈으로 1~64자까지 입력하세요."],
      size:["Keep input below 1 MiB.","1 MiB 이내로 입력하세요."],
      empty:["Paste saved HTML or a JSON-LD object.","저장한 HTML이나 JSON-LD를 붙여 넣으세요."],
      json:["Check JSON syntax, duplicate names, depth and numeric precision.","JSON 문법, 중복 키, 중첩 깊이와 숫자 정밀도를 확인하세요."],
      count:["Use at most 32 scripts and 1,024 nodes.","스크립트 32개, 노드 1,024개까지 지원합니다."],
      shape:["Use direct Product objects, an array or a supported @graph.","Product 객체, 배열 또는 지원되는 @graph를 사용하세요."],
      context:["Use an explicit schema.org context.","schema.org 문맥을 명시하세요."],
      dateOnly:["Check priceValidUntil separately. A calendar date cannot establish this test’s exact end time.","priceValidUntil의 날짜만으로는 정확한 종료 시각을 알 수 없습니다. 종료 조건을 별도 확인하세요."],
      variant:["Check for missing, different or duplicate SKUs.","옵션 코드의 누락·불일치·중복을 확인하세요."],
      offer:["Provide one direct Offer for the selected SKU.","해당 옵션에 직접 연결된 Offer 한 개가 필요합니다."],
      reference:["Use a unique #id in the same JSON-LD block for each linked term.","연결한 항목의 #id가 같은 JSON-LD 블록 안에 한 번만 정의되어야 합니다."],
      backorder:["Back order. This watch requires stock now.","입고 대기 중입니다. 현재 재고가 있는 상품만 알립니다."],
      terms:["Additional or conditional terms need manual review. Keep the original restrictions.","조건부 가격 또는 추가 항목이 있습니다. 기존 조건을 유지하고 별도로 검토하세요."],
      availability:["Use an explicit schema.org InStock or OutOfStock URL.","schema.org의 InStock 또는 OutOfStock URL이 필요합니다."],
      scope:["Match the currency and destination to the selected scope.","선택한 배송 범위와 상품 통화가 일치해야 합니다."],
      tax:["Confirm taxes and all mandatory charges before scoring.","대조하기 전에 세금과 필수 비용을 모두 반영했는지 확인하세요."],
      route:["Use one fixed price for domestic shipping in the selected currency.","선택한 국가와 통화로 적용되는 국내 고정 배송비 한 건이 필요합니다."],
      amount:usd() ? ["Enter dollars with at most two decimal places, without commas.","달러 금액은 쉼표 없이 소수점 두 자리까지 입력하세요."] :
        ["Enter whole won without commas. Only delivery may be zero.","쉼표 없이 원 단위 정수를 입력하세요. 배송비만 0원이 가능합니다."],
      proposal:["Check the proposed stock and enter an expiry after the observation.","수정안 재고와 조회 이후의 종료 시각을 입력하세요."],
      ledger:["Checkout must be available beyond the check. Otherwise choose unavailable or unknown.","구매 가능 종료는 조회 이후여야 합니다. 구매 불가 또는 미확인 여부를 검토하세요."],
      delay:["Delay must be 0–86,400 whole seconds.","표시 지연은 0~86,400 사이의 정수입니다."],
      time:["Check the date and zone, e.g. 2030-01-01T09:00+09:00.","날짜와 시간대를 확인하세요. 예시 2030-01-01T09:00+09:00"],
      absent:["No static Product found. Client-rendered data may be missing.","정적 Product가 없습니다. 실행 후 생성되는 정보는 읽지 못합니다."],
      noOffer:["Missing offers.","offers 누락"],price:["Missing price.","상품 가격 누락"],
      currency:["Missing priceCurrency.","통화 누락"],stock:["Missing availability.","재고 누락"],
      end:["Missing validThrough with offset.","시간대를 포함한 validThrough 누락"],
      shipping:["Missing shipping. A blank fee is unknown.","배송비 누락. 빈 값은 미상입니다."],
      expired:["Already expired when read.","조회 때 이미 만료됨"],
      hit:["Valid alert","유효 알림"],miss:["Missed","누락"],quiet:["Correct silence","정상 미표시"],
      invalid:["Incorrect alert","오알림"],unknown:["Unknown","판정 불가"]
    };
    return t(...(strings[code] || strings.shape));
  };

  function sources() {
    const raw = $("html").value;
    if (raw.length > window.OfferAudit.limit || new TextEncoder().encode(raw).length > window.OfferAudit.limit) reject("size");
    const text = raw.trim();
    if (!text) reject("empty");
    if (!text.startsWith("<")) return [reader.parse(text)];
    // Parse in a template owned by a separate document without a browsing context.
    // Never adopt its nodes. Only the text of inline data scripts is used.
    const inert = document.implementation.createHTMLDocument("").createElement("template");
    inert.innerHTML = text;
    const blocks = [];
    for (const script of inert.content.querySelectorAll("script[type]")) {
      if (script.type.trim().toLowerCase() !== "application/ld+json") continue;
      if (script.hasAttribute("src")) reject("shape");
      if (blocks.length >= 32) reject("count");
      blocks.push(reader.parse(script.textContent));
    }
    return blocks;
  }

  function render() {
    $("confirm").hidden = !usd();
    const hints = usd() ? ["39.99","2.99","42.98","42.99"] : ["680000","30000","700000","710000"];
    ["price","fee","cap","total"].forEach((id,i) => {
      $(id).inputMode = usd() ? "decimal" : "numeric";
      $(id).placeholder = hints[i];
    });
    $("record").hidden = value("proof") !== "yes";
    const details = input ? [t("Item + delivery ", "상품가와 배송비 합계 ") + format(input.total)] : [];
    if (input?.price != null) details.push(t("Item ", "상품가 ")+format(input.price));
    if (input?.shipping != null) details.push(t("Shipping ", "배송비 ")+format(input.shipping));
    if (input?.stock != null && !input.issues.includes("backorder"))
      details.push(input.stock ? t("In stock","재고 있음") : t("Sold out","품절"));
    if (input?.end != null) details.push(t("Expires ","종료 ")+new Date(input.end*1000).toISOString().replace(".000Z","Z"));
    $("info").textContent = details.concat(input?.issues.map(message) ?? []).join(" · ");
    $("fill").hidden = !input || input.price == null || input.issues.includes("backorder");
    $("error").textContent = problem ? message(problem) : "";
    $("result").hidden = !result;
    $("transfer").disabled = $("save").disabled = !result;
    if (!result) {
      $("score").textContent = $("note").textContent = "";
      return;
    }
    const {pair, report} = result;
    const {before,after} = report.details[0];
    const headline = side => message(side.outcome);
    $("score").textContent = headline(before) + " → " + headline(after);
    $("result").classList.toggle("issue", !["hit","quiet"].includes(after.outcome));
    const explanations = {
      ledger:t("Add independent evidence to score this change.","별도 결제 근거가 있어야 수정 효과를 판정할 수 있습니다."),
      high:t("The proposed total exceeds the test limit by " + format(pair.next.total - pair.row.ceiling) + ".",
        "수정 총액이 시험 상한보다 " + format(pair.next.total - pair.row.ceiling) + " 높아 알리지 않습니다."),
      stock:t("The proposed offer is out of stock.","수정안에 재고가 없어 알리지 않습니다."),
      queue:t("The proposal expires before display. Try a shorter delay.","알림을 표시하기 전에 수정 가격이 만료됩니다. 지연 시간을 줄여 보세요."),
      permission:t("The 24-hour watch expired before display.","표시 전에 24시간 감시 기간이 끝납니다."),
      matched:t("Checkout still agrees at display.","알림을 표시할 때도 결제 총액과 일치합니다."),
      changed:t("The checkout window closed while the alert waited.","알림이 대기하는 중에 구매 가능 시간이 끝났습니다."),
      mismatch:t("The proposal conflicts with checkout. Review stock, shipping and the item price.",
        "수정안도 결제 기록과 다릅니다. 재고와 배송비, 상품 가격을 확인하세요.")
    };
    const suffix = explanations[after.reason] ?? t("Open the replay to inspect the decision.","아래 재생기에서 원인을 확인하세요.");
    $("note").textContent = t("Delivered total ","배송 포함 총액 ") + format(pair.old.total) + " → " +
      format(pair.next.total) + " · " + suffix;
  }
  function check(full) {
    reset();
    try {
      const sku = value("sku"), at = value("at"), current = sources();
      input = reader.inspect(current, sku, at, value("scope"));
      if (full) {
        if (usd() && !$("tax").checked) reject("tax");
        if (!["yes","no"].includes(value("stock"))) reject("proposal");
        const proposed = {price:value("price"), shipping:value("fee"), stock:value("stock") === "yes", until:value("end")};
        const checkout = value("proof") === "unknown" ? null : value("proof") === "no" ? false :
          {total:value("total"), until:value("until")};
        const scope = usd() ? "USD-US-all-in" : "KRW-KR-all-in";
        const pair = reader.compare({sku, at, ceiling:value("cap"), current, proposed, checkout, scope});
        const delay = value("delay");
        if (!/^\d+$/.test(delay)) reject("delay");
        const report = window.OfferReplay.replay([pair.row], Number(delay));
        result = {pair, report};
      }
    } catch (e) { problem = e.code || "shape"; }
    render();
  }

  function reset() { input = result = problem = null; }
  function clearProof() {
    $("total").value = $("until").value = "";
    $("proof").value = "unknown";
  }
  function choose() {
    const index = value("mode");
    const sample = index === "usd" ? reader.sampleUS()[1] :
      index === "expiry" ? reader.sampleUS()[0] : reader.sample()[index];
    if (sample) $("scope").value = sample.scope === "USD-US-all-in" ? "USD" : "KRW";
    $("tax").checked = !!sample && usd();
    const fields = {sku:sample?.sku, at:sample?.at, price:sample?.proposed.price, fee:sample?.proposed.shipping,
      end:sample?.proposed.until, cap:sample?.ceiling, stock:sample ? "yes" : "", delay:15};
    for (const [key, field] of Object.entries(fields)) $(key).value = field ?? "";
    clearProof();
    reset();
    $("html").value = "";
    if (sample) {
      // The closing tag is split so this source can also be inlined in the offline build.
      $("html").value = '<script type="application/ld+json">\n'+
        JSON.stringify(sample.current[0], null, 2)+"\n<" + "/script>";
      $("proof").value = "yes";
      $("total").value = sample.checkout.total;
      $("until").value = sample.checkout.until;
      check(true);
    } else render();
  }
  $("mode").addEventListener("change", choose);
  $("new").addEventListener("click", () => { $("mode").value = "own"; choose(); $("html").focus(); });
  root.addEventListener("input", event => {
    const target = event.target;
    if (target === $("mode")) return;
    if (target === $("scope")) {
      if (value("mode") !== "own") {
        $("mode").value = "own";
        choose();
      }
      clearProof();
      $("tax").checked = false;
      for (const field of ["price","fee","stock","end","cap"]) $(field).value = "";
    }
    if ([$("html"),$("sku"),$("at")].includes(target)) {
      clearProof();
      $("tax").checked = false;
      if (target === $("sku")) {
        for (const field of ["price","fee","stock","end","cap"]) $(field).value = "";
      }
      if (value("mode") !== "own") {
        const entered = target.value;
        $("mode").value = "own";
        choose();
        target.value = entered;
      }
    }
    if (target === $("proof") && value("proof") !== "yes") $("total").value = $("until").value = "";
    reset();
    render();
  });
  $("read").addEventListener("click", () => check(false));
  $("fill").addEventListener("click", () => {
    if ($("fill").hidden || !input) return;
    $("price").value = amount(input.price);
    $("fee").value = input.shipping == null ? "" : amount(input.shipping);
    $("stock").value = input.stock == null ? "" : input.stock ? "yes" : "no";
    $("end").value = input.end == null ? "" : new Date(input.end*1000).toISOString().replace(".000Z","Z");
    result = problem = null;
    render();
    $("price").focus();
  });
  $("run").addEventListener("click", () => check(true));
  $("save").addEventListener("click", () => {
    if (result) save("offerwatch-proposal.json", JSON.stringify(result.pair.item,null,2));
  });
  $("transfer").addEventListener("click", () => {
    if (result) transfer(result.pair.row, result.report.delay);
  });
  if (location.hash === "#offer") root.open = true;
  choose();
  return {render};
};
