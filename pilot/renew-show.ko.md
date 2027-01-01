# 판매자와 개인 비서를 한 기기에서 시험하기

**첫 실행은 1분 이내에 끝낼 수 있다.** `OfferWatch-Showcase.zip`을 새 폴더에 풀고 `renew-show.ko.html`을 연다. 판매자라면 **매장 검사**에서 우편 구역을 바꿔 보고, 비서 개발자라면 **비서 연결**에서 표시 도중 **잠깐 숨기기**를 누른다. HTML 한 파일만 받은 경우 하단에서 같은 `OfferWatch-Show.pyz`를 받을 수 있다. 계정, 알림 권한과 외부 연결은 필요 없다.

## 판매자가 먼저 확인할 것

합성 WooCommerce 매장에서 수집한 두 CSV의 1~4판이 포함돼 있다. 전체 저장소 사용자는 `python3 -B -S -m optional.catch_renew_clerk --csv 63122 4 > 63122.csv`로 같은 자료를 만들 수 있다. 아래 명령은 묶음의 루트에서 실행한다. Linux, Python 3.12 이상과 JSON 함수를 지원하는 SQLite가 필요하다.

```sh
python3 -I -B OfferWatch-Show.pyz inspect 63122.csv
python3 -I -B OfferWatch-Show.pyz inspect 04524.csv
python3 -I -B OfferWatch-Show.pyz demo
```

- 첫 파일에서는 `observed`와 최저·최고 한도 100000, 근거 3판이 나온다. 배송 포함 99,000원으로 시작해 100,000원, 100,001원, 100,000원이 됐다. 두 번째 파일은 3판에도 한도를 넘지 않아 `none_observed`다.
- 첫 판과 마지막 판이 모두 구매 가능한 경우에 한해, 두 합계 중 큰 금액부터 중간에 구매 가능했던 최고 합계에서 1원을 뺀 금액까지가 확인된 한도 구간이다. 처음부터 한도 밖이었던 구독의 첫 알림은 이 검사 대상에서 제외한다. 수량 하나, 원화, 개인 혜택 없는 같은 상품·같은 구역만 쓴다.
- 누락된 판이 있어도 남은 근거에서 확인되는 한도는 보여 준다. 구간 밖의 한도가 전부 무효라는 뜻은 아니다. 근거도 없고 누락이 있으면 `incomplete`, 양 끝에 구매 불가가 있으면 `unavailable`이다. 수집을 처음부터 건너뛰면 연속 번호만으로 공백을 식별할 수 없다. 오래된 CSV도 과거 분석에는 쓸 수 있다. 새 알림의 자료로 재사용할 수 없다.
- `demo`는 위 가격으로 시각을 새로 구성한다. 모의 카트와 타이머로 표시권 반납 및 재선점, 이전 소유자 거절, 마지막 영수증 확인, 두 번째 인출 방지를 검사한다. 실제 브라우저 동작은 HTML에서 따로 확인한다.

실험용 매장을 연결하려면 [WooCommerce 수집기](renew-clerk.ko.md)를 사용한다. 상품 가격 외에 지역 요금과 재고 보류·해제까지 저장된 다음 수집해야 한다. 주문이나 고객 계정은 필요 없다. 여러 저장 시점의 상품 최고가와 배송 최고가를 합치면 실재하지 않은 가격을 만들 수 있다.

## 비서가 보관할 것

한 장부를 한 사람·한 매장·한 상품·한 배송 구역에만 쓴다. 신뢰하는 로컬 호스트가 사용자의 요청과 동의, 한도, 기간을 관리한다. 실험용 비공개 폴더에서만 실행한다. `start`는 새 장부와 현재 가격이 필요하다. 예시 CSV 두 개는 이미 만료됐다. 아래는 호스트가 호출할 순서다. 입력 파일은 해당 시점마다 준비해야 한다.

```sh
umask 077
home=$(mktemp -d)
db="$home/private.sqlite"
python3 -I -B OfferWatch-Show.pyz start "$db" first.csv 100000 --consent
python3 -I -B OfferWatch-Show.pyz sync "$db" history.csv
```

- CSV의 첫 줄은 `shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms`다. 같은 매장·상품·5자리 구역을 반복하고, 증가하는 판과 UTC 밀리초, 원 단위 단가와 배송비, 0 또는 1, 만료 시각을 쓴다. 한 파일은 4 MiB 이내이고 최대 2만 행이다. 수신함은 등록 시점부터 계산한다.
- `sync`가 `ask`이면 발급된 티켓을 보관하고 해당 구역의 장바구니를 새로 확인한다. 카트 호출은 호스트 책임이다. `incomplete`는 원판 보완, `hold`는 입력과 장부 점검, `skip`은 침묵이다. `refresh`이면 새 가격과 배송비를 동기화한다. 판매자 시각에서 30초가 지나거나 기한이 먼저 오면 후보는 만료된다.
- `confirm`의 JSON은 `{"scope":["PocketLab","CL-101","63122"],"revision":4,"ticket":"발급값","unit":96000,"fee":4000,"available":true,"checked":0,"until":0}` 모양이다. 실제 티켓, 현재 카트 응답과 유효 기한을 써야 한다. JSON 파일은 모두 ASCII, 공백 없는 한 줄로 저장한다. Python에서는 `json.dumps(value, separators=(",", ":"), ensure_ascii=True)`를 사용한다.
- 사용자의 한도, 구역, 장부 경로, 티켓, 표시권, 영수증과 표시 시각을 공개 파일이나 모델 프롬프트에 넣지 않는다. 현재 상품 조회와 카트에는 매장에 필요한 정보가 전달된다.

```sh
python3 -I -B OfferWatch-Show.pyz confirm "$db" "$home/cart.json"
python3 -I -B OfferWatch-Show.pyz claim "$db" 6000 > "$home/handle.json"
python3 -I -B OfferWatch-Show.pyz check "$db" "$home/handle.json"
```

1. `claimed`일 때만 해당 시도 전용 파일을 보관한다. `busy`, `late`, `empty`이면 띄우지 않는다. 장부 잠금 대기로 회신이 늦을 수 있다. 표시 직전 `check`가 `live`인지 다시 확인한다. 표시권은 1,001~30,000ms이고 그 전에 가격 기한이 끝날 수 있다. 장부의 표시권 정리를 위해 첫 선점 시 SQLite 트리거가 설치된다.
2. 로컬 호스트만 `handle.json` 전체를 갖는다. 같은 기기의 신뢰하는 화면에 `status`, `message`, `lease_until`만 전달한다. 묶음의 `tools/offerwatch_renew_show_browser.js`를 일반 스크립트로 먼저 읽고 아래처럼 사용한다. `card`는 별도 자식이나 가림이 없는 텍스트 전용 요소다. 시각 회신은 해당 표시권을 선점한 호스트에만 돌려준다.

```js
const controller = new AbortController();
card.textContent = OfferDisplay.text(view);
const samples = await OfferDisplay.observe(card, view, controller.signal);
card.textContent = "";
```

3. 관측 중에도 새 판·철회·만료를 감시해 즉시 `controller.abort()`와 카드 제거를 실행한다. 브라우저 자동 호출, 독립 실행 스케줄러, 장부와 탭의 통신은 호스트가 제공한다. 연속 1초 이상이고 표본 간격이 150ms 이하인 관측 시각 배열만 `samples.json`에 쓴다. 값은 UTC 밀리초 정수다. 표본을 만들거나 서로 다른 두 화면을 합치면 안 된다. 탭 가시성과 영역, 문자열, 9개 지점의 가림을 확인한다. 다른 프로그램이 가린 창, 터치 이벤트를 통과시키는 덮개, 실제 열람까지 판정할 수 없다.
4. 표본이 부족하고 화면이 닫혔다면 `release DB HANDLE`로 반납한다. 발신자가 중단되면 다음 호스트가 만료 후 재선점할 수 있다. 이미 화면이 떴지만 기록이 없다면 중복될 수 있다. 남은 시간과 사용자 재알림 설정을 먼저 확인한다. 이 장부에서 구버전 `take`를 함께 호출하면 표시 확인 전에 후보가 사라질 수 있다. 이 실습 파일에는 `take` 명령을 열어 두지 않았다.

```sh
python3 -I -B OfferWatch-Show.pyz finish "$db" "$home/handle.json" "$home/samples.json"
python3 -I -B OfferWatch-Show.pyz receipt "$db" "$home/handle.json"
```

`confirmed`이면 해당 후보가 닫힌다. `stale`은 만료·교체·권한 변경 등을 뜻한다. `insufficient`이면 증거가 부족하다. 완료 응답이 사라지면 같은 회차로 `receipt`를 먼저 조회한다. 장부는 최신 확인 한 건만 보관한다. `read DB`와 `mcp DB`는 읽기 전용이다. 사용자 요청 철회 시 즉시 카드를 닫고 `python3 -I -B OfferWatch-Show.pyz revoke "$db"`를 실행한다. 이 작업은 장부의 구독 정보와 영수증을 논리적으로 지운다. 호스트가 만든 임시 파일과 백업의 수명은 별도로 관리한다.
