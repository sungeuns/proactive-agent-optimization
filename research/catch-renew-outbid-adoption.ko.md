# 장바구니 배송료 4,000원이 변환 후 4원일 때

2026년 12월 30일 UTC · [측정 결과](../results/measured/catch-renew-outbid-mapper.json) · [매장 실행과 검산](../optional/catch_renew_outbid_mapper.py) · [테스트](../tests/test_catch_renew_outbid_mapper.py) · [한 곳만 확인하는 실험 계획](catch-renew-outbid-plan.ko.md)

**한국 배송비를 공개하려는 매장은 발행 직전 값과 같은 조건의 비회원 장바구니를 먼저 대조하는 것이 좋다.** Google for WooCommerce 3.14.0의 배송 설정 변환기를 로컬에서 실행했을 때, 전국 정액 4,000원이 Merchant API용 배송 서비스 객체에서 4원으로 바뀌었다. 우편번호 두 곳의 별개 요금도 KR 하나로 합쳐졌다. 이 결과는 지정한 버전과 실행 경로에 한정된다. Google에 제출하거나 Merchant Center가 이를 수락·표시하는 단계는 시험하지 않았다.

## 같은 매장에 있는 세 가지 값

네트워크를 분리한 임시 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4 매장 두 곳을 만들었다. 같은 96,000원짜리 단품 한 개에 세금·쿠폰·등급·부가 수수료를 적용하지 않았다. 매 설정마다 04524와 63122 두 우편번호로 각각 새 [비회원 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)를 생성했다. 26개 모두 설정한 배송료로 검산됐다.

| 매장 설정 | 장바구니 배송료 | 변환 객체의 배송료 | 해석 |
|---|---:|---:|---|
| 전국 정액 | 0원, 999원 | 0원, 999원 | 둘 다 일치 |
| 전국 정액 | 1,000원, 1,200원 | 1원, 1원 | 금액 차이가 사라짐 |
| 전국 정액 | 4,000원, 4,001원 | 4원, 4원 | 합계 10만 원과 100,001원을 구분하지 못함 |
| 전국 정액 | 13,000원 | 13원 | 만 원대에서도 발생 |
| 두 우편번호를 별도 구역으로 설정 | 50원과 700원 | KR 700원 한 개 | 1,000원 미만에서도 지역 차이가 사라짐 |
| 두 구역의 요금을 서로 교환 | 700원과 50원 | KR 50원 한 개 | 비싼 값이 항상 남는다는 가정도 깨짐 |
| 두 구역의 요금을 서로 교환 | 4,000원과 13,000원, 반대 순서 | KR 13원, KR 4원 | 지역과 금액 두 문제가 함께 나타남 |

추가로 4,000원과 4,001원을 두 구역에 번갈아 설정한 두 경우 모두 KR 4원 한 개가 남았다. 표의 전국 요금은 한 번에 하나씩 설정했다. 두 구역 요금은 왼쪽부터 04524와 63122에 적용했다. 의도적으로 경계와 불일치를 찾은 13가지 시험이다. 변환 결과와 같은 금액이 나온 6/26을 보급률이나 실제 매장의 정확도로 해석할 수 없다.

**상품 상세 화면.** 요금을 바꿔도 WooCommerce 기본 제목·가격·재고 HTML 조각은 13회 모두 같은 내용이었다. 상품 전체 페이지와 테마별 배송 안내는 확인하지 않았다. 기본 상품의 `Offer.shippingDetails`에는 전국 매장에서 KR 한 곳, 우편번호 매장에서 KR 내 두 배송지가 나왔다. 두 경우 모두 `shippingRate`는 없었다. [WooCommerce의 배송지 출력 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/src/Internal/StructuredData/ShippingDestinations.php#L208-L226)는 배송 가능한 지역을 기록한다. 배송지가 있다고 무료라고 판단하면 안 된다. [기존 공개 웹 표본](postage-source.ko.md)에서도 국가 하나와 판매가 통화가 일치하는 정액을 읽은 것은 128,576건 중 한 호스트의 6건이었다.

**판매자 내부의 변환.** [공식 배포본 3.14.0](https://downloads.wordpress.org/plugin/google-listings-and-ads.3.14.0.zip)의 `src/Shipping/ShippingRate.php` 43행이 `(float) number_format($rate, 2)`를 사용한다. [PHP의 기본 천 단위 구분자](https://www.php.net/manual/en/function.number-format.php)는 쉼표다. 4,000은 문자열 `4,000.00`을 거치면서 이번 실행에서 숫자 4로 변환됐다. `ShippingZone`의 변환값을 같은 배포본의 `WCShippingSettingsAdapter`에 넣고 KR 배송 소요일을 1~2일로 정했다. 최종 서비스 배열의 `rateGroups[0].singleValue.flatRate.amountMicros`는 문자열 `4000000`이었다. [Merchant API 단위](https://developers.google.com/merchant/api/reference/rest/Shared.Types/Price)로 100만이 1원이므로 4원이다. 배송 서비스 객체를 로컬에서 만든 단계이며 [이전 상품 피드 실험](feed-export.ko.md)의 할인 예약 필드와는 별도 경로다.

**지역 지원.** [WooCommerce 자동 동기화 안내](https://woocommerce.com/document/google-for-woocommerce/products-on-google/)는 단순 고정 배송비를 지원하되 세부 지역 전송은 호주·일본·미국에 한정한다. 배포본의 `GoogleHelper`와 `ZoneLocationsParser`에서 한국 우편번호는 지역으로 유지되지 않았다. 이 설치의 `ShippingZone`은 같은 위치 키에 뒤에 처리한 요금을 남겼다. [Google 검색의 판매자 구조화 데이터](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing#shipping-details)는 우편번호를 호주·캐나다·미국에서 지원한다고 설명한다. [Merchant Center 상품 배송 속성](https://support.google.com/merchants/answer/6324484?hl=ko-KR)의 우편번호 지원 목록에도 한국은 없다. 각 제품의 지역 지원 범위가 다르다. 한국 우편번호를 보존하는 OfferWatch 판독 결과로 Google의 해석을 예측할 수 없다.

## 한 판매자가 먼저 적용하는 순서

1. **가장 작은 범위를 선택한다.** 같은 수량·통화·거래 조건의 비회원 정액 한 구역을 고른다. [현재 실험용 필터](../tools/offerwatch_renew_outbid.php)는 04524가 정확히 일치하는 기존 항목 하나에 정액을 더한다. 공개 HTML에도 구매자가 볼 수 있는 같은 지역과 금액을 싣는다. 예를 들어 ‘비회원 단품 1개 · 04524 배송료 4,000원’과 같이 쓴다. 지역 중복, 무료 기준, 쿠폰, 배송 등급, 세금 또는 수식이 있으면 적용을 보류한다. 시험용 필터는 외부 연결이 없는 로컬 환경에만 적용된다.
2. **요금이 바뀔 때 실제와 대조한다.** 설정값, 외부 변환 직후의 통화·금액·대상 지역, 사용자에게 보이는 요금, 독립 장바구니를 대조한다. 하나라도 다르면 해당 힌트를 순위에서 제외한다. 사라진 자릿수나 우편번호를 추측해 복구하지 않는다. 게시 시각과 변경 이후 캐시 만료도 확인한다. 전국에 같은 요금을 부과하는 매장도 금액 대조가 필요하다.
3. **예상 추천과 추가 구매 기회를 분리한다.** [과거 Amazon 자료](catch-renew-outbid-asin.ko.md)에서는 두 판매자의 지난 배송료를 기억하는 비교군이 2,330건 중 2,322건을 찾았다. 모르는 배송료를 0원으로 잡으면 먼저 공개한 판매자가 불리해지는 경우도 있었다. 실제 발송 없이 등록 때의 요금을 쓴 경우, 한쪽만 갱신한 경우, 양쪽을 갱신한 경우를 대조한다. 같은 시각에 각 방식이 선택한 한 곳의 견적을 검산하고, 양쪽의 별도 감사용 견적으로 놓친 기회와 판매자만 바뀐 건을 센다. 기기에서는 검산한 매장의 합계가 사용자가 본 합계보다 엄격히 쌀 때만 알린다. 한 곳만 확인했다면 전체 최저가라고 표시하지 않는다.
4. **도입 가치를 확인한다.** 판매자에게 추가로 얻은 자기 매장 표시, 잃은 표시, 새 적격 기회, 경쟁 매장으로 바뀐 수, 설정 시간과 검산 비용을 각각 돌려준다. [Adobe의 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 동의 기반 가격·행사 제공을, [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)는 에이전트의 트래픽과 작업 경로를 설명한다. 두 자료에서 확인한 범위로는 같은 한 번의 장바구니 기회에서 한 판매자의 배송료 공개가 어느 매장의 마감 전 기기 표시를 늘렸는지 알 수 없다. 이 효과를 확인하려면 동의한 실사용 기기에서 독립적인 화면 증거가 더 필요하다.

## 재현

첫 두 명령은 저장한 측정값과 파일 지문을 확인한다. 마지막 명령은 프로젝트의 [임시 WooCommerce 환경](woo-preflight.md), 위 플러그인 ZIP과 Linux의 Bubblewrap이 있는 경우에만 실행한다. 네트워크를 분리하고 임시 DB와 매장을 새로 만든다. 실험용 재고 준비 과정에 만든 결제 초안은 종료 시 지운다. 구매·발송이나 Google 계정 연결은 없다.

```sh
python3 -B -S -m optional.catch_renew_outbid_mapper
python3 -B -S -m unittest tests.test_catch_renew_outbid_mapper
python3 -B -S -m optional.catch_renew_outbid_mapper --replay
```
