# 오래된 응답을 거르고 새 할인까지 다시 찾기

## 2분 시연

Python 3.11 이상과 이 버전의 `CheckEnd.pyz`를 사용한다. 세 명령은 사이트에 접속하거나 카트를 만들지 않는다.

```sh
python3 -I -B CheckEnd.pyz echo-demo
python3 -I -B CheckEnd.pyz echo-example | python3 -I -B CheckEnd.pyz echo-plan
echo '{"approved":{"WX-1":1,"WX-2":2}}' | python3 -I -B CheckEnd.pyz echo-path
```

시연은 여섯 상품을 공개하고 기기에서 다섯 상품에 관심을 둔다. 첫 응답은 저장 금지 헤더가 있어도 이번 요청의 확인값이 빠져 있다. 가상 원본을 한 번 더 읽은 뒤 이전 후보만 살피면 WX-2와 WX-1만 남는다. **전체 관심 목록에서 다시 고르면 새 할인 WX-3·4가 나타난다.** 세 번의 검산 기회는 WX-3, WX-4, WX-2 순서로 배정된다. WX-1은 다음 차례로 밀리고 WX-6은 할인이 끝났다. WX-5는 관심 밖이다.

### 검산 횟수가 작을 때

기본값은 마감이 빠른 상품부터 확인한다. 앞서 받은 목록에 이미 할인이 많았다면 새로 발견한 할인이 전부 뒤로 밀릴 수 있다. 사용자가 먼저 받기를 원한 알림이 무엇인지 확인한 후에만 `echo-priority`를 사용한다.

- `echo-plan` 입력에 `mode`와 `shown`을 추가한다. `unseen`은 이미 동일한 조건으로 보인 항목을 뒤로 미룬다. `added`는 여기에 더해 이전 후보에 없었던 상품을 우선한다. 이전 후보도 아직 보지 못했다면 이때 짧은 할인 기회를 놓칠 수 있다.
- `shown`은 기기 내부에서 같은 매장·사용자·배송지·관심 등록의 실제 표시 기록으로만 만든다. 기록이 없으면 빈 객체다. SKU마다 `id`, `unit`, `fee`, `start_ms`, `end_ms`, `shown_ms`를 사용한다. 동의가 철회되거나 조건이 바뀌면 폐기한다. 예전 후보와 과거 표시 기록은 별개다.
- `same_as_shown`은 상품 ID·가격·배송료와 기간이 같은 항목이다. 다시 확인할 기회를 남겨 두며 같은 행사라는 증거나 알림 차단 규칙으로 사용할 수 없다. 호스트에서는 `tools.offerwatch_catch_echo_priority.rebuild`를 기존 `scan.rebuild`와 같은 인자에 `mode`와 `shown`을 더해 호출한다.

### 저장한 목록으로 계획만 만들기

`echo-example`의 가상 입력을 참고해 `echo-plan`의 표준 입력으로 UTF-8 JSON 객체 하나를 넣는다. 결과는 기기에서 검산할 순서다. **파일을 읽는 작업으로 최신성이나 사용자 권한을 획득할 수 없다.**

| 필드 | 입력 |
|---|---|
| `approved`, `products` | 한 매장의 고정 공개 목록인 SKU → 정수 상품 ID 1~100개와 공개 Store API 상품 배열. SKU는 영문·숫자·점·밑줄·하이픈 1~64자이며 단독 0과 대소문자만 다른 중복을 제외한다. |
| `watches`, `previous` | 기기 안의 관심 SKU 목록과 이전 검산 후보 목록. 이전 후보는 현재 관심 범위 안으로 제한하며 첫 회는 빈 배열을 넣는다. |
| `cap`, `limit` | 배송 포함 한도인 양의 정수 원과 이번에 가능한 검산 횟수 0~100. |
| `now_ms`, `consent`, `kr_single` | UTC 밀리초와 호스트가 확인한 현재 동의 및 한국 비회원 단품 조건. 두 조건 모두 참이어야 한다. |

마감이 빠른 순서로 고른다. 마감이 같으면 이전 후보 밖의 상품을 먼저 보고, 같은 순위 안에서 예상 총액이 한도 안인 상품, 배송비를 모르는 상품, 총액 초과 예상 상품 순으로 본다. 상품 단가가 이미 한도를 넘거나 남은 시간이 4초 이하이면 보류한다. 예상 배송료는 최종 견적에서 달라질 수 있다.

- `check`는 이번 확인 대상, `deferred`는 한도에 밀린 후보, `hold`는 현재 후보에 넣지 못한 관심 상품이다.
- `added`와 `removed`는 이전 후보와의 차이다. 새 할인과 행사 종료를 단정할 수 없다. 응답 누락이나 한도 변경도 영향을 준다.
- `echo-path`는 `approved`만 받아 상대 경로를 만든다. 관심 목록·예산·이전 후보는 전송하지 않는다. 전체 입력 최대 768 KiB, 직렬화한 상품 목록 최대 512 KiB다. 잘못된 입력은 `{"status":"hold"}`와 종료 코드 2로 끝난다.

## 비서 호스트에서 두 번 읽기

매장이 허용한 원본에서 매번 현행 데이터를 확인할 수 있으면 그 경로부터 쓴다. 아래는 신뢰한 Python 호스트 내부의 연결 예제다. `CheckEnd.pyz`가 들어 있는 디렉터리에서 실행하거나 해당 파일의 신뢰한 절대 경로를 지정한다. 호스트가 제공할 함수는 아래에 정리했다.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("CheckEnd.pyz").resolve(strict=True)))
from tools import offerwatch_catch_echo as echo
from tools import offerwatch_catch_echo_scan as scan
from tools.offerwatch_catch_echo_private import review_selected

def inspect_round(host, approved, watches, previous, cap, limit):
    group = dict(approved)
    store = host.store

    def read_group():
        return echo.read(
            store=store, approved=group, fetch=host.fetch, recover=host.recover,
            consent=host.consent, until_ms=host.until_ms, clock=host.now_ms,
        )

    first = read_group()
    if first is None:
        return {}
    queue = scan.rebuild(
        first, store=store, origin_current=host.origin_current(first),
        watches=watches, previous=previous, cap=cap, limit=limit,
        consent=host.consent(), kr_single=host.kr_single(), now_ms=host.now_ms(),
    )
    entries = {}
    for sku in queue["check"]:
        if host.consent() is not True or host.now_ms() >= host.until_ms:
            return {}
        quote = host.quote(sku, group[sku], cap)
        if quote is not None and quote["bill"]["total"] <= cap:
            entries[sku] = {"bill": quote["bill"], "verified": quote["verified"]}
    if not entries:
        return {}
    last = read_group()  # 마지막 견적 뒤 같은 공개 그룹 전체를 새로 요청
    if last is None:
        return {}
    for sku in entries:
        entries[sku]["guard"] = host.guard(sku)
    args = dict(
        store=store, entries=entries, origin_current=host.origin_current(last),
        consent=host.consent(), kr_single=host.kr_single(), now_ms=host.now_ms(),
    )
    if args["now_ms"] >= host.until_ms:
        return {}
    if entries.keys() == group.keys():
        return last.review(**args)
    return review_selected(last, **args)
```

1. `host.store`는 인증한 매장에 연결된 로컬 식별자다. `now_ms()`와 `until_ms`는 UTC 밀리초 현재 시각과 허용한 방문의 종료 시각이다. `consent()`는 현재 사용자의 동의·철회와 조회 범위를, `kr_single()`은 아래 가격 조건을 확인한다. 범위가 바뀌었으면 중단한다.
2. `fetch(path, headers, deadline_ms)`는 미리 고정한 매장으로 허용된 공개 GET 한 번만 수행한다. 호스트가 HTTPS 대상과 경로, 상태 코드, 실제 응답 헤더, 요청 기한, 압축 해제 후 크기를 검증한다. 호스트가 직접 재시도하거나 다른 주소로 이동하지 않는다. 쿠키·인증 정보·카트 토큰·주소는 넣지 않는다. 원문을 **128 KiB 이내**로 제한하고 넘으면 그룹을 줄인다. `scan.rebuild`의 원문 한도는 오프라인 계획보다 작다.
3. 실제 값으로 `echo.Response(store, path, status, cache_control, age, body)`를 반환한다. `body`는 원문 바이트이며 중복 키 검사를 위해 먼저 JSON을 다시 쓰지 않는다. `age`는 정말 헤더가 없을 때만 `None`이다. 브라우저에서 열람 권한이 없어 안 보이는 경우는 보류한다. 응답 정책은 `private, no-store` 두 지시만 허용하고 `Age`가 0이어도 보류한다. `recover`는 같은 계약으로 판매자가 허용한 별도 원본을 가리키거나 `None`이다. 값이나 정책이 맞지 않으면 최대 한 번 새 확인값으로 복구한다. 1초 또는 지정한 기한 안에 끝내야 한다.
4. `origin_current(read)`는 매장의 실제 가격·재고·배송 정책이 갱신된 경로인지 별도 확인한다. 요청값이 맞아도 서버가 이전 옵션을 읽을 수 있다. 외부에서 복원한 `Read` 객체, 응답 자체의 주장이나 예시의 참 값을 그대로 믿지 않는다.
5. `quote(sku, id, cap)`는 해당 사용자에게 허용된 단품 카트에서 수량 1, 상품, 재고, 할인, 배송 방법과 총액을 검증해 `bill`과 `verified`를 돌려주고 실패하면 `None`을 준다. `guard(sku)`는 직전 취소 상태와 유효 시각이다. 형식은 `notice example`의 `entries`와 패키지의 `FARE.ko.md`를 참조한다. 전수 검산은 `Read.review`, 일부 검산은 `review_selected`가 같은 공개 응답에서 필요한 항목만 기기 내부에서 비교한다. 카트 자체의 상품 요청은 매장에 보인다.
6. 예외, 기한 초과, 입력 불명은 보류한다. `matched`도 기록끼리 일치했다는 뜻이다. 실제 표시 전 동의·예산·중복·시각을 다시 확인하고 `start_before_ms` 이전에 시작할 수 없으면 중단한다. 철회 또는 `remove_by_ms`를 넘기지 않도록 호스트가 표시를 지운다. 이전 후보가 비었더라도 다음 조회를 시작할 계기가 있어야 새 행사를 발견한다.

## 판매자 시험 매장에서 점검하기

신뢰한 배포본의 세 파일을 빈 폴더에서 꺼내 판매자가 검토한다. 처음부터 기존 운영 매장 전체에 등록하지 않는다.

```sh
python3 -I -B - <<'PY'
import zipfile
with zipfile.ZipFile("CheckEnd.pyz") as kit:
    for name in ("notice", "fare", "echo"):
        kit.extract(f"offerwatch_catch_{name}.php")
PY
```

시험 플러그인에서 세 파일을 같은 폴더에 두고 요청마다 한 번 등록한다. PHP의 승인 목록은 **상품 ID → SKU** 순이며 아래 빈 배열에 판매자가 공개를 승인한 상품만 넣는다.

```php
add_action('woocommerce_blocks_loaded', static function () {
    require_once __DIR__ . '/offerwatch_catch_notice.php';
    require_once __DIR__ . '/offerwatch_catch_fare.php';
    require_once __DIR__ . '/offerwatch_catch_echo.php';
    $public = []; // 예시 [46 => 'WX-1', 47 => 'WX-2']
    if ($public && (!OfferWatch_Notice::register($public)
        || !OfferWatch_Fare::register($public)
        || !OfferWatch_Echo::register($public))) {
        error_log('OfferWatch registration incomplete');
    }
});
```

- 한국 한 권역·비회원·원화 단순 실물 한 개·세금과 추가비 없음·쿠폰과 등급별 혜택 없음·정액과 최소 금액 무료배송·무료일 때 유료 방식 숨김을 확인한다. `notice`는 할인 시작과 종료를 UTC 초, `fare`는 예상 배송료를 정수 원으로 제공한다. 0원과 누락을 구분한다.
- `echo`는 공개 GET의 `X-OfferWatch-Check`를 승인된 상품별 `extensions.offerwatch_echo.check`에 담는다. 목록에 없는 상품, 비공개·암호 상품이나 개인정보가 노출되지 않는지 확인한다. 등록 일부가 실패하면 연동을 멈추고 기존 등록도 제거한다.
- 캐시된 이전 본문을 반환하거나 프록시가 확인값만 덧붙이지 않도록 한다. 전용 경로의 캐시 읽기와 쓰기, 서비스 워커의 저장본 반환, 설정 변경 직후 객체 캐시 무효화를 각각 점검한다. 상품가는 그대로 두고 무료배송 기준을 양방향으로 바꿔 공개 목록과 독립 카트가 일치하는지 확인한다. 이를 확인할 수 없으면 보류한다.
