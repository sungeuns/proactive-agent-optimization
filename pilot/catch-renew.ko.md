# 정상가를 거쳐 다시 할인된 상품만 찾기

## 1분 시연

이 버전의 `CheckEnd.pyz`와 Python 3.11 이상으로 실행한다. 파일을 내려받거나 매장에 접속하지 않는다. 가상 상품과 시계, 가상 카트만 쓴다.

```sh
python3 -I -B CheckEnd.pyz renew-demo
python3 -I -B CheckEnd.pyz renew-example | python3 -I -B CheckEnd.pyz renew-plan
```

현재 여섯 상품은 모두 95,000원이고 배송료는 4,000원이다. 사용자는 **등록한 뒤 정상가였다가 다시 할인된 상품**을 배송 포함 10만 원까지 확인하고 싶다. 이미 표시한 상품은 그 뒤 정상가가 다시 확인돼야 한다.

| 상품 | 공개 가격 기록 | 검산 후보 |
|---|---|---|
| WX-1 | 등록 뒤 정상가, 새 시작일과 함께 할인 | 포함 |
| WX-2 | 등록 뒤 정상가, 할인 시작일은 과거로 기재 | 포함 |
| WX-3 | 계속 할인 중이고 시작일만 정정 | 정상가 근거가 없어 보류 |
| WX-4 | 할인 중간에 정상가, 이전과 같은 가격과 일정으로 재할인 | 포함 |
| WX-5 | 마지막 정상가 확인 뒤 이미 표시 | 보류 |
| WX-6 | 등록 전 정상가만 확인 | 보류 |

`start_date_only`는 시작일만 비교해 WX-1·3을 고른다. `plan.check`는 WX-1·2·4를 고르고 가상 카트와 다시 읽은 공개 응답에서 세 합계가 각각 99,000원으로 일치한다. 중간 조회를 놓친 `missing_middle`에서는 WX-4를 찾지 못한다. 실제 발송·열람·주문은 없다.

## 저장한 목록으로 시험하기

`renew-example`은 형식을 확인할 수 있는 가상 JSON 한 건을 출력한다. `renew-plan`은 같은 형식을 표준 입력으로 읽는다. 전체 입력은 UTF-8 768 KiB 이내, 상품 배열은 직렬화 후 512 KiB 이내다. 결과는 검산 순서에만 쓴다. 파일에서 응답의 출처와 최신성, 동의를 확인할 수 없다.

- `approved`는 공개 그룹의 SKU → 상품 ID 1~100개다. `products`는 같은 매장의 Store API 상품 배열이다. 각 할인 상품에는 `extensions` 아래 `offerwatch_notice`의 시작·종료 **초**, `offerwatch_fare`의 예상 배송료, `offerwatch_renew`의 마지막 공개 정상가 관측값이 있다.
- `watches`는 기기 안의 관심 SKU별 등록 시각 `registered_ms`, 배송 포함 한도 `cap`, 직전 표시 시각 `last_shown_ms`다. 처음부터 표시 이력이 없을 때만 `null`을 쓴다. 결과가 불확실하거나 기록을 잃은 상품은 자동 재시도하지 않는다.
- `requested_ms`와 `now_ms`는 현재 목록의 요청 시각과 판단 시각이다. 시각에 `_ms`가 붙으면 UTC 기준 Unix 밀리초다. 두 시각 차이는 0~1,000밀리초다. 금액은 정수 원, 검산 횟수 `limit`은 0~100이다. `consent`와 `kr_single`은 모두 참이어야 한다.
- 마감, 예상 총액, SKU 순으로 정렬한다. `check`는 이번 후보, `deferred`는 횟수에 밀린 후보다. `reasons`의 `unconfirmed`는 근거 없음, `no_new_evidence`는 등록이나 직전 표시 이후의 근거 부족, `inconsistent`는 과거 단가가 현재 이하이거나 관측 시각이 현재 조회와 겹치거나 그 이후인 경우다. 가격·재고·기한·배송비 등으로 후보가 되지 못하면 `hold`다. 잘못된 명령이나 형식은 `{"status":"hold"}`와 종료 코드 2로 끝난다.

## 판매자 또는 공유 호스트와 개인 비서

기존 매장 관측으로 정상가 확인이 충분한 기기는 별도 공개 자료가 필요 없다. 상품이 같은 가격으로 다시 보이더라도 이번 방법은 새 기획 여부나 배송 포함 추가 절약을 판정하지 않는다. 사용자의 의도를 먼저 정한다.

아래는 신뢰한 패키지를 사용하는 두 호스트의 독립적인 호출 예시다. 판매자나 공유 호스트는 `observe_group`만 사용한다. 비서는 `inspect`를 사용하고 개인 자료는 분리한다. 전송, 저장, 검산과 승인 확인은 각각의 호스트가 제공한다.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("CheckEnd.pyz").resolve(strict=True)))
from tools import offerwatch_catch_renew as renew

def read_group(host, group):
    reply = renew.read(
        store=host.store, approved=group, fetch=host.fetch,
        consent=host.consent, clock=host.now_ms, until_ms=host.until_ms,
    )
    if reply is None or host.origin_current(reply) is not True:
        raise ValueError("Unconfirmed public response")
    return reply

def observe_group(publisher, previous=None):
    current = read_group(publisher, dict(publisher.approved))
    if publisher.consent() is not True or publisher.kr_single() is not True:
        raise ValueError("Observation no longer allowed")
    return renew.observe(
        current, store=publisher.store, origin_current=True,
        now_ms=publisher.now_ms(), previous=previous,
    )

def inspect(host, watches, limit):
    group = dict(host.approved)
    first = read_group(host, group)
    options = dict(store=host.store, watches=watches, limit=limit, origin_current=True)
    queue = renew.select(first, **options, now_ms=host.now_ms(),
                         consent=host.consent(), kr_single=host.kr_single())
    entries = {}
    for sku in queue["check"]:
        if (host.consent() is not True or host.kr_single() is not True
                or host.now_ms() >= host.until_ms):
            return {}
        cap = watches[sku]["cap"]
        earliest = host.now_ms()
        quote = host.quote(sku, group[sku], cap)
        if quote is None:
            continue
        started, bill = quote["started_ms"], quote["bill"]
        if type(started) is int and earliest <= started <= bill["checked_ms"] <= host.now_ms():
            entries[sku] = {"bill": bill, "verified": quote["verified"]}
    if not entries:
        return {}
    last = read_group(host, group)
    for sku in entries:
        entries[sku]["guard"] = host.guard(sku)
    if host.now_ms() >= host.until_ms:
        return {}
    return renew.review(first, last, **options, entries=entries, now_ms=host.now_ms(),
                        consent=host.consent(), kr_single=host.kr_single())
```

1. **호스트 계약.** `store`는 고정한 매장 식별자다. `consent()`는 판매자의 수집 허용 또는 비서 사용자의 현재 승인 범위를 확인한다. `kr_single()`은 같은 한국 권역의 원화 비회원 단품, 추가비·세금·개인 쿠폰 없음 등 `FARE.ko.md` 조건을 확인한다. 불확실하면 멈춘다. `now_ms()`와 `until_ms`는 UTC 밀리초 현재 시각과 승인 기한이다.
2. **공개 조회.** `ECHO.ko.md`의 `fetch(path, headers, deadline_ms)` 계약을 따른다. 신뢰한 HTTPS 원본에 고정된 공개 그룹 전체를 쿠키·인증·카트 토큰 없이 한 번만 요청한다. 이 경로는 `renew.path(group)`이다. 실제 헤더와 원문 바이트로 `echo.Response`를 반환한다. 응답은 `private, no-store`, `Age` 없음, 요청의 임의 확인값과 일치, 1초와 승인 기한 이내여야 한다. 원문은 압축 해제 후 128 KiB 이내로 유지한다. `origin_current`는 서버의 가격·재고·운임 갱신과 과거 관측값의 신뢰성을 별도 확인한다. 확인값의 일치만으로는 부족하다.
3. **공개 이력 갱신.** 첫 관측은 `previous=None`, 다음부터는 앞서 반환한 객체 전체를 같은 매장·그룹에서 이어 쓴다. 겹치지 않는 조회를 시간순으로 처리한다. 검증한 새 객체를 원자적으로 교체하고 실패 때는 이전 관측 시각을 유지한다. 구매 가능한 상품의 판매가와 정상가가 같고 할인 중이 아닐 때만 해당 SKU를 갱신한다. 판매자가 과거 가격 공개를 허용한 경우에만 `snapshot["regular"]`를 PHP에 넘긴다.
4. **비서의 검산.** 관측 범위의 시작은 등록·직전 표시 시각 이후, 끝은 현재 요청 시각 이전이어야 한다. 호스트들이 서로 다른 시계를 쓰면 오차까지 고려해 순서가 모호한 상품을 제외한다. `quote`는 첫 조회 뒤 새로 연 검산의 시작 시각을 기록하고 수량·상품 ID·재고·할인·배송 방식과 총액을 확인한다. `guard`는 최신 취소 상태와 유효 기한을 제공한다. 입력 형식은 `notice example`의 `entries`를 참고한다. 개별 카트 조회는 매장에 보인다.
5. **결과 처리.** 예외나 시간 초과는 보류한다. `matched`는 검산 기록과 공개 조건이 일치한 경우다. 호스트가 시도 예산과 중복 방지 기록을 별도로 관리하고, 표시 직전 동의와 조건을 다시 확인한다. `start_before_ms` 전에 시작하고 `remove_by_ms`와 승인 기한 중 빠른 시각 전에 지운다. 조건 변경·철회 시 대기 작업과 화면까지 즉시 철회한다. 실제 표시가 확인될 때만 기기의 `last_shown_ms`를 갱신한다. 표시 결과를 구분하는 방법은 `SEEN.ko.md`를 참조한다.

## WooCommerce 시험 매장 연결

빈 폴더에서 검토할 파일을 꺼낸다. 기존 등록이 있다면 아래 네 파일을 한곳에서 한 번씩만 등록한다.

```sh
python3 -I -B - <<'PY'
import zipfile
with zipfile.ZipFile("CheckEnd.pyz") as kit:
    for name in ("notice", "fare", "echo", "renew"):
        kit.extract(f"offerwatch_catch_{name}.php")
PY
```

PHP의 `$approved`는 **정수 상품 ID → SKU**다. `$regular`는 관측 결과의 `regular` 부분으로, **SKU → 관측값**이다. 예를 들어 `{"WX-4":{"id":4,"unit":120000,"from_ms":3100,"to_ms":3180}}`에서 `id`는 상품 번호다. 관측 범위는 최대 1초인 요청과 응답 사이이며 정상가가 유지된 기간을 뜻하지 않는다.

```php
add_action('woocommerce_blocks_loaded', static function () {
    foreach (['notice', 'fare', 'echo', 'renew'] as $part) {
        require_once __DIR__ . "/offerwatch_catch_{$part}.php";
    }
    $approved = []; // 판매자가 승인한 상품만 지정한다. 예시 [4 => 'WX-4']
    $regular = [];  // 첫 관측 전에는 빈 배열, 이후 검증한 공개 관측값만 넣는다.
    if ($approved && (!OfferWatch_Notice::register($approved)
        || !OfferWatch_Fare::register($approved)
        || !OfferWatch_Echo::register($approved)
        || !OfferWatch_Renew::register($approved, $regular))) {
        error_log('OfferWatch registration incomplete');
    }
});
```

시험 매장의 신뢰한 내부 저장소에서 두 배열을 가져온다. 방문자가 보낸 요청에서 값을 읽지 않는다. 등록 일부가 실패하면 실험을 중지하고 이전 등록을 정리한다. 공개를 승인한 할인 상품에서만 과거 정상가가 나오는지, 비공개·로그인·쿠키 요청에는 해당 근거가 비어 있는지 확인한다. 등록 시각, 사용자 식별자, 한도와 관심 상품 목록은 보내지 않는다. 관측을 놓친 구간은 추정으로 채우지 않는다.

**과거 단가와 관측 시각은 누구나 조회할 수 있는 공개 정보다.** PHP는 공개 상품 목록 경로의 비회원 GET에서 `X-OfferWatch-Check`가 소문자 16진수 32자리인지 확인한다. 요청이 끝나면 이전 요청의 활성 상태를 지운다. 같은 값을 보낸 새 요청이나 임의로 만든 값도 허용하며, 승인된 상품이 다른 검색 결과에 포함되거나 그 상품만 조회돼도 해당 관측값이 나올 수 있다. 이 값으로 요청자를 인증하거나 재사용을 차단할 수 없다. 비서는 매 요청에 새 값을 쓰고 응답의 매장·경로·상품 그룹·확인값을 대조한다. 과거 가격 기록을 이런 범위로 공개할 수 없다면 PHP 확장은 사용하지 않고 기기 안에서 직접 관측한 기록만 쓴다.
