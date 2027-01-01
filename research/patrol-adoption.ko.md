# 기존 상품 피드에서 배송 혜택을 먼저 검출하기

2026년 12월 27일 · **미국용 OpenAI 상품 피드에 정액 배송비를 이미 넣는 단일 판매자의 발행 전 점검을 우선한다.** 같은 판매자가 시간순으로 저장한 전체 JSONL 두 벌을 기기에서 비교하면 새 매장 플러그인이나 계정 연결 없이 배송비 변경을 찾을 수 있다. [기존 공개 웹 표본](postage-source.ko.md)에서는 128,576건 중 6건만 국가와 통화가 맞는 정액을 읽었다. 이 표본으로 판매자 원본의 배송비 기재율은 추정할 수 없다. 첫 도입에서 확인할 수치다.

## 어떤 파일을 그대로 쓸 수 있나

| 자료 | 감지 가능한 변경과 보류 조건 |
|---|---|
| [OpenAI 상품 피드](https://developers.openai.com/commerce/specs/file-upload/products) | 미국 대상 단품에서 `item_id`와 판매자·오퍼·상품 URL을 고정하고 `price`, 현재 `sale_price`, `availability`, `shipping_price`를 비교한다. 배송비 0은 무료이고 공란은 미상이다. 별도 연동용 `shipping`은 국가·지역·서비스·금액 네 칸으로 한 건을 표현한다. 두 형식을 섞거나 여러 지역 요금으로 추정하지 않는다. 표준 업로드의 대상은 미국이다. |
| [Google 배송비](https://support.google.com/merchants/answer/6324484?hl=ko)와 [무료 배송 기준](https://support.google.com/merchants/answer/14768922?hl=en) | 단일 국가·서비스에서 `shipping`이 `KR:::3000 KRW`로 같아도 `free_shipping_threshold`만 바뀔 수 있다. 명세는 기본 `price`를 보고 [기존 판독기](../tools/postage.js)는 유효한 할인 기간 중 `sale_price`를 쓴다. 두 가격 사이에 기준이 있으면 매장의 실제 카트와 대조하기 전에는 판정을 보류한다. |
| [네이버 원상품 조회](https://apicenter.commerce.naver.com/docs/commerce-api/current/read-origin-product-product) | 판매자 보관본의 [배송비 구조](https://apicenter.commerce.naver.com/docs/commerce-api/current/schemas/%EC%9B%90%EC%83%81%ED%92%88-%EC%A0%95%EB%B3%B4-%EA%B5%AC%EC%A1%B0%EC%B2%B4)에서 `deliveryInfo.deliveryFee` 아래 `deliveryFeeType=CONDITIONAL_FREE`, `baseFee`, `freeConditionalAmount`를 함께 본다. [스마트스토어 안내](https://help.sell.smartstore.naver.com/faq/content.help?faqId=3937)에 따르면 즉시 할인 전 판매가에 옵션과 추가 상품가를 포함해 기준을 적용한다. 묶음·착불·지역 추가비가 불명확하면 총액 판정을 보류한다. |

## 첫 도입에서 가려낼 차이

[두 시점 파일 판독기](../tools/patrol_feed.js)와 [최초 진입 계산](../tools/patrol.cjs)에 재고가 있는 가상 단품을 넣었다. 상품가 18달러에서 `shipping_price`만 `3.00 USD`에서 `0.00 USD`로 내리면 세금 제외 합계는 21달러에서 18달러로 바뀐다. **한도가 18.00~20.99달러일 때만 배송비 덕분에 처음 충족했다.** 17.99달러에서는 끝까지 초과했고, 21달러에서는 처음부터 충족했다. 배송비가 빠지거나 재고가 `unknown`인 시점이 있으면 [계획](patrol-plan.ko.md)에 따라 그 상품을 전 기간 비교에서 분리한다.

[제출 안내](https://developers.openai.com/commerce/guides/submit-product-feeds)는 전체 상품 자료의 전달과 카트 갱신을 구분한다. 이번 비교는 판매자 보관본에서 변화가 보이는지 검사한다. 기기가 보관본에 자동 접근하거나 ChatGPT가 행사 종료 전에 알려준다고 가정하지 않는다. 판매자가 승인한 변경만 기기에 제공하고, 알림 전에 사용자 동의 범위에서 현행 카트로 확인한다. 두 파일 사이에 끝난 행사는 별도의 변경 기록이 필요하다.

두 행사에서 같은 수집 시각과 개인 조회 한도로 **가격·재고 비교, 배송비 포함 비교, 매회 카트 확인**을 대조한다. 가격 고정·배송비만 변경, 정확히 한도와 같은 경우, 1센트 초과, 배송비 누락, 재입고, 철회를 포함한다. 전체 승인 행 중 비교 가능 비율과 누락 사유를 먼저 공개한다. 독립 카트가 검증한 적격 중 기한 내 정확한 표시, 추가 조회 수, 잘못된 표시, 다음 행사 파일 준비 시간을 함께 본다. [상품 연결 오류](launch-woo.ko.md)나 미상 금액을 무료로 판정한 사례가 하나라도 있으면 자동 알림을 보류한다.
