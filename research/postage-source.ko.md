# 기존 판매자 자료만으로 배송비를 읽을 수 있을까?

**보관된 실제 웹 표본에서 도착 국가 하나와 판매가 통화에 맞는 배송 정액을 읽은 경우는 128,576건 중 6건이었다.** 모두 한 호스트의 폴란드 배송 조건이었다. 한국 배송과 원화가 함께 명시된 사례는 없었다. 실제 판매자의 Google Merchant Center 상품 원본은 이 표본에 없어 해당 경로의 채택률을 계산할 수 없다.

## 실제 공개 페이지에서 읽힌 정보

[기존 Web Data Commons 표집](market-sample.md)에 쓴 2024-12 Product 자료의 압축 파일 16개에서 각 2 MiB 분량을 다시 읽었다. 두 가장자리 페이지는 제외하고 같은 페이지에서 타입이 표시된 Product가 직접 가리키는 Offer를 한 건으로 셌다. 중복 링크는 페이지 안에서만 합쳤다.

| 읽힌 정보 | 링크 수 | 해당 호스트 수 |
|---|---:|---:|
| 상품과 오퍼의 직접 연결 | 128,576 | 512 |
| shippingDetails | 265 | 4 |
| 그중 shippingSettingsLink가 있음 | 227 | 2 |
| 국가 하나와 동일 통화의 정액 하나 | 6 | 1 |
| 그중 배송비가 명시적으로 0 | 1 | 1 |
| 정액과 SKU·가격·통화·재고 상태 선언이 함께 있음 | 1 | 1 |
| 위 조건에 시간대가 있는 만료 시각까지 있음 | 0 | 0 |

마지막 세 행은 각각 정액 6건에서 조건을 검사했다. 무료와 SKU가 같은 사례라는 뜻은 아니다. 설정 링크를 따라가거나 판매자에게 요청하지 않았다. 제한된 표본에서 한 호스트를 빼면 정액 관측은 0건이다. 파일 순서와 압축에 따른 표집 편향, 동적 화면과 외부 참조 누락, 같은 상품의 반복 노출이 있다. 판매자의 출발국, 주문별 실제 배송 가능 여부, 재고와 결제 총액은 확인할 수 없다.

## 별도로 살핀 예제와 판매자 도구

- [Schema.org와 Google의 설명서 6개](offer-corpus.md)에서는 직접 오퍼 19건 중 7건에서 정액을 읽었다. 모두 미국 배송과 달러였고, 6건은 같은 예제 안에서 유일한 참조 대상을 연결해야 했다. 설명서 예시가 실제 페이지보다 완전할 수 있다.
- [Shopify 공개 템플릿과 연습 자료 9개](twin-source.ko.md)의 가격 옵션 5,629행 중 5,619행에 배송 필요가 참으로 적혔다. 9개 파일 모두 `shipping`, `free_shipping_threshold`, `shipping_label` 열은 없었다. 배송이 필요하다는 값으로 비용을 정할 수 없다.
- [프로젝트 연습용 판매자 CSV](../examples/twin/merchant.csv) 4행에도 세 열이 없다. [가상 매장 변환 실험](feed-export.ko.md)의 95개 레코드는 일부 필드만 보관해 원래 요청에 배송 속성이 있었는지 알 수 없다. 판매자의 원본 피드 분모에서 모두 제외했다.

**적용 원칙**은 배송 정보가 없을 때 가격 기준 후보를 유지하고 실제 배송지에서 카트를 확인하는 것이다. 정액을 읽으면 먼저 확인할 순서를 정하는 데 쓸 수 있다. 라벨은 대응하는 요금표가 있어야 해석할 수 있고 무료 기준만으로는 미달 시 요금을 알 수 없다. 다음 검증에는 같은 시점의 승인된 판매자 파일과 별도 카트 결과가 필요하다.

## 판독 범위와 검산

[판독기](../optional/postage_source.py)는 단일 OfferShippingDetails, 국가 코드 하나의 DefinedRegion, 판매가 통화와 일치하는 MonetaryAmount 한 개를 요구한다. 우편번호, 지역, 배송 불가, 다른 조건 또는 중복 금액이 있으면 제외한다. 국가와 통화는 대문자 두 글자와 세 글자의 형태를 확인한다. 원화와 엔화의 소수 금액은 0만 허용한다. 일반적인 RDF·피드 판독기로 확장한 결과는 아니다. CSV 열 이름은 영문 대소문자와 공백을 정리하고 괄호 앞 이름을 비교한다.

기본 검사는 [익명 집계](../results/postage-source.json)의 해시와 수치 관계를 확인한다. `--replay`는 기존 연구에서 보관한 원자료와 집계의 해시를 확인하고 모든 결과를 다시 계산한다. 네트워크를 사용하지 않는다.

```sh
python3 -B -m optional.postage_source
python3 -B -m unittest tests.test_postage_source
python3 -B -m optional.postage_source --replay
```

[WDC 자료](https://webdatacommons.org/structureddata/schemaorg/)는 연구 목적에 한정한다. Alexander Brinkmann, Anna Primpeli, Christian Bizer, *The Web Data Commons Schema.org Data Set Series*, WWW ’23 Companion, 2023. 원문, 상품 식별자와 호스트 명단은 저장 결과에서 제외했다.
