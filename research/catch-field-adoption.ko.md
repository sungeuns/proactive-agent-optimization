# 이미 있는 상품 페이지로 어디까지 할인을 알아볼 수 있을까

2026년 12월 29일 · [이전 판매 시각 조사](market-starts.ko.md) · [매장 회차 실험](catch-origin.ko.md) · [기기 재접속 실험](catch-delta.ko.md)

**첫 연동에서는 매장이 이미 내보내는 판매가와 기간을 정확히 읽고, 같은 조건으로 행사를 다시 열 때만 판매자 회차의 추가 효과를 검증한다.** 공식 예제 6개에서 공개 가격을 정확히 고르는 것과 기존 행사를 새 행사와 구분하는 것은 서로 다른 문제였다. 아래에는 새로 계산한 결과와 후속 현장 시험 설계를 구분했다.

## 기존 판독기를 먼저 개선한 결과

[Google 상품 목록 공식 문서](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing)의 **Sale duration** 2개와 **Member prices** 4개 예제를 순서대로 읽었다. 두 번째 절의 예제는 발췌된 `offers` 키 바깥에 중괄호만 보충했다. 모든 예제에서 비회원이 지금 살 수 있는 상품 가격을 문서 설명과 대조했다. GBP 단위이며 배송비와 할인 적용 시점은 채점하지 않았다.

| 예제 | 문서상 일반 가격 | Offer.price만 사용 | 나온 가격 중 최저 | 공개 활성 가격 판독 |
| --- | ---: | ---: | ---: | ---: |
| 기간 1 · 제안에 기간 표기 | 10 | 10 | 10 | 10 |
| 기간 2 · 가격 명세에 기간 표기 | 10 | 누락 | 10 | 10 |
| 회원 1 · 공개가 직접 표기 | 10 | 10 | 8 | 10 |
| 회원 2 · 공개가도 명세에 표기 | 10 | 누락 | 8 | 10 |
| 회원 3 · 기존가와 여러 등급 | 9 | 누락 | 7 | 9 |
| 회원 4 · 포인트 | 10 | 10 | 10 | 10 |

직접 필드와 최저가 규칙은 각각 3/6, 활성 가격 판독은 6/6이었다. 상품 가격 상한이 8파운드라면 최저가 규칙은 비회원에게 세 번 잘못된 후보를 낸다. 이들 여섯 예제에 `Offer.identifier`는 없었다. 예제는 판독기 검사용이고 실제 매장의 빈도나 기기 도착률은 알 수 없다.

- 제안과 바로 아래 `priceSpecification` 객체 또는 배열을 펼친다. 숫자 가격이 있고 회원 등급 제한과 가격 종류가 없는 일반 가격 노드가 하나인 경우를 골랐다. 코드의 입력은 예제 한 개에서 읽은 `offers` 객체다. 실제 연동에서 중복 활성 가격이 불일치하면 검산 전 보류한다. Google 검색은 두 위치에 활성 가격이 모두 있으면 제안의 직접 가격을 우선한다고 설명한다.
- 선택한 가격과 같은 노드에서 기한을 읽는다. 기간 1은 제안의 `priceValidUntil`에 시각과 오프셋까지 있고, 기간 2는 활성 가격 명세에 `validThrough`가 있다. 취소선 가격이나 회원가에서 날짜를 가져와 채우지 않는다. [Schema.org의 priceValidUntil](https://schema.org/priceValidUntil)은 기대 유형으로 Date를, [validThrough](https://schema.org/validThrough)는 Date와 DateTime을 열거한다. Google 예제와 어휘 정의 사이에 차이가 있다. 신규 연동은 [validFrom](https://schema.org/validFrom)과 `validThrough`에 오프셋을 포함하고 매장의 종료 순간 포함 여부를 확인한다. 날짜만 있으면 마지막 유효 초를 추측하지 않는다.

```js
function readExample(offer) {
  const nodes = [offer, ...[].concat(offer.priceSpecification ?? [])]
  const priced = nodes.filter(row => Number.isFinite(row.price))
  const active = priced.filter(row => !row.validForMemberTier && !row.priceType)
  if (active.length !== 1 || active[0].priceCurrency !== "GBP") throw Error("review")
  return [offer.price ?? null, Math.min(...priced.map(row => row.price)), active[0].price]
}
```

## 과거 공개 자료에 회차로 쓸 만한 필드가 있었나

기존 [표본 선정과 사용 조건](market-sample.md)을 그대로 두고 [Web Data Commons 2024-12 Product](https://webdatacommons.org/structureddata/2024-12/stats/schema_org_subsets.html) 원본 16조각의 해시를 확인해 다시 세었다. 2024년 10월 수집한 자료 중 47,605페이지를 분석했다. 단위는 같은 페이지 안에서 직접 연결된 Product와 Offer 쌍이다. 같은 상품을 Microdata와 JSON-LD 양쪽에 쓴 페이지에서는 두 쌍으로 잡힐 수 있다. 아래 행들은 서로 겹친다.

| 조건 | 연결 수 | 호스트 수 |
| --- | ---: | ---: |
| 직접 연결 전체 | 128,576 | 512 |
| SKU와 가격·통화, 판매 가능 상태가 기재됨 | 87,827 | 336 |
| Product에 identifier 속성 있음 | 200 | 2 |
| Offer에 identifier 속성 있음 | 0 | 0 |
| Offer 노드 자체가 IRI로 표기됨 | 9,513 | 12 |
| Offer에 sku 속성 있음 | 58,920 | 84 |
| Offer의 직접 가격이 없고 가격 명세에 가격·통화가 함께 있음 | 2,563 | 8 |
| 그중 SKU와 판매 가능 상태까지 기재됨 | 2,031 | 4 |
| 제안과 직속 가격 명세에서 서로 다른 가격 표기 2개 이상 | 1,381 | 3 |

노드 주소가 있는 경우에도 새 기획마다 주소가 바뀌는지는 이 자료로 확인할 수 없다. 가격 복수 표기는 RDF 객체 문자열로 세므로 같은 금액의 다른 형식도 포함될 수 있다. 이 경로에서 `validForMemberTier`와 `priceType`은 관측되지 않았다. 몇몇 호스트에 집중된 과거 표본이다. 동적으로 생성된 화면, 다른 어휘나 API에 있는 정보는 반영하지 못한다. 이 결과를 현재 매장의 보급률로 환산하지 않는다.

## 판매자가 더 제공할 최소 정보

| 매장의 원천 | 기존 자료로 할 수 있는 일 | 회차 또는 자격 판단의 경계 |
| --- | --- | --- |
| 상품과 옵션 | [상품 변형 안내](https://developers.google.com/search/docs/appearance/structured-data/product-variants)에 따라 선택한 옵션의 SKU·GTIN, 해당 옵션을 여는 URL과 재고를 대조한다. | 묶음의 최저가가 선택한 색상·사이즈의 가격인지 확인한다. [SKU](https://schema.org/sku)만으로 새 기획을 구분할 수 없다. |
| 상품 자체 할인 | [sale_price](https://support.google.com/merchants/answer/6324471?hl=en)와 [sale_price_effective_date](https://support.google.com/merchants/answer/6324460?hl=en)의 기존 일정을 읽는다. | [Google 판촉 정책](https://support.google.com/merchants/answer/2877565?hl=en)은 상품 페이지 SKU 가격에 이미 반영한 할인을 별도 판촉 대상에서 제외한다. 기존 직접 할인에 판촉 번호를 필수로 요구하지 않는다. |
| 결제 시 추가 할인 | [판촉 ID 규칙](https://support.google.com/merchants/answer/7050148?hl=en)은 다른 행사에 번호를 재사용하지 않도록 하며 상품당 최대 10개 연결을 허용한다. [판촉 자료 명세](https://support.google.com/merchants/answer/2906014?hl=en)에서 상품 필터와 명시 연결을 모두 적용하고 사용 코드는 따로 읽는다. | [승인된 판촉을 데이터 소스로 정정](https://support.google.com/merchants/answer/13506134?hl=en)하려면 새 번호로 올려 기존 판촉을 끝내고 관련 상품을 다시 연결한다. 같은 기획을 수정해도 외부 번호가 바뀔 수 있다. 반대 방향으로는 매장 자체 혜택 번호를 재활용한 새 기획도 있다. |
| 공개 시점과 채널 | [Merchant API 판촉](https://developers.google.com/merchant/api/reference/rest/promotions_v1/accounts.promotions)은 검증할 수 있는 기간, Google 노출 기간, 적용 채널과 게재 위치를 구분한다. | Google 표시 시각을 매장의 적용 시각으로 쓰지 않는다. 온라인이라는 표지만으로 앱과 모바일 웹의 자격이 같다고 처리하지 않는다. |

판매자와 이미 연동한 경우 내부 기획과 외부 번호의 유효 시점별 대응표를 먼저 쓴다. 예를 들어 판촉 번호 A를 승인 후 정정해 B로 이관하면 동일 기획 R1로, 다시 같은 가격의 독립 행사를 열면 R2로 연결한다. 기기에서 매장·지점·채널·선택 SKU·기획을 함께 대조한다. 매장 내부 번호가 공개 불가이면 공개용 불투명 코드를 쓴다. 이 조사에서는 판매자 계정을 연결하지 않았다. 외부 비서가 Google의 판매자 전용 자료를 임의로 읽을 수 있다고 가정하지 않는다.

일반 HTML에 기존 표준 마크업이 있을 수 있다. [WHATWG HTML 문서](https://html.spec.whatwg.org/multipage/dom.html#custom-data-attribute)는 `data-*`를 해당 페이지나 앱 내부 용도로 설명한다. 매장과 비서가 사전 합의한 비교군으로만 사용한다. 여러 도구에 같은 의미를 전달하려면 기존 Microdata 또는 JSON-LD로 가격과 기간을 싣고, 매장이 공개하기로 한 경우에 한해 [identifier](https://schema.org/identifier)와 [propertyID](https://schema.org/propertyID)를 사용해 해당 제안을 식별하는 키의 뜻을 밝힐 수 있다.

```json
{"identifier":{"@type":"PropertyValue","propertyID":"offerEpisode","value":"E24"}}
```

위 조각은 특정 상품·채널의 Offer에 붙이는 합의 예시다. `offerEpisode`는 사설 필드명이며 Google의 판촉 ID 대응표에는 Schema.org 속성이 지정돼 있지 않다. 공개 검색용 마크업은 [페이지 표시 내용 기준](https://developers.google.com/search/docs/appearance/structured-data/sd-policies)을 따라야 한다. 사용자가 볼 수 없는 내부 상태는 시험 전용 파일로 분리한다. 기존 식별자를 덮어쓰지 않는다.

## 현장 비교를 중단하거나 채택할 기준

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 변경 기록](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)이 다루는 방문·작업 통계에는 규약 파일 점검도 포함될 수 있다. 이 두 자료에서 사용자의 관심 등록 이후 마감 전 기기 표시율을 직접 비교한 수치는 확인하지 못했다.

1. **대조군을 분리한다.** 실제 원본 페이지에서 보이는 가격·기간, 기존 Microdata와 JSON-LD, 이미 허가된 피드를 기존 최선의 방식으로 함께 읽는 기준을 둔다. 별도 복제 환경에서는 같은 가격·기간·재고·통화를 HTML 또는 구조화 응답으로 주고 양쪽에 회차를 넣거나 뺀 네 조합을 비교한다. 정보가 같을 때의 형식 차이와 같은 형식에서 회차를 추가한 차이를 나눠 보고한다. 기존 마크업 안에 회차가 이미 들어 있었다면 이를 지운 조건을 상용 기준으로 보고하지 않는다.
2. **노출과 판독을 분리한다.** 등록 시점, 캐시 관측 시각, 변경 알림, 재시도, 검산 허용 횟수, 화면 체류 기준을 고정한다. 순수 판독 시험과 실제 캐시·전송 조건의 시험을 분리한다. 사용자에게 동시에 여러 시험 알림을 보내지 않는다. 먼저 비발송으로 짝지어 재생하고 이후 동의한 사용자에게 하나의 방식만 무작위로 배정한다.
3. **기간·가격·정답을 독립적으로 남긴다.** 기획 원장과 별도 옵션별 장바구니를 기준으로 적격 여부를 정한다. 신규 관심, 동일가 새 회차, 같은 행사 정정·재개, 결제 추가 할인, 회원 전용, 앱 전용, 장기 단절을 따로 집계한다. 주 지표의 분모는 관심을 먼저 등록하고 해당 채널에서 실제 조건을 충족한 사용자·옵션·회차 수다. 분자는 적격 기간에 허용된 정확한 카드가 한 번만 규정 시간 이상 보인 수다. 잠든 기기, 늦은 재접속과 보류도 분모에 남긴다. 해지 뒤 표시와 자격 없는 표시를 별도로 센다. 묶음 상품의 불확실성은 매장·행사 단위로 추정한다.
4. **도입 탈락 기준을 사전에 둔다.** 철회 후 표시나 다른 옵션·회원가 오표시가 발견되면 해당 경로의 실발송을 중단하고 비발송 재현으로 돌아간다. 새 기획을 독립적으로 확인할 자료가 없는 지점은 회차 효과 검증에서 제외하고 제외율을 보고한다. 강한 기존 경로보다 마감 전 표시가 늘지 않고 매장 작업 시간과 사용자 비용도 줄지 않으면 새 게시 경로를 추가하지 않는다. 정보가 같은 HTML과 구조화 응답의 성적이 같고 회차 추가에서만 차이가 나면 판매자의 우선 과제는 기존 응답에 신뢰할 수 있는 회차를 연결하는 것이다.

첫 현장 시험은 과거 기획표와 판매가 이력을 보존하면서 비회원 단품 할인과 동일가 재개가 모두 있는 매장 한 곳에서 한다. 소비자가 이미 봤던 행사라도 더 싼 가격을 원할 수 있으므로 ‘새 회차마다 한 번’과 ‘목표가를 다시 통과하면 알림’은 별도 동의로 구분한다. 기기 표시 여부를 확인할 수 없으면 성공으로 세지 않고 관측 불가 건수도 함께 공개한다. 초기에 보관한 행사와 신규 행사, 직접 할인과 쿠폰을 섞은 평균만으로 도입을 결정하지 않는다.

## 웹 표본 재집계

[WDC 사용 범위와 인용](https://webdatacommons.org/structureddata/schemaorg/)에 따라 연구용 집계만 제공한다. Alexander Brinkmann, Anna Primpeli, Christian Bizer의 *The Web Data Commons Schema.org Data Set Series* (WWW ’23 Companion, 2023)를 참고했다. 기존 원본 조각이 있는 환경에서 프로젝트 루트 기준으로 다음 Python 코드를 실행한다. 개별 판매자 정보와 원문은 내보내지 않는다.

```python
from collections import Counter, defaultdict
from optional import market_sample as m, market_dates

count, hosts = Counter(), defaultdict(set)
terms = dict(m.TERMS)
for key in ("identifier", "validForMemberTier", "priceType"):
    for scheme in ("http", "https"):
        terms[f"<{scheme}://schema.org/{key}>".encode()] = key

for host, rows in market_dates.pages():
    graph = defaultdict(lambda: defaultdict(set))
    products, offers = set(), set()
    for _, s, p, o in rows:
        if p == m.TYPE:
            if terms.get(o) == "Product":
                products.add(s)
            if terms.get(o) == "Offer":
                offers.add(s)
        elif p in terms:
            graph[s][terms[p]].add(o)
    for product in products:
        for offer in offers & graph[product]["offers"]:
            f = m.fields(graph, product, offer)
            g = graph[offer]
            ids = g["identifier"]
            prices = [g] + [graph[x] for x in g["priceSpecification"] if x != offer]
            flags = {
                "links": True, "basic": f["basic"],
                "product_id": graph[product]["identifier"],
                "offer_id": ids,
                "offer_iri": offer.startswith(b"<"),
                "offer_sku": g["sku"],
                "spec_only_basic": not g["price"] and f["basic"],
                "spec_only": not g["price"] and f["priced"],
                "member": any(x["validForMemberTier"] for x in prices),
                "price_type": any(x["priceType"] for x in prices),
                "multiple": len(set().union(*(x["price"] for x in prices))) > 1,
            }
            for label, present in flags.items():
                if present:
                    count[label] += 1
                    hosts[label].add(host)
for label in flags:
    print(label, count[label], len(hosts[label]))
```
