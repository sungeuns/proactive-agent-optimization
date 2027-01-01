# 표시된 할인과 결과가 불확실한 알림을 구분하기

## 1분 시연

Python 3.11 이상과 이 버전의 `CheckEnd.pyz`로 실행한다. 입력 파일이나 계정은 필요 없다.

```sh
python3 -I -B CheckEnd.pyz seen-demo
```

원화 단품 여섯 개, 배송 포함 10만 원 한도, 두 방문을 합쳐 여덟 번의 검산 기회를 사용한다. 임시 기기 저장소에 가상 관측값을 기록하고 종료할 때 지운다. 매장 접속·실제 알림·주문은 없다.

| 첫 방문에 가정한 결과 | 다음 방문의 처리 |
|---|---|
| WX-1·2·3의 정확한 합계가 3.1초 표시되고 기한 전에 사라짐 | 같은 조건은 다시 선택하지 않는다. |
| WX-4·5는 표시되지 않았으며 대기 중인 요청도 철회했음을 확인 | 사용자가 재시도를 허용한 경우에만 다시 검산한다. |
| WX-6은 결과를 확인하지 못함 | 이 신청에서 해당 SKU를 차단한다. |

`without_history`는 같은 두 번째 목록에서 이력 없이 마감순으로 선택한 WX-3·2다. `second.check`는 두 번의 검산을 WX-5·4에 쓴다. 두 건이 이번에 정확히 표시됐다고 가정하면 `summary`의 표시 확인은 5건, 차단은 1건, 남은 예산은 0건이다. **시연의 표시 결과는 합성 입력이다.** 실제 수신이나 열람 결과를 측정하지 않는다.

## 어떤 경우에 도입할까

같은 관심 상품을 자주 확인하고 기기에서 카드의 내용과 표시 구간, 철회 여부까지 신뢰할 수 있게 관찰할 때 쓴다. 알림 API가 돌려준 ID, 호출 성공, 대기열 등록 또는 닫힘 신호만으로는 정확한 금액이 연속 3초 보였는지 알 수 없다. 이 경우 표시 이력을 근거로 자동 재시도하지 않는다. 검산 순서만 시험할 때는 `echo-plan`이나 `echo-priority`부터 사용한다.

이미 호스트가 **실제로 표시되지 않아 재시도할 수 있는 항목**을 정확히 관리하고 가격·배송료·행사 기간의 변경과 신규 행사까지 추적한다면 기존 대기열을 그대로 쓴다. 같은 근거로 같은 결정을 내릴 수 있어 별도 이력을 저장할 이점이 없다. 위 시연은 표시 이력이 없는 마감순 전략과 비교한다.

이 도구는 **단일 호스트·한 사용자·한 신청**을 가정한다. 사용자의 승인, 매장, 공개 그룹, 배송지·자격 조건이 달라지면 이전 신청을 종료한다. 다른 기기에서 중복 노출을 막아 주지는 않는다.

## Python 호스트에 연결하기

패키지의 `ECHO.ko.md`에 설명된 공개 원본 확인과 `FARE.ko.md`의 한국 비회원 단품 조건을 먼저 확인한다. 아래는 호스트가 호출할 함수 예시다. 신뢰한 패키지 경로를 고정하고, 이 신청에만 사용하는 비공개 폴더 안에 아직 존재하지 않는 DB 경로를 지정한다. 폴더는 현재 계정 소유이며 다른 계정에 접근 권한이 없어야 한다. 예시는 POSIX 파일 권한을 전제한다.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("CheckEnd.pyz").resolve(strict=True)))
from tools import offerwatch_catch_echo as echo
from tools import offerwatch_catch_seen as seen

def context(host):
    return dict(store=host.store, scope=host.scope, clock=host.now_ms)

def enroll(host, path, watches, budget, retry_missed=False):
    return seen.open_watch(
        path, **context(host), approved=host.approved, watches=watches,
        cap=host.cap, until_ms=host.until_ms, budget=budget,
        consent=host.consent(), kr_single=host.kr_single(), retry_missed=retry_missed,
    )

def prepare(host, path, limit):
    approved = dict(host.approved)

    def read_group():
        read = echo.read(
            store=host.store, approved=approved, fetch=host.fetch,
            recover=host.recover, consent=host.consent, clock=host.now_ms,
            until_ms=host.until_ms,
        )
        if read is None:
            raise ValueError("No usable public response")
        return read

    def checks(read):
        return dict(**context(host), origin_current=host.origin_current(read),
                    consent=host.consent(), kr_single=host.kr_single())

    before = read_group()
    batch = seen.claim(path, before, **checks(before), limit=limit)
    ticket = batch["ticket"]
    if ticket is None:
        return None, {}
    entries = {}
    for sku in batch["check"]:
        if (host.consent() is not True or host.kr_single() is not True
                or host.now_ms() >= host.until_ms):
            raise ValueError("Watch no longer active")
        earliest = host.now_ms()
        quote = host.quote(sku, approved[sku], host.cap)
        if quote is None:
            continue
        bill = quote["bill"]
        started = quote["started_ms"]
        if type(started) is int and earliest <= started <= bill["checked_ms"] <= host.now_ms():
            entries[sku] = {"bill": bill, "verified": quote["verified"]}
    if not entries:
        return ticket, {}
    after = read_group()
    for sku in entries:
        entries[sku]["guard"] = host.guard(sku)
    decisions = seen.arm(path, after, **checks(after), ticket=ticket, entries=entries)
    return ticket, {sku: decisions[sku] for sku in batch["check"]
                    if decisions.get(sku, {}).get("status") == "matched"}

def may_start(host, path, ticket, sku):
    return seen.guard(path, **context(host), ticket=ticket, sku=sku,
                      consent=host.consent())

def complete(host, path, ticket, outcomes):
    return seen.finish(path, **context(host), ticket=ticket, outcomes=outcomes,
                       consent=host.consent())
```

1. **등록.** `host.store`와 `host.scope`는 미리 고정한 매장과 신청의 로컬 식별자다. `approved`는 공개 그룹의 SKU → 상품 ID 1~100개, `watches`는 그 안의 관심 SKU다. `cap`은 정수 원, 시각은 UTC 밀리초, `budget`은 1~200회, 방문별 `limit`은 0~100회다. `enroll`은 새 신청 때 한 번만 호출한다. 미표시 재시도는 기본 꺼짐이며 별도 동의가 있을 때만 켠다.
2. **검산 예약.** `prepare`는 기기에서 이번 후보를 선택하고 카트 조회 전에 검산 예산을 차감한다. 예상 배송료가 없거나 예상 합계가 한도를 넘는 상품은 이 경로에서 제외한다. 첫 조회와 마지막 조회 모두 같은 공개 그룹을 요청한다. 개인별 관심 목록과 결과는 로컬에 둔다. 매장은 개별 카트 요청을 볼 수 있다.
3. **견적과 최신성.** 호스트가 `claim`이 반환된 뒤 새 카트를 시작하고 시작 시각을 `quote["started_ms"]`로 기록한다. 기존 카트의 완료 시각만 바꿔 쓰지 않는다. `arm`은 완료 시각과 그 이후의 새 공개 응답을 대조한다. 두 조회 모두 요청과의 대응, 원본 업무 데이터의 최신성, 동일한 사용자 조건을 확인한다. `origin_current`는 호스트가 독립적으로 판단한다.
4. **표시 직전.** 티켓이 없으면 작업이 끝난다. 티켓이 있으면 각 `matched` 항목을 표시하기 직전에 현재 동의·가격·재고·남은 시간을 확인하고 `may_start`를 호출한다. 참이어도 한 티켓과 SKU에 표시 시도는 최대 한 번이다. `guard`는 중복 호출을 소비 처리하지 않으므로 호스트가 직렬화한다. `start_before_ms` 전에 시작하지 못하면 중단한다. 표시 중 조건 변경, 승인 만료·철회 시 대기 요청과 화면을 즉시 철회하고 항상 `remove_by_ms` 전에 지운다.

## 결과 기록과 장애 처리

티켓 한 건의 모든 시도가 끝나면 결과가 확실한 SKU만 `outcomes`에 넣고 `complete`를 한 번 호출한다. 티켓이 있고 확실한 결과가 하나도 없으면 빈 객체를 쓴다. 아직 대기 중인 표시가 남아 있으면 호스트가 먼저 철회한다.

| 실제 근거 | 해당 SKU에 저장할 결과 |
|---|---|
| 정확한 금액이 한 번 연속 3초 이상 표시되고 기한 전에 사라짐 | `{"status":"visible","total":99000,"first_ms":2200,"last_ms":5300,"clear_ms":5400}`처럼 실제 관측한 합계와 시각을 넣는다. |
| 표시된 적이 없고 대기 요청도 완전히 철회한 것을 확인 | `{"status":"missed","withdrawn":true,"cleared_ms":5400}`처럼 확인된 철회 시각을 넣는다. 재시도를 허용해도 다음 검산에서 다시 조건을 확인한다. |
| 응답 유실, 가림, 오금액, 3초 미달, 관측 불가, 불분명한 철회, 검산 실패 | 해당 SKU를 생략한다. 이번 신청에서 이후 조건이 바뀌더라도 해당 SKU는 계속 차단된다. |

`visible`은 같은 SKU·상품 ID·단가·배송비·시작과 종료가 모두 같은 조건을 이후 검산에서 제외한다. `missed`라도 재시도 동의가 없다면 SKU가 차단된다. 호스트가 제공한 시각과 금액은 검사하지만 도구 자체가 화면을 읽지는 않는다.

- `seen.status(path, **context(host))`에서 남은 예산과 확인·차단 수 및 미완료 여부를 확인한다. 예외·시간 역행·저장 실패 때 표시를 중단한다. 미완료 티켓이 있으면 새 예약이 불가능하다. 원래 티켓과 근거를 복구하지 못하면 임의로 완료 처리하거나 같은 신청을 새 DB에서 재시작하지 않는다.
- 취소·만료 시 호스트가 카트 작업, 대기 알림과 현재 화면을 철회하고 `seen.cancel(path, **context(host))`로 기록을 무효화한다. 이 호출은 파일이나 백업까지 삭제하지 않는다. 로컬 DB는 평문이므로 외부에 복사하지 말고 호스트가 보존 기간과 기기 내 삭제를 관리한다.

## 등록한 뒤 시작한 행사만 요청받은 경우

```sh
python3 -I -B CheckEnd.pyz seen-example | python3 -I -B CheckEnd.pyz seen-start
```

이 별도 계산은 검산 후보만 반환한다. 위 시연의 첫 방문은 현재 유효한 모든 행사에 동의한 상황을 다룬다. 여기서는 WX-1은 등록 전에 이미 시작했고 WX-6은 할인이 없다. WX-3·2·4가 검산 후보로 남는다. 행사 시작이 등록과 같은 시각이면 기존 행사로 센다. 가격 하락만 요청한 사용자라면 이 정책을 그대로 쓰지 않는다. 날짜만 달라진 동일 금액도 새 행사에 포함하기 때문이다.

- 매장은 기존 공개 목록 안에 상품 ID와 SKU, 시작·종료 시각, 단가와 적용 가능한 배송비를 함께 표시한다. 한도가 같은 고객이라도 신청한 시각이 다르다. 비서는 `registered_ms`에 SKU별 등록 시각을 UTC 밀리초로 기록하고, 매장에 이 값과 관심 목록을 보내지 않는다.
- `confirmed`는 **같은 기기·매장·상품 ID 매핑·신청·배송 자격** 안에서 이번 등록 뒤 별도로 표시를 확인한 기록만 넣는다. 각 기록은 `sku, unit, fee, start_ms, end_ms, shown_ms`를 담는다. 입력 파일이 이 문맥을 증명하지 않는다. 한 요청은 최대 상품 100개, 과거 기록 200개다. 문맥이 바뀌거나 기간이 끝났다면 이전 기록을 다른 신청과 합치지 않는다.
- 실제 호스트는 `tools.offerwatch_catch_seen_start.select`에 현재 요청과 연결한 인메모리 `read`, `store`, `origin_current`와 예시의 나머지 값(`approved`, `products` 제외)을 준다. 출력은 검산 순서다. 이 계산에는 영구 예약이나 재시도 허가가 없다. 사용자의 승인과 재시도 규칙, 미확인 차단, 중복 예약 방지는 호스트가 별도로 적용한다. 현재 행사 전부를 대상으로 하는 `seen.claim`과 후보가 다를 수 있다.
- 단품 검산과 직후 새 공개 조회로 같은 ID·기간·단가·배송비와 등록 이후 시작 여부를 다시 확인한다. 호스트가 최근 동의·남은 기간과 금액까지 확인한 뒤에만 화면 표시를 검토한다. 위 파일 명령의 결과로 전송을 허가하지 않는다.
