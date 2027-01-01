# 상품 목록을 UCP 일괄 조회 요청으로 옮기기

[매장별 옵션 대응표 예시](../examples/stow/variants.json) · [요청 작성기](../tools/stow_lookup.cjs) · [응답 순서와 모호한 결과 시험](../tests/stow-lookup.test.cjs)

같은 매장의 관심 상품을 함께 읽을 수 있는지 먼저 확인한다. [UCP Catalog Lookup 명세](https://ucp.dev/2026-08-25/specification/shopping/catalog/lookup/)는 여러 상품 ID나 옵션 ID를 한 번에 처리하는 조회를 정의한다. SKU의 직접 지원 여부와 허용되는 최대 개수는 매장에 따라 다르다. 명세가 권장하는 최소 지원 개수는 10개다. 실습에서 비교한 16개를 모든 매장이 수용한다고 가정할 수 없다.

## 로컬 예제

프로젝트 또는 실습 키트를 푼 위치에서 다음을 실행한다. Node.js 24 외에 추가 패키지는 필요 없다.

```sh
node tools/stow_lookup.cjs
node --test tests/stow-lookup.test.cjs
```

출력은 두 개의 요청 본문을 담은 배열이다. 배열의 **각 원소**가 `POST /catalog/lookup`에 대응하는 예시 본문이다. 예시 매장의 상한은 일부러 2개로 설정했다. 실제 매장에서 지원하는 개수는 연결 전에 확인한다.

```js
const {prepare, correlate} = require("./tools/stow_lookup.cjs");
const mapping = require("./examples/stow/variants.json");
const selected = [["X00", "X01", "X02"]];
const draft = prepare(selected, mapping, "lab", 2);
const products = [{variants: [
  {id:"lab-var-001", inputs:[{id:"lab-var-001", match:"exact"}]},
  {id:"lab-var-000", inputs:[{id:"lab-var-000", match:"featured"}]}
]}];
console.log(correlate(draft[0], products));
```

`lab-var-001`은 정확히 한 번 일치했고, `lab-var-000`은 대표 옵션으로 표시되어 미확정이다. 제품이 여러 개여도 배열 위치로 대응시키지 않는다. 이 실험에서는 요청한 옵션 ID가 실제 옵션 ID와 동일하고 해당 입력이 한 번만 명시적으로 정확히 일치해야 한다. 명세가 허용하는 더 넓은 대응을 인식하지 못할 수 있다.

## 연결할 때 지켜야 할 경계

- [상품 코드 묶음](stow-prices.ko.md)은 한 매장에 한정된다. 코드 파일 자체에는 발행자 정보가 없다. 다른 매장의 파일을 섞으면 같은 코드라도 다른 상품이 될 수 있다. 신뢰하는 연결에서 받은 매장 식별자와 검증된 일대일 대응표를 함께 사용한다.
- 응답 예시는 상품 옵션 부분만 발췌한 합성 입력이다. 실제 연결에서는 상점 기능 탐색, 버전·인증·요청 헤더, 응답 메타데이터와 스키마를 먼저 확인한다. 이 코드는 네트워크 호출, 전체 UCP 적합성 검증, 결제액 보증이나 구독 처리를 수행하지 않는다.
- 등록 파일을 전송하려면 별도 동의가 필요하다. 옵션 ID도 고객 관심사를 드러낸다. 기기 예산과 할인가 기준은 조회에 넣지 않는다.
- 대응을 확인한 뒤에도 수량, 재고, 권역, 필수 비용과 유효기간을 확인한다. 묶음 조회가 성공해도 단품 가격을 확정할 수 없으면 표시를 보류한다. 단품 견적은 사용자가 허용한 범위에서만 다시 확인한다.
