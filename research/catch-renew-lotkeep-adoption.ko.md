# 비서가 꺼진 사이 내 주문이 다시 가능해졌을까

2026년 12월 30일 · LotKeep 판매자 도입 제안

**침구점부터 시험하자.** 퀸 2개와 싱글 1개는 합계 상한이 3개인 동안에도 담을 수 있다. 짝수 제한이 풀리면 같은 가격에 세 개를 다시 담을 수 있다. 비서가 중간 변화를 놓쳤다면 판매자가 보관한 **조합별 마지막 주문 불가 순번**으로 둘을 구별할 수 있다.

## 공식 자료에서 확인한 기존 기능

| 대상 | 공식 문서에 나온 기능과 발표 내용 |
|---|---|
| WooCommerce | [Back In Stock 운영 안내](https://woocommerce.com/document/back-in-stock-notifications/store-owners-guide/)는 상품·옵션 재입고 메일에 최소 재고 기준, 대기 중 재품절 시 발송 취소, 같은 고객·옵션의 한 시간 내 반복 억제를 설명한다. [Min/Max Quantities](https://woocommerce.com/document/minmax-quantities/)는 옵션별 한도와 여러 옵션을 합산하는 규칙을 지원한다. |
| Shopify | [웹훅 안내](https://shopify.dev/docs/apps/build/webhooks)는 전달 누락과 순서 역전을 고려해 정기적으로 원본과 대조하도록 권한다. [2026년 10월 공개한 Events](https://shopify.dev/changelog/blog/next-generation-events-are-now-generally-available)는 구독할 필드와 수신 데이터를 고를 수 있다. [옵션 수량 규칙](https://shopify.dev/docs/api/storefront/latest/objects/QuantityRule)에는 최솟값·최댓값·증가 단위가 있다. |
| Adobe | [12월 16일 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 Personal Agent Optimization의 유입·의도 분석과 Commerce Business Agent를 통한 상품·가격·판촉 제안을 구분한다. [AEM 12월 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에는 에이전트 방문 집계와 사이트 점검이 나온다. |

공개 원문에서 **비서 재시작 후 특정 조합의 주문 제한 해제를 알린 정확도**는 찾지 못했다. Shopify·Adobe 연동과 WooCommerce 유료 확장 설치 없이 진행해 제품 간 성능 비교는 미정이다.

## 어디에서 효과가 있었나

[격리 매장 실험](catch-renew-lotkeep-woo.ko.md)의 2+1 주문 60개 장면에서 중간에만 실패한 32건 중 28건을 알림 후보로 복구했다. 계속 가능했던 28건에는 재알림이 없었다. 순번 공백만 보면 32건을 모두 찾지만 20건을 잘못 알렸다. **세 수량표를 모두 받은 비서와 정확도는 같았다.** 판매자가 놓친 변화는 최신 표로 복구할 수 없다. 해석할 수 없는 규칙은 미상으로 남겨 4건을 놓쳤다. [가격만 올랐다 돌아온 경우](catch-renew-lotkeep-evidence.ko.md)는 별도 이력이 필요하다.

## 현장 검증 제안

[비서 재시작](catch-renew-lotkeep-plan.ko.md) 후 조합별 이력이 행사 중 적시 알림을 늘리는지 검증한다.

1. **2주간 발송 없이 관측한다.** 한 매장·한 배송권역·두 옵션에서 네 수량 조합만 다룬다. 규칙·선점·재고가 바뀌면 표와 순번을 저장하고 정기 대조한다. 개인 예산과 관심 조합은 기기에 둔다. 카트 검증 기록으로 구독 1,000일당 부재 중 복귀 건수와 미상률을 센다. 드물면 연동 확대를 보류한다.
2. **반복 알림에 동의한 계정을 무작위로 나눈다.** 가격·재고·수량표와 알림 채널은 같게 두고 한 군에만 이력을 적용한다. 기존 재입고 메일은 유지하고 양쪽에 같은 1시간 중복 제한을 적용한다. 배송 포함 예산과 현재 카트를 재확인하고, 확인 실패·동의 철회·행사 종료 시 알리지 않는다.
3. **실제 표시와 비용으로 결정한다.** 주지표는 독립 검증한 복귀 기회 중 다시 막히거나 행사가 끝나기 전에 정확한 알림이 500ms 이상 표시된 비율이다. 비서가 늦게 켜진 기회도 분모에 둔다. 표시 후 30초 이상 구매 가능한 비율, 오안내·중복·해지, 카트 호출, 복귀당 전송량과 구매 완료도 센다. 예비 빈도로 표본 수와 허용 비용을 미리 정하고 계정별 반복을 반영한 95% 신뢰구간으로 판단한다. 적시 표시 개선이 불확실하거나 오안내·해지·비용이 사전 한도를 넘으면 확대하지 않는다.
