=== OfferWatch – Sale Schedule Check ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce
Tested up to: 7.2
Stable tag: 0.1.0
License: GPLv2 or later
License URI: https://www.gnu.org/licenses/gpl-2.0.html

Compare a planned UTC sale schedule with saved products after import. Staging preview. 테스트 매장 전용입니다.

== 사용법 ==

1. 관리자 계정으로 WooCommerce가 활성화된 테스트 매장에 ZIP을 설치하고 활성화합니다.
2. 원본 행사 계획을 UTC로 변환합니다. 가져오기 후 관리자의 WooCommerce → OfferWatch에서 아래처럼 첫 줄과 상품 1~100개를 붙여 넣습니다. 고객 정보와 가격은 넣지 마세요.
3. 시간이 전혀 겹치지 않는 상품부터 확인하세요. 저장값이 다르거나 확인할 수 없는 상품도 점검합니다. 상품 수정은 WooCommerce에서 직접 합니다. 같은 계획으로 다시 검사하세요.
4. 실제 상품 페이지와 장바구니에서 할인가·재고·배송비를 따로 확인하세요.

== Installation ==

1. Use a disposable staging copy with WooCommerce active. As administrator upload this ZIP through Plugins, install and activate. Use a trusted staging host and check access to request logs, admin scripts, response caches and browser history first.
2. Keep a copy of the original intended UTC times. Import through WooCommerce separately. In WooCommerce → OfferWatch paste the header and 1–100 simple products, as a shop manager or administrator with edit rights to those products.
3. Review disjoint schedules first. Compare saved dates and warnings, make any corrections in WooCommerce, then recheck with the same input. Check storefront, cart and final price separately. Delete the plugin through Plugins when finished.

== Input ==

SKU,Date sale price starts,Date sale price ends
OWL-1,2030-01-02T01:00:00Z,2030-01-02T03:00:00Z

Plain unquoted UTF-8, up to 16 KiB. Unique SKUs ignoring case, 1–64 ASCII letters, digits, periods, hyphens or underscores, starting with a letter or digit. Both timestamps required in UTC with seconds, 2000–2099. The last second is inclusive. End must follow start. Keep customer and order data out of the form.

== Limits ==

Tested on 64-bit PHP 8.5, WordPress 7.2 and WooCommerce 11.4.1 with the default product lookup table. A missing product, duplicate lookup, case mismatch, unsupported product or missing edit permission returns Unavailable. Check the index separately if stale. Concurrent edits can affect results. Status, stock and price checks read saved fields. Dates do not certify public availability, shopper eligibility, taxes, shipping, checkout or alert delivery.

The plugin adds no tracking, product edits, stored plans or outbound service calls. Pasted data goes to your own WordPress server. It is shown again on a successful POST. Site infrastructure, other plugins and the browser may retain it. Never paste sensitive information.
