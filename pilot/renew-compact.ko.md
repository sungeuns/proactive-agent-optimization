# OfferWatch Compact · 변경된 할인만 전송하는 매장과 개인 비서

정상가에서 직접 등록한 상품의 배송 포함 합계가 한도 이내로 내려가면 비서가 알려 준다. 매장은 승인한 상품의 현재 공개 정보를 제공한다. 관심 상품과 예산은 각 기기에 둔다. 프로토타입의 대상은 원화 단순 상품을 취급하는 WooCommerce 시험 매장이다.

## 연결 전 1분 시험

Linux와 Python 3.11 이상에서 압축을 풀지 않고 실행할 수 있다. 검증한 Python은 3.12와 3.14다. 다음 명령은 외부 접속 없이 실행된다.

```sh
python3 -I -B -S OfferWatch-Compact.zip demo
python3 -I -B -S OfferWatch-Compact.zip compare --sample 100
python3 -I -B -S OfferWatch-Compact.zip compare --sample 1000 --restart 10
```

데모는 정상 수신과 중간 메시지 유실을 각각 재생한다. 두 번째 경우 이전 목록을 버리고 새로 확인한 가격으로만 100,000원 후보를 만든다. 마감 뒤에 도착한 과거 가격은 사용하지 않는다. 실제 OS 알림과 혼동하지 않는다.

## 어느 방식을 쓸까

- 단발 조회이거나 가격이 거의 바뀌지 않으면 예약 시각과 정기 조회를 먼저 시험한다. 이미 전체 목록을 연속 압축한다면 그대로 유지하는 것이 유리할 수도 있다.
- 큰 목록의 일부만 자주 바뀌고 사용자가 계속 연결한다면 변경분과 연속 gzip을 함께 비교한다. 첫 응답과 재접속 때는 항상 전체 목록을 받는다. 전체 가격이 함께 바뀌면 전송 이점이 작다.
- 실제 매장 분석은 허가받은 공개 Bulletin 응답만 사용한다. 시각 순서대로 한 줄에 JSON 한 개를 담은 UTF-8 파일을 로컬에서 읽는다. 고객 로그나 로그인 정보, 장바구니와 비공개 조건은 넣지 않는다.

```sh
python3 -I -B -S OfferWatch-Compact.zip compare < public-bulletins.jsonl
python3 -I -B -S OfferWatch-Compact.zip compare --restart 20 < public-bulletins.jsonl
```

2~10,000줄, 한 줄 256KiB, 전체 32MiB까지다. 각 줄은 아래에 설명한 공개 할인 목록 전체 응답이어야 한다. 오류나 일부 목록은 통째로 거부한다. 시간순 기록의 비용만 계산하고 과거 데이터를 알림으로 보내지 않는다. 예시 입력은 다음과 같다.

```jsonl
{"v":1,"at":1800000000,"items":[],"next":null,"more":false}
{"v":1,"at":1800000005,"items":[[10,"CL-01",120000,95000,5000,true,95000,1800000004,1800000040]],"next":null,"more":false}
```

출력의 `event_bytes`는 첫 판을 포함한 전체 목록(whole), 변경분(compact), 각각의 연속 gzip(_gzip) 본문 바이트다. `initial_bytes`는 그중 연결 첫 판의 합계다. `--restart 20`은 20판마다 새로 연결한다는 가정이다. 0은 연속 연결이다. `smallest_event_body`는 이 기록에서 본문이 가장 작았던 방식이다. 이벤트마다 동기 배출하며 마지막 gzip 종료 바이트는 제외한다. 중계기 원본 조회, 네트워크 헤더, TLS, 유지 신호, 복구와 서버 운영비는 따로 비교한다.

## 판매자 · 공개할 상품 지정

1. 단일 WordPress 시험 사이트에 WooCommerce와 키트 안의 `offerwatch-bulletin-woo.zip`을 설치한다. 이전 Bulletin이 있다면 같은 플러그인을 교체한다. 권한 목록이 없으면 빈 응답이 나온다. WordPress 초기화 전에 `wp-config.php`에 아래 예시의 숫자를 승인된 상품 ID로 바꿔 넣는다.

```php
define('OFFERWATCH_BULLETIN_IDS', [10, 11, 12]);
```

2. 허용 개수는 1~1,000개다. 단순 상품·고유한 SKU·소수점 없는 원화·세금과 쿠폰을 사용하지 않는 매장이다. 실물은 한국 전체 한 구역의 양수 정액 운임 하나, 가상은 0원이다. 지역 예외·다른 배송 수단·추가 비용·회원가와 가격 변경 확장 기능은 지원하지 않는다. 상품별 할인 시작과 종료를 모두 지정한다. 일정이나 재고가 불확실한 상품은 제외될 수 있다.
3. 비회원으로 두 공개 주소를 대조한다. 사이트 루트에 HTTPS와 WordPress REST 경로가 필요하다. 검증한 조합은 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5.4다. 예약 작업 지연으로 방문자 가격과 저장된 가격이 다를 수 있어 실제 방문자 가격으로 확인한다.

| 공개 GET 경로 | 전달하는 정보 |
|---|---|
| `/wp-json/offerwatch/v1/catalog` | 허용된 상품의 현재 상태. 등록할 때 기준가가 필요하다. |
| `/wp-json/offerwatch/v1/bulletin` | 이미 시작한 기한부 할인만 제공한다. 정기 확인과 시작 때 사용한다. |

두 응답의 공통 필드는 `v`(1), `at`(생성 유닉스 초), `items`, `next`(매장 전체에서 가장 가까운 미래 시작 초 또는 null), `more`(잘림 여부)다. 현재 판은 잘리지 않는다. 행은 ID, SKU, 정가, 방문자 가격, 배송비, 재고 여부, 할인가, 시작 초, 종료 초 순이다. 종료 초는 제외한다. 시작 전에는 마지막 세 값이 null이고 할인 목록에도 실리지 않는다. 시각과 다른 공개 정보를 조합하면 행사를 추측할 수 있다. **공개를 허용한 상품 ID와 SKU, 가격, 재고 여부, 배송비는 누구나 읽을 수 있다.** 상수를 지우면 이후 응답에서 빠진다. 이미 받은 정보는 회수되지 않는다.

## 매장 측 변경 감지와 공유

1. 키트 안의 두 번째 플러그인 `offerwatch-switchboard-woo.zip`을 같은 사이트에 설치하고 활성화한다. 코드를 실행하는 PHP 워커와 중계 프로세스의 전용 계정이 소유하는 빈 로컬 디렉터리를 웹 루트·WordPress·공개 경로 밖에 0700으로 준비한다. 심볼릭 링크가 없고 부모 디렉터리를 신뢰할 수 있어야 한다. 다음 예시를 실제 절대 경로로 바꾼다.

```php
define('OFFERWATCH_SWITCHBOARD_DIR', '/srv/private/offerwatch');
```

2. 승인 상품의 기한부 할인을 한 번 변경해 `tick`이 새로 생기거나 교체되는지 확인한다. 33바이트의 무작위 표식만 담는다. 폴더 안에는 별도 파일을 두지 않는다. 드롭인, 직접 SQL, 외부 사본, 다른 PHP 계정과 공유 파일시스템은 감지를 놓칠 수 있다.
3. 매장 계정으로 아래 명령을 실행한다. 공개 HTTPS 매장 주소를 직접 지정한다. 예시 도메인은 작동하지 않는다.

```sh
STORE=https://shop.example
python3 -I -B -S OfferWatch-Compact.zip hub "$STORE" --directory /srv/private/offerwatch
```

4. 중계기는 127.0.0.1:8765에만 바인딩된다. 같은 매장 HTTPS의 `/offerwatch/compact`와 이전 버전용 `/offerwatch/stream` 두 경로만 여기에 연결한다. 예시는 이미 TLS를 설정한 nginx 시험 서버의 location 블록이다. 인증 없이도 공개할 수 있는 데이터만 허용하고 요청 속도와 동시 접속을 프록시에서 제한한다. 광고·분석용 추적 식별자와 쿠키, 토큰은 전달하지 않는다. 로그와 IP 보존도 검토한다.

```nginx
location ~ ^/offerwatch/(stream|compact)$ {
    proxy_pass http://127.0.0.1:8765;
    proxy_http_version 1.1;
    proxy_pass_request_headers off;
    proxy_set_header Host $host;
    proxy_set_header Accept-Encoding $http_accept_encoding;
    proxy_set_header Connection close;
    proxy_buffering off;
    proxy_cache off;
    gzip off;
    proxy_read_timeout 45s;
}
```

5. 비회원 GET에서 `text/event-stream`과 `no-store`를 확인한다. 새 접속과 판매자 변경은 80ms 동안 모은다. 접속자가 있을 때만 매장 전체의 할인 시작 시각, 변경 표식, 안전망 주기 중 먼저 온 때에 다시 확인한다. 안전망은 기본 300초이고 `hub --seconds`로 30~3,600초를 고른다. 표식이 누락되면 다음 확인까지 짧은 판매가 끝날 수 있다. 과거 행사 복원은 지원하지 않는다.
6. 기본 유지 메시지는 2초마다 전송하고 비서의 소켓 제한 시간은 6초다. **매장과 기기 양쪽 명령 모두에** `--quiet`을 붙이면 각각 25초와 35초다. 유휴 비용과 단절 발견 시간을 함께 비교한다. 순단이 잦거나 프록시가 끊는 환경에서는 긴 간격을 피한다. 표준 라이브러리 기반 시험 서버는 256개 연결까지 받는다. 스레드, 메모리와 연결 제한을 고려해 소규모에서 시작한다. 프록시와 운영망 부하 시험은 별도로 필요하다.

7. 선택 사항인 `--gzip`을 매장 `hub`와 기기 `listen`에 동시에 추가할 수 있다. 기기가 명시적으로 요청한 경우 두 경로에서 연속 gzip을 사용한다. 비압축 응답도 받을 수 있다. 중간 프록시에서 재압축과 버퍼링을 끄고 실제 알림 시각을 검증한다. 공개 데이터 전용이다.
8. 최초 연결은 전체, 이후에는 더 작은 쪽을 보낸다. 중간 변경이 빠지거나 형식이 잘못되면 수신기가 해당 연결을 버리고 공개 목록을 직접 조회한다. 같은 판매자 HTTPS에서 시각, 상품, 재고, 합계와 유효 기간을 다시 확인한다. TLS 인증서 검사와 시계 동기화가 필요하다. 마지막 메시지만 조용히 유실되면 다음 판까지 알아차리지 못할 수 있다.

## 개인 비서 · 등록과 철회

직접 관리하거나 신뢰하는 테스트 매장만 지정한다. 아래 주소와 상품은 예시다. 주소는 소문자 HTTPS 출처만 사용한다. 경로·포트·끝 슬래시는 제외한다. 상품 번호와 SKU를 모두 확인하고 본인이 등록한다.

```sh
STORE=https://shop.example
python3 -I -B -S OfferWatch-Compact.zip list "$STORE"
python3 -I -B -S OfferWatch-Compact.zip add "$STORE" --id 10 --sku CL-01 --budget 100000 --hours 24
python3 -I -B -S OfferWatch-Compact.zip status "$STORE"
python3 -I -B -S OfferWatch-Compact.zip listen "$STORE"
```

여러 상품을 한 번에 등록할 때는 개별 add 대신 아래 형식의 개인 JSON 배열을 표준 입력으로 넣는다. 등록하기로 동의한 상품만 선택한다. 100개 한도이며 한 항목이라도 잘못됐으면 이번 묶음을 모두 취소한다. 매장에는 배열을 보내지 않으며 카탈로그는 한 번만 요청한다.

```json
[{"id":10,"sku":"CL-01","budget":100000,"hours":24},{"id":11,"sku":"CL-02","budget":105000,"hours":12}]
```

```sh
python3 -I -B -S OfferWatch-Compact.zip enroll "$STORE" < choices.json
python3 -I -B -S OfferWatch-Compact.zip remove "$STORE" --id 11
```

- 정상가에 구매 가능한 상품의 1개 배송 포함 합계보다 낮은 원화 한도, 1~720시간만 허용한다. 등록 후에 시작한 기한부 할인이 대상이다. 상품 ID와 SKU가 같아야 한다. 상품 식별자를 재사용하면 오인할 수 있다. 상품별 한도이며 여러 상품을 동시에 주문하는 합계는 다를 수 있다.
- `listen`은 변경분 경로를 기본으로 한다. `--whole`을 붙이면 기존 전체 목록을 쓴다. `--gzip`과 `--quiet`은 독립적이다.
- `listen`은 등록이 남아 있는 동안 공통 스트림 하나를 읽는다. 화면을 원하면 첫 실행부터 `--notify`를 붙인다. 알림 대상에 해당하는 후보를 표준 출력으로 받기만 해도 해당 등록은 끝난다. 스트림 단절 때는 공개 목록을 직접 확인하고 1~60초의 간격으로 재접속한다. `hold`는 매장 확인 보류다. 같은 실행에서 더 오래된 초의 응답은 `older`로 건너뛴다. 같은 초 안의 순서나 재시작 전 상태는 판별할 수 없다.
- `listen`은 상품별로 확정하기 직전 등록을 다시 읽는다. 다른 상품 처리 중 기한이 부족해져 `late`가 되면 발송하지 않고 해당 등록을 보존한다. 확정 이후 중단이나 미확인 전송은 자동으로 재시도하지 않는다. 여러 기기를 사용하면 기기별로 알림을 받을 수 있다.
- 스트림을 운영하지 않는 매장에서는 기존 Bulletin 기능을 쓸 수 있다. `follow`는 전면 실행되는 동안 작동한다. Ctrl+C로 멈췄다가 같은 디렉터리에서 다시 실행할 수 있다. 자동 시작 서비스는 설치하지 않는다. 매장당 한 프로세스만 운영한다. `once`는 한 번만 확인한다. 정기 간격은 30~3,600초이고 기본 300초다. 매장 공통 시작 시각이 가까우면 기본적으로 시작 후 350ms에 확인한다. 실패 시 재시도 간격을 늘린다. 총 3초를 넘긴 응답, 맞지 않는 시계, 할인 미적용이나 재고 없음은 보류한다.
- 기본 출력은 줄마다 JSON이다. `waiting.next`는 다음 조회 권고 시각, `candidate`는 유효한 후보, `empty`는 남은 등록 없음, `unavailable`은 확인 실패다. `until`은 유효 기한의 상한이다. 실시간 가격과 재고는 바뀔 수 있다. 결제액을 보장하지 않는다.
- 직접 화면에 표시하려면 첫 실행부터 `follow` 또는 `once`에 `--notify`를 붙인다. 같은 Linux 세션의 알림 서버와 `/usr/bin/gdbus`가 필요하다. SKU와 금액이 잠금 화면에 보일 수 있다. `submitted`는 서버 접수, `unconfirmed`는 전송 미확인, `late`는 기한 부족이다. 실제 노출·열람 및 알림 회수는 확인하지 못한다.
- 한 상품의 등록은 한 번 후보를 확정하면 소진된다. 기본 출력도 소진한다. 중복 방지를 위해 전송이 실패하거나 중단돼도 자동으로 반복하지 않는다. 마감 직전에는 표시를 놓칠 수 있다. 철회 전 이미 확정한 알림이나 진행 중인 요청은 완료될 수 있다.
- 개인 디렉터리 `.offerwatch-bulletin`(0700)에 `watch.sqlite`(0600)를 둔다. `--state`로 매장별로 다른 디렉터리를 지정한다. 암호화는 하지 않는다. 명령 기록·표준 출력·입력 파일은 공유하지 않는다. 매장이 IP와 접속 시각을 볼 수 있다.

## 영속형 비서 · 선택한 경우에만 로컬 MCP 구독

개인 비서가 리소스 변경 알림을 지원하면 화면 발송과 별도로 최신 상태만 확인할 수 있다. 기기에서 신뢰하는 호스트를 사용하고 설정 출력은 개인 경로를 포함하므로 공유하지 않는다. 키트 ZIP의 절대 경로로 실행하는 구성이 생성된다.

```sh
python3 -I -B -S OfferWatch-Compact.zip config .bulletin-events
python3 -I -B -S OfferWatch-Compact.zip signal-demo .bulletin-events
```

첫 명령의 `mcpServers` 항목을 호스트에 연결한 후 `offerwatch://local/board`를 구독한다. 두 번째 명령은 로컬에서 2초간 합성 후보를 발생시킨다. 실행 중인 매장용 폴더에 데모를 섞지 않는다. `serve`는 로컬 파일의 마지막 상태만 읽으며 매장 접속·상품 등록·발송 제어 권한이 없다. 구독 중에는 후보 발생 시점과 만료 시점에 갱신을 받는다.

```sh
python3 -I -B -S OfferWatch-Compact.zip listen "$STORE" --events .bulletin-events --notify
```

이 명령은 일반 `listen`, `follow`, `relay`와 동시에 실행하지 않는다. 비서에게 공유할 상태만 로컬 폴더에 쓰고 일반 JSON 출력을 끈다. 기존 Bulletin 호스트와 호환되도록 MCP 이름은 `offerwatch-bulletin`이다.

상태 파일은 최신 한 건만 덮어쓴다. 기한과 15초 중 먼저 오는 시점부터 MCP는 `quiet`을 반환한다. 파일에 시각과 상태는 남는다. 연결 중단이나 동시 이벤트에서는 갱신을 놓칠 수 있다. 모델에는 상품명, 가격, 예산과 주소가 전해지지 않는다. 출력 파이프나 로그를 모델에 따로 연결하지 않는다. 이 상태만으로 구매나 추가 발송을 승인하지 않는다.


## 다른 언어의 비서

압축을 풀면 `tools/offerwatch_renew_compact.cjs`가 있다. Node.js 24에서 시험했다. 아래 데모는 네트워크를 사용하지 않는다.

```sh
node tools/offerwatch_renew_compact.cjs demo
```

운영자가 승인한 매장에 HTTPS로 접속해 상태 200, 인증서와 호스트, SSE 유형, no-store, 인증 정보와 쿠키 부재를 검증한다. 압축은 먼저 해제한다. 한 응답의 본문만 한 번에 전달한다. CLI는 표준 입력에서 SSE를 받고 표준 출력에 확인된 전체 목록을 JSON Lines로 쓴다. 보류는 표준 오류로 전해지고 연결 종료·오류는 종료 코드 2다. 수신과 알림 결정을 엄격히 순서대로 하려면 아래처럼 모듈의 비동기 반복자를 사용한다.

```js
const { read } = require("./tools/offerwatch_renew_compact.cjs");
async function observe(body, onSnapshot, clear) {
  try {
    for await (const view of read(body)) {
      if (view.status === "hold") await clear();
      else await onSnapshot(view);
    }
  } finally {
    await clear();
  }
}
```

호스트가 무응답 시한과 재접속을 관리해야 한다. 모든 행 중 하나라도 수신 시점에 만료되면 Node 수신기는 보수적으로 그 판을 거부한다. Python은 관심 항목마다 표시 직전 마감을 검사한다. Node 모듈에는 동의, 로컬 관심 목록, 예산과 화면 발송이 포함되지 않는다.

## 경로와 형식

- 전체 목록은 `/offerwatch/stream`, 변경분은 `/offerwatch/compact`다. 매장 계정, 쿼리, 개별 상품 요청, Last-Event-ID는 쓰지 않는다.
- 데이터 이벤트는 ASCII `data: ` 뒤에 공백 없는 배열과 LF 두 개를 쓴다. 첫 판과 재설정은 `[1,seq,at,next,rows]`, 변경은 `[2,seq,at,next,base,removedIds,upserts]`다. 모든 행은 공개 할인 목록과 같은 9개 필드다. ID는 오름차순이며 삭제 목록과 갱신 행은 겹치지 않는다.
- seq는 한 연결에서 증가하고 변경의 base는 직전 판의 seq와 같아야 한다. 데이터 본문은 최대 256KiB, 복원 결과는 최대 1,000행이다. at는 감소하지 않는다. 한 초 안에서는 순번으로 연결한다. 다시 연결하면 이전 판을 버린다.
- 유지 신호는 `: keepalive`와 빈 줄이다. `event: hold` 다음 줄에 `data: {}`와 빈 줄이 오면 가격 결정을 중단하고 다음 전체 판을 기다린다. 시각을 권한이나 사용자의 동의로 간주하지 않는다.
