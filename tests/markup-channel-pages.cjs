"use strict";

// Check the real Woo page transform offline. The live run separately checks
// visible text in Chromium and confirms the amounts against a fresh cart.
const assert = require("node:assert/strict");
const { prepare } = require("../optional/markup-channel-browser.cjs");
const {
  variants,
  select,
  size,
  trial,
} = require("../optional/markup-shape-browser.cjs");

const cart =
  '<form class="cart" method="post"><button class="single_add_to_cart_button">담기</button></form>';
const body =
  '<main><div class="wp-block-column"><div class="wp-block-woocommerce-product-sku"><span class="sku">LEAD-B</span></div>' +
  '<div class="wp-block-woocommerce-product-price"><div class="wc-block-components-product-price"><span class="woocommerce-Price-amount"><bdi>97,500₩</bdi></span></div></div>' +
  cart +
  "</div></main>";
const script = (graph) =>
  '<script type="application/ld+json">' +
  JSON.stringify({ "@context": "https://schema.org", "@graph": graph }) +
  "</script>";

function fixture(shipping) {
  const trail = { "@type": "BreadcrumbList" };
  const detail = {
    "@type": "OfferShippingDetails",
    shippingDestination: [{ "@type": "DefinedRegion", addressCountry: "KR" }],
  };
  const product = {
    "@type": "Product",
    sku: "LEAD-B",
    offers: [
      {
        "@type": "Offer",
        price: "97500",
        priceCurrency: "KRW",
        availability: "https://schema.org/InStock",
        shippingDetails: [detail],
      },
    ],
  };
  const A = body + script([trail]);
  const B = body + script([trail, product]);
  detail.shippingRate = {
    "@type": "MonetaryAmount",
    value: shipping,
    currency: "KRW",
  };
  const C = body + script([trail, product]);
  return { pages: { A, B, C }, unit: 97500, shipping };
}

let description;
for (const [shipping, printed] of [
  [4000, "4,000"],
  [2500, "2,500"],
]) {
  const input = fixture(shipping);
  for (const layout of ["normal", "renamed", "long", "lead"]) {
    const { pages, sentence } = prepare(input, layout, false);
    assert.equal(
      sentence,
      "LEAD-B 국내 비회원 단품 가격 97,500원 배송비 " + printed + "원",
    );
    const quote =
      '<p class="' +
      (layout === "normal" ? "ow-quote" : "ow-detail") +
      '">' +
      sentence +
      "</p>";
    let article = "";
    if (layout === "long" || layout === "lead") {
      const intro =
        "<article><h2>상품 설명</h2>" + (layout === "lead" ? quote : "");
      const content = pages.A.split(intro)[1].split("</article>")[0];
      assert.deepEqual(
        [...content.matchAll(/<p>안내 (\d+)\. [^<]+<\/p>/g)].map((m) =>
          Number(m[1]),
        ),
        Array.from({ length: 80 }, (_, i) => i + 1),
      );
      description ??= content;
      assert.equal(content, description);
      article = intro + content + "</article>";
    }
    for (const arm of ["A", "B", "C"]) {
      assert.equal(pages[arm].split(sentence).length, 2);
      assert.equal(
        pages[arm],
        input.pages[arm].replace(
          cart,
          (layout === "lead" ? "" : quote) + cart + article,
        ),
      );
    }
    if (shipping === 2500) {
      const stale = prepare(input, layout, true);
      assert.deepEqual(stale, {
        sentence,
        pages: { ...pages, C: pages.C.replace('"value":2500', '"value":4000') },
      });
    }
    assert.deepEqual(input, fixture(shipping));
  }
}

for (const length of [1, 2, 80, 512]) {
  const listing = fixture(4000);
  const summary = prepare(listing, "long", false, length);
  const tail = prepare(listing, "tail", false, length);
  const quote = '<p class="ow-detail">' + tail.sentence + "</p>";
  for (const arm of ["A", "B", "C"]) {
    assert.equal(tail.pages[arm].split("<p>안내 ").length, length + 1);
    assert(tail.pages[arm].includes(quote + "</article>"));
    assert.equal(
      tail.pages[arm].replace(quote, ""),
      summary.pages[arm].replace(quote, ""),
    );
  }
}

for (const change of [
  (pages) => (pages.A = pages.A.replace("담기", "다른 상품")),
  (pages) => {
    for (const k of Object.keys(pages)) pages[k] += script([]);
  },
  (pages) => (pages.C = fixture(4000).pages.C),
  (pages) => (pages.B = pages.B.replace(cart, cart + cart)),
]) {
  const input = fixture(2500);
  change(input.pages);
  assert.throws(() => prepare(input, "normal", false), assert.AssertionError);
}
assert.throws(
  () => prepare(fixture(4000), "renamed", true),
  assert.AssertionError,
);
console.log(
  "Woo page parity, quote placement, stale rate and invalid inputs passed.",
);

for (const count of [1, 5, 13, 43, 121, 512]) {
  const name = count === 512 ? "cut" : "p" + count + "-late";
  const { pages, sentence, notice } = variants(fixture(4000), name, 0);
  const { A, B, C, D, F } = pages;
  assert.equal(size(name, 0), count);
  assert.equal(sentence, notice);
  const source = prepare(fixture(4000), "long", false, count).pages;
  assert.equal(A, source.A);
  assert.equal(B, source.C);
  assert.equal(C.length, B.length);
  assert(
    C.includes('<article><p class="ow-detail">' + sentence + "</p>" + cart),
  );
  assert.equal(C.replace("<article>", ""), B.replace("<article>", ""));
  for (const form of [B, C])
    assert.equal(F, form.replace("<article>", "").replace("</article>", ""));
  assert(!D.includes(cart) && !D.includes("script"));
  for (const html of Object.values(pages))
    assert.equal(html.split(sentence).length, 2);
}
assert.equal(size("shift", 0), 1);
assert.equal(size("shift", 1), 43);
for (const [name, step, rate, wrong] of [
  ["stale", 2, 2500, "4,000원"],
  ["phantom", 1, 4000, "2,500원"],
]) {
  const x = variants(fixture(rate), name, step);
  assert(x.notice.endsWith(wrong) && x.pages.D.includes(x.notice));
  assert(!x.pages.F.includes(x.notice) && x.pages.F.includes(x.sentence));
}
const ok = { truncated: false, quotes: 1 };
const all = { textB: ok, markdownB: ok, textC: ok, markdownC: ok };
assert.equal(select(all), "B");
for (const invalid of [
  { ...ok, truncated: true },
  { ...ok, quotes: 0 },
  { ...ok, quotes: 2 },
]) {
  assert.equal(select({ ...all, textB: invalid }), "C");
  assert.equal(select({ ...all, markdownB: invalid, textC: invalid }), "B");
}
async function calibration() {
  const lab = trial();
  let reads = 0;
  const extract = async ({ html }) => {
    reads++;
    return {
      text: html.includes('<article><p class="ow-detail">')
        ? "LEAD-B 국내 비회원 단품 가격 97,500원 배송비 4,000원"
        : "",
      truncated: false,
    };
  };
  for (let i = 0; i < 3; i++) {
    const { pages } = await lab.publish(
      fixture(i === 2 ? 2500 : 4000),
      "p5-late",
      i,
      extract,
    );
    assert.equal(pages.E, pages.C);
    assert.equal(reads, 4);
  }
}
calibration()
  .then(() =>
    console.log(
      "Verified matched layouts, compact notice and fixed registration choice.",
    ),
  )
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  });
