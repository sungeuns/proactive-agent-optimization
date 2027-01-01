# 끊겼다 돌아오는 개인 비서와 매장을 연결하기

[실습과 파일 받기](../docs/renew-pocket.ko.html#get) · [MCP 설정](renew-pocket-mcp.ko.md) · [실험 결과](../research/catch-renew-pocket.ko.md)

## 첫 실행

[실습](../docs/renew-pocket.ko.html)에서 **빠진 B 기록 복구**를 누른다. 100,001원이었던 과거 관측 하나가 드러난다. 지역을 04524로 바꿔 같은 기록을 복구하면 한도 안에서만 변해 알림을 생략한다.

같은 페이지에서 **실습 파일 받기**를 누른다. Linux에서 Python 3.12·3.14와 SQLite로 검사했다. 표준 라이브러리만 사용한다. 아래 명령은 내려받은 폴더에서 실행한다.

```sh
python3 -I -B -S OfferWatch-Pocket.pyz demo
```

예시는 임시 전용 장부에 합성 자료를 넣어 작동을 확인하고 종료할 때 지운다. 첫 인출은 99,000원, 같은 판은 건너뜀, 다음 할인 98,000원, 철회 후 빈 수신함 순서다. 개인 계정, 실제 구독, 전송, 결제는 없다.

## 판매자

한 상품·한 요금 구역에서 상품과 배송비를 같은 시점에 관측한다. [CSV 예시](../examples/renew-landed/history.csv)의 열과 [입력 규칙](renew-landed.ko.md)을 따른다. 사용자가 볼 수 있는 매장 상태가 여러 번 바뀐다면 각각 별도 판 번호를 발급한다. 보류 재고를 제외한 실제 판매 가능 여부를 넣는다. 요금이 달라질 수 있는 공급자·옵션·지점이 다르면 같은 구독으로 묶지 않는다.

```sh
python3 -I -B -S OfferWatch-Pocket.pyz publish history.csv > public.json
```

이 명령은 공개용 요약을 표준출력에 쓴다. 원본은 매장이 보관한다. 판이 빠진 원본은 요약 생성을 거부한다. 출력 파일은 성공 여부를 확인한 다음에만 사용한다. 압축된 과거 행은 **긍정 증거만** 전달한다. 빠진 판이 있더라도 실제로 한도를 넘긴 행이 있으면 충분하다. 없을 때의 확정 판단은 원본 판이 필요할 수 있다. 판매자에게 예산을 전달할 필요는 없다.

## 기기 호스트

기기 호스트는 사용자가 동의한 상품 한 개의 전용 디렉터리와 장부를 지정한다. 예산은 원 단위다. 가격판에는 시각이 있다. 함께 제공한 CSV의 과거 시각은 실시간 입력으로 거부되므로 첫 실행에는 위의 `demo`를 사용한다. 아래는 신뢰하는 판매자의 현재 기록과 직접 연결할 때의 예시다.

```sh
mkdir -m 700 watch-private
python3 -I -B -S OfferWatch-Pocket.pyz start watch-private/price.db start.csv 100000 --consent
python3 -I -B -S OfferWatch-Pocket.pyz sync watch-private/price.db current.csv
```

- `start`는 마지막 관측을 구독 시작점으로 잡는다. 과거 알림을 소급하지 않는다. 이후 실행은 같은 장부를 사용한다. **사용자 허락 없이 구독을 만들지 않는다.**
- `sync`는 원본 CSV나 판매자가 만든 공개 JSON을 읽는다. 빠진 판은 건너뛰되 남은 관측은 기억한다. `incomplete`의 `next` 판을 보강할 때 최신 판도 함께 넣는다. 최신 판이 후퇴하거나 같은 판의 내용이 바뀌면 보류한다. `skip`이면 지금은 새 후보가 없다. `queued`는 이미 수신함에 들어간 경우다.
- `ask`는 검증 요청이다. 이때 반환한 `ticket`은 로컬 호스트에서만 사용한다. 실제 사용자 카트와 분리된 허가받은 매장 시험 세션에서 해당 상품 한 개의 합계를 구한다. 현재 공개 판과 같은 조건이어야 한다. 수량, 세금, 수수료, 쿠폰, 배송 방식이 다르면 자동 판단하지 않는다. 정해진 예산보다 높으면 생략하고, 예산 이내라도 단가나 배송비가 바뀌면 새 판을 요청한다.
- [WooCommerce 연결 함수](../tools/offerwatch_renew_pocket_woo.py)의 `verify`는 호스트가 고정한 호출 함수와 상품 식별자를 받는다. [Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 빈 게스트 카트 확인, 요금 구역 설정, 수량 1개 추가의 세 요청을 쓴다. 고객 카트를 쓰지 않도록 호스트에서 **별도 비회원 세션**을 제공하고 끝날 때 정리한다. [Cart-Token](https://developer.woocommerce.com/docs/apis/store-api/cart-tokens/)과 쿠키를 공개 기록에 넣지 않는다. 배포 파일 자체에는 외부 상점을 선택하거나 접속하는 기능이 없다.
- 다른 연결 코드를 쓰면 신뢰한 로컬 호스트만 `confirm`에 한 줄 JSON을 제공한다. 필드는 `ticket, scope, revision, checked, until, unit, fee, available`이다. 시각은 UTC 밀리초, 금액은 정수 원이다. `checked`는 검증 요청 이후 시점이어야 한다. 앱은 장부와의 일치를 확인하며 원격 응답의 진위를 인증하지 않는다. 결측·오류 시 임의의 값을 만들지 않는다.

```sh
python3 -I -B -S OfferWatch-Pocket.pyz confirm watch-private/price.db receipt.json
python3 -I -B -S OfferWatch-Pocket.pyz read watch-private/price.db
python3 -I -B -S OfferWatch-Pocket.pyz take watch-private/price.db
python3 -I -B -S OfferWatch-Pocket.pyz revoke watch-private/price.db
```

`read`와 [MCP 도구](renew-pocket-mcp.ko.md)는 후보를 읽기만 한다. `take`는 **한 프로세스만** 인출하고 마지막 안내 기준을 바꾼다. 화면 표시와 인출을 동일한 트랜잭션으로 묶지 못하므로, 인출 직후 프로세스가 종료되면 표시를 놓칠 수 있다. `revoke`는 이 장부의 구독을 중단하고 대기 후보를 지운다. 이미 인출한 결과나 기록 사본까지 회수하지는 않는다.

## 파일럿 범위

기본 보관 한도는 마지막 기준 이후 2만 행이다. 판매자 관측 뒤 최대 30초 안에서 만료까지 1초 초과 여유가 있어야 새 후보를 적재한다. 현재 판과 카트가 같은 시계와 조건을 공유한다고 가정한다. 판매자가 판을 누락한 채 연속 번호를 다시 발급하거나 허위 합계를 전달하면 알아낼 수 없다. 사용자별 쿠폰·개별 세금·복수 배송 방식은 이번 연결 범위 밖이다. 장부와 명령행에는 민감한 값이 있을 수 있다. 개인 전용 기기에서 실행하고 명령·출력을 공유 로그에 남기지 않는다. 예약과 실제 고객 전송을 자동으로 활성화하지 않는다.
