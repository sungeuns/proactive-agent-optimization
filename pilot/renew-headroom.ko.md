# 보류 수량이 반영된 가격표를 기기 안에서 읽기

[브라우저에서 실습](../docs/renew-headroom.ko.html#try)하거나 Node.js로 [예시 가격표](../examples/renew-headroom/stock.csv)를 읽습니다. 가격표와 출력은 파일이나 표준 입출력으로만 다룹니다. 매장 요청, 저장소 연결, 장바구니 변경, 구매, 발송은 없습니다. 예시 데이터로 먼저 실행하세요.

## 판매자

공개가 승인된 단일 매장·단일 배송 조건의 합성 자료를 쓰세요. 재고를 관리하고, 새 방문자가 단품 한 개를 살 수 있고, 예약 주문과 묶음 조건이 없는 상품만 다룹니다. CSV는 `sku,regular,price,shipping,on_hand,held` 여섯 열입니다. 상품 코드는 영문 대문자로 시작하고 대문자, 숫자, 하이픈을 포함한 32자 이내입니다. 같은 코드가 두 번 나오면 멈춥니다. 원화 가격과 배송비, 보유 수량과 이미 보류된 수량은 10자리 이내 정수로 적습니다. 따옴표, 천 단위 구분, 음수, 고객 정보는 넣지 마세요. 512개 상품, 65,536바이트까지 받습니다.

```sh
node tools/offerwatch_renew_stock.cjs publish SEOUL 100 160 < examples/renew-headroom/stock.csv
```

매장, 관측 초, 종료 초를 같은 기준으로 줍니다. 첫 칸은 실험용 형식 이름입니다. 각 상품 행은 코드·정상가·현재가·배송비와 보유 수량이 보류 수량보다 큰지의 참거짓만 남깁니다. 정확한 수량을 없애도 값의 변화로 매장 상황을 추정할 수 있습니다. 제삼자에게는 승인 없이 공유하지 마세요.

## 비서

아래는 공개 예시만 파이프로 연결합니다. 실제 개인 정보는 명령행에 올리지 마세요. 관심 목록은 쉼표로 구분한 상품 코드 최대 64개입니다. 검토 시점은 102초, 배송 포함 한도는 12,000원입니다.

```sh
node tools/offerwatch_renew_stock.cjs publish SEOUL 100 160 < examples/renew-headroom/stock.csv | node tools/offerwatch_renew_stock.cjs review SEOUL TEA-100,TEA-200 102 12000 allow
```

첫 상품은 보류 중입니다. 두 번째 상품이 11,400원으로 `check`가 됩니다. 정상가보다 낮은 후보 중 배송 포함 최저가를 고르고 동률이면 코드순입니다. 예시 첫 상품의 보류 수량을 0으로 바꾸면 10,600원으로 바뀝니다. 후보 없음은 `hold`, 동의 철회는 `deny`를 입력해서 `revoked`, 예시 5초 초과는 `refresh`, 종료까지 2초 미만은 `late`입니다. 이 시간은 실습 설정입니다. 실험에서는 1초 안에도 바뀌었습니다. 새 행사인지는 등록 뒤 정상가 이력과 대조해야 합니다.

[라이브러리](../tools/offerwatch_renew_stock.cjs)의 `compare`는 같은 시점의 별도 견적이 있다고 가정해 값이 일치하는지만 검사합니다. 아래는 가짜 시계와 가짜 확인값을 사용합니다.

```js
const stock = require("./tools/offerwatch_renew_stock.cjs")
const csv = require("node:fs").readFileSync("examples/renew-headroom/stock.csv", "utf8")
const doc = stock.publish(csv, "SEOUL", 100, 160)
const receipt = ["SEOUL", "TEA-200", 102, 1, 8900, 2500, 11400, "KRW", false]
console.log(stock.compare(doc, "SEOUL", "TEA-100,TEA-200", 102, 12000, true, receipt))
```

마지막 값은 입고 대기 여부입니다. 모르면 `false`로 간주하지 마세요. 검산값이 일치하면 `matched`를 돌려줍니다. 명령행 `compare`를 쓰면 나머지 인자는 `review`와 같고 입력은 `[doc,receipt]`를 공백 없이 한 줄로 직렬화한 JSON입니다. 검사기는 발급자, 요청 식별자, 재사용과 서명을 검증하지 않습니다. 이 값을 주문이나 알림 권한으로 쓰지 마세요. 연동 평가에서는 매장과 상품 옵션을 고정하고 표시 직전에 승인된 최신 견적과 동의, 중복 이력, 마감 시각을 별도로 확인하세요.
