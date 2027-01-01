"use strict";
(() => {
  const $ = (id) => document.getElementById(id);
  const all = (selector) => Array.from(document.querySelectorAll(selector));
  const url = new URL(location.href);
  let en = url.searchParams.get("lang") === "en";
  const t = (ko, eng) => (en ? eng : ko);
  const translations = all("[data-en]").map((el) => [
    el,
    el.textContent,
    el.dataset.en,
  ]);
  const root =
    "https://github.com/sungeuns/proactive-agent-optimization/blob/main/";
  const sources = ["resource", "woocommerce", "restock", "shopify"];
  let source = sources.includes(url.searchParams.get("source"))
    ? url.searchParams.get("source")
    : "resource";
  let scenario =
    source === "resource" ? "build" : source === "restock" ? "stock" : "price";

  function trace() {
    for (const b of all("[data-case]"))
      b.setAttribute("aria-pressed", b.dataset.case === scenario);
    const sold = t("품절", "Sold out");
    const values = {
      build: [
        t("빌드가 성공하면 알려줘", "Tell me when the build succeeds"),
        "queued",
        "running",
        "succeeded",
      ],
      stock: [
        t("다시 살 수 있으면 알려줘", "Tell me when stock returns"),
        sold + " · ₩800,000",
        sold + " · ₩700,001",
        t("재입고", "In stock") + " · ₩700,001",
      ],
      price: [
        t(
          "배송 포함 70만 원 이하일 때 알려줘",
          "Tell me at ₩700,000 delivered or less",
        ),
        "₩800,000",
        "₩700,001",
        "₩700,000",
      ],
    }[scenario];
    ["criterion", "begin", "during", "end"].forEach(
      (id, i) => ($(id).textContent = values[i]),
    );
  }

  function setup() {
    for (const b of all("[data-source]"))
      b.setAttribute("aria-pressed", b.dataset.source === source);
    const restock = source === "restock",
      woo = restock || source === "woocommerce",
      resource = source === "resource";
    const name = restock ? "woocommerce" : source;
    const settings = [
      "OW_PORT=8787",
      "OW_STATE_DIR=/absolute/private/path/" + source,
      "OW_WATCH_ID=" + source + "-once",
      "OW_EXPIRES=REPLACE",
      "OW_SOURCE=" + name,
    ];
    $("route").textContent = "POST /webhooks/" + name;
    $("plugin").hidden = !woo;
    if (resource) {
      $("integration").textContent = t(
        "빌드가 성공하면 한 번 알리기",
        "Wake once when the build succeeds",
      );
      $("step1").textContent = t(
        "상태를 저장할 때마다 revision을 올리세요. 인증된 GET으로 subject, revision, status를 반환합니다. 예를 들어 build-42의 상태를 queued에서 succeeded로 바꿉니다.",
        "Increase revision on each change. Serve subject, revision and status over an authenticated GET. Change build-42 from queued to succeeded.",
      );
      $("step2").textContent = t(
        "저장 후 subject, revision, timestamp를 담은 JSON 원문에 HMAC-SHA256 서명을 붙여 보냅니다. 좌석 알림은 대상에 좌석 ID를, 목표 상태에 available을 지정하세요.",
        "After commit, sign the raw subject, revision and timestamp JSON with HMAC-SHA256. To watch a seat, use its ID and set the target to available.",
      );
      $("details").textContent = t(
        "JSON 규격과 Python 발신 예제 ↗",
        "JSON contract and Python sender ↗",
      );
      $("details").href = root + "integrations/push/resource/README.md";
      settings.push(
        "OW_SUBJECT=build-42",
        "OW_RULE=state",
        "OW_TARGET=succeeded",
        "OW_RESOURCE_URL=https://jobs.example.org/jobs/build-42",
        "OW_RESOURCE_SECRET=REPLACE",
        "OW_RESOURCE_READ_TOKEN=REPLACE",
      );
    } else {
      settings.push(
        "OW_MERCHANT=demo",
        "OW_SKU=Q",
        "OW_DELIVERY_KRW=0",
        "OW_RULE=" + (restock ? "restock" : "price"),
      );
      if (!restock) settings.push("OW_CEILING=700000");
      if (woo) {
        $("integration").textContent = restock
          ? t("품절 상품의 재입고 알림", "Listen for a restock")
          : t("WooCommerce 배송 포함 가격", "WooCommerce delivered price");
        $("step1").textContent = t(
          "워드프레스에서 플러그인 ZIP을 업로드하세요. 설치 안내대로 wp-config.php에 상품 ID, 공개 콜백 URL, 서명 키, 조회 키를 지정하고 활성화하세요.",
          "Upload the WordPress plugin ZIP. Configure the product ID, public callback URL, signing key and read key in wp-config.php using the setup guide, then activate.",
        );
        $("step2").textContent = restock
          ? t(
              "품절인 상품으로 시작해 재고만 복구하세요. 가격 조건은 사용하지 않습니다. 숫자 상품 ID와 플러그인의 두 키를 일치시키세요.",
              "Start with an unavailable product, then restore stock. This rule has no budget. Match the numeric product ID and the two keys in the plugin.",
            )
          : t(
              "원화 단일 상품과 알려진 고정 배송비를 사용하세요. 무료 배송일 때만 0을 입력합니다. 첫 가격을 80만 원으로 두고 70만 원으로 바꿔 보세요.",
              "Use a KRW item with fixed mandatory shipping. Set zero only for free delivery. Try a drop from ₩800,000 to ₩700,000.",
            );
        $("details").textContent = t(
          "wp-config.php 설정 안내 ↗",
          "WordPress setup guide ↗",
        );
        $("details").href = root + "woocommerce/offerwatch-push/readme.txt";
        settings.push(
          "OW_WOO_PRODUCT_ID=123",
          "OW_WOO_QUOTE_URL=https://shop.example.org/wp-json/offerwatch/v1/quote",
          "OW_WOO_SECRET=REPLACE",
          "OW_WOO_READ_TOKEN=REPLACE",
        );
      } else {
        $("integration").textContent = t(
          "Shopify 개발 스토어 연결",
          "Connect a Shopify development store",
        );
        $("step1").textContent = t(
          "전용 앱에 read_products를 허용하고 키트의 shopify/shopify.app.toml.example을 병합하세요. 콜백 주소를 교체하고 Shopify CLI로 검증한 뒤 대상 스토어에 배포하세요.",
          "Grant read_products to a dedicated app and merge shopify/shopify.app.toml.example from the kit. Replace the callback URL, validate with Shopify CLI and deploy to the intended store.",
        );
        $("step2").textContent = t(
          "같은 조직의 앱과 스토어용 설정입니다. products/update 수신 후 Admin API에서 지정한 옵션의 세금 포함 원화 가격을 확인합니다. 고정 배송비만 지원하며 재고만 바뀐 경우는 놓칠 수 있습니다.",
          "This configuration assumes the same organization owns the store and app. After products/update, read the variant’s tax-inclusive KRW price from Admin. Use fixed shipping. Inventory-only changes may be missed.",
        );
        $("details").textContent = t(
          "앱 템플릿과 인증 설정 ↗",
          "App template and authentication ↗",
        );
        $("details").href = root + "integrations/push/shopify/README.md";
        settings.push(
          "SHOPIFY_SHOP=example-shop.myshopify.com",
          "SHOPIFY_PRODUCT_ID=123",
          "SHOPIFY_VARIANT_ID=456",
          "SHOPIFY_CLIENT_ID=REPLACE",
          "SHOPIFY_CLIENT_SECRET=REPLACE",
        );
      }
    }
    $("env").textContent = settings.join("\n");
  }
  function update() {
    const lang = t("ko", "en");
    document.documentElement.lang = lang;
    for (const [el, ko, english] of translations)
      el.textContent = t(ko, english);
    $("home").href = "index.html?lang=" + lang;
    $("sdk").href = "sdk.html?lang=" + lang;
    $("language").textContent = t("EN", "한국어");
    $("language").lang = t("en", "ko");
    trace();
    setup();
  }
  function remember() {
    const here = new URL(location.href);
    here.searchParams.set("lang", t("ko", "en"));
    here.searchParams.set("source", source);
    history.replaceState(null, "", here);
  }
  $("language").onclick = () => {
    en = !en;
    update();
    remember();
  };
  for (const b of all("[data-case]"))
    b.onclick = () => {
      scenario = b.dataset.case;
      source =
        scenario === "build"
          ? "resource"
          : scenario === "stock"
            ? "restock"
            : source === "shopify"
              ? "shopify"
              : "woocommerce";
      trace();
      setup();
      remember();
    };
  for (const b of all("[data-source]"))
    b.onclick = () => {
      source = b.dataset.source;
      scenario =
        source === "resource"
          ? "build"
          : source === "restock"
            ? "stock"
            : "price";
      trace();
      setup();
      remember();
    };
  for (const b of all("[data-copy]"))
    b.onclick = async () => {
      const el = $(b.dataset.copy);
      try {
        await navigator.clipboard.writeText(el.textContent);
        b.textContent = t("복사됨", "Copied");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(el);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        b.textContent = t("직접 복사", "Copy selection");
      }
      setTimeout(() => (b.textContent = t("복사", "Copy")), 1800);
    };
  update();
})();
