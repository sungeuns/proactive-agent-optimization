# 여러 상품을 각각 한 개씩 살 때의 할인 등록

[공개 가격표 예시](../examples/stow/public.json) · [로컬 계산기](../tools/stow.cjs) · [검증](../tests/stow.test.cjs)

배송비를 한 번만 낸 묶음 카트로는 각 상품을 따로 살 때 얼마인지 알기 어렵다. 이 실습은 판매자가 같은 배송 조건에서 **각 단품 한 개의 배송 포함 총액**을 공개했고 기기가 그 출처와 최신 판을 이미 확인했다고 가정한다. 상품별 금액을 한 장에 담아도 주문은 합치지 않는다.

## 시험 실행

프로젝트 또는 압축을 푼 폴더에서 Node.js 24로 실행한다. 첫 명령은 내장 예시만 사용한다. 두 번째 명령은 지정한 공개 가격표의 형식과 합계를 검사하고 행 수와 재고 있는 행 수만 출력한다.

```sh
node tools/stow.cjs
node tools/stow.cjs --allow-local examples/stow/public.json
node --test tests/stow.test.cjs
```

아래 코드는 파일을 읽는 대신 메모리의 값을 전달하는 방법도 보여 준다. 브라우저에서 계산기를 일반 스크립트로 포함하면 같은 함수를 `globalThis.OfferWatchStow`에서 사용할 수 있다.

```js
const { plan, groups, readPublic } = require("./tools/stow.cjs");
const text = require("node:fs").readFileSync("examples/stow/public.json", "utf8");
const publicPrices = readPublic(text);
const context = { issuer: "lab", zone: "63122", revision: 1, now: 150 };
const requests = [0, 1, 2, 3].map(i => ({
  sku: "X0" + i, approved: i !== 3, anchor: 10001 + i, cap: 10000
}));
const local = plan(publicPrices, context, requests);
const publicGroups = groups(requests, 2);
```

| 상품 | 판정 | 의미 |
|---|---|---|
| X00 | `watch` | 10,001원이 기억한 기준가와 같다. 예산보다 비싸므로 이후 할인을 기다릴 수 있다. |
| X01 | `now` | 현재 10,000원으로 예산에 든다. 실제 단품 카트로 확인할 후보에 넣는다. |
| X02 | `fallback` | 재고가 확인되지 않아 해당 조건을 다시 확인해야 한다. |
| X03 | `denied` | 등록 동의가 없다. 확인과 발행에서 제외한다. |

`publicGroups`는 `[["X00","X01"],["X02"]]`다. 입력 순서를 유지하며 묶음당 최대 개수는 기본 16개다. 관심 상품 코드와 그 순서, 같은 묶음에 든 관계가 드러날 수 있다. **코드 공개에 동의한 항목만** `approved: true`로 표시한다. `groups`는 기기의 분류 결과와 무관하게 동의한 코드 전부를 담는다. 예산을 바꾸거나 재고가 달라져도 그 사실이 묶음에 반영되지 않는다. `local`과 `requests`는 기기에만 둔다.

## 유효한 가격표와 동의 범위

- 공개 가격표는 비회원 단일 배송 방법, 같은 세금·필수 비용 조건, 동일 권역과 단일 시점에 한정한다. `kind`는 `solo`, `quantity`는 1, `currency`는 KRW다. `unit`에 배송비 `shipping`과 남은 필수 비용 `fees`를 더하면 `total`과 정확히 같아야 한다. 금액은 0~999,999,999,999원의 정수이고 `stock`은 불리언이다. 회원가, 별도 쿠폰, 합배송을 섞지 않는다.
- 기기는 별도로 확인한 상점 `issuer`, 다섯 자리 우편번호 `zone`과 양의 정수 판 번호 `revision`을 `context`에 둔다. 시각은 같은 단위의 음이 아닌 안전한 정수로, `from ≤ now < until`일 때만 쓴다. 모의 시계와 판 번호는 실제 시간이나 인증을 대신하지 않는다.
- 기기의 `anchor`는 이 상점과 상품에서 사용자가 기준으로 삼은 과거 총액이고 `cap`은 개인 한도다. 기준가가 없으면 `null`로 넣는다. 한도가 기준가 이상이거나 현재 금액이 한도를 초과하면서 기준가와 다르면 확인을 보류한다. 기기가 재고나 상품을 찾지 못해도 해당 항목만 보류한다.
- `readPublic`은 예시와 같은 정수·평문 JSON을 받는다. 키 중복, 잘못된 합계, 중복 상품, 다른 범위의 항목이 섞이면 표 전체를 거부한다. 이미 객체인 가격표를 `plan`에 넣었을 때 판이나 형식이 잘못되면 동의한 항목을 모두 `fallback`으로 보낸다. 동의 목록이나 기기 조건이 잘못되면 계산을 중단한다. 가격표와 요청은 각각 10,000행까지, 묶음당 1~10,000개까지 지원한다.
- 이 도구는 상점의 신원, 총액의 진위와 실제 발행 시각을 검증하지 않는다. 전송·저장·카트 요청·알림·주문을 수행하지 않는다. 이후 카트 확인과 알림에는 각각 별도 권한이 필요하다. 확인이 불가능하거나 동의가 철회됐으면 알리지 않는다.
