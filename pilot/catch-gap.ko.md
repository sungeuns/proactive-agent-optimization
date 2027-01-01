# CheckPlan으로 예고가 없는 상품까지 확인하기

검산 뒤에 판매자가 실제로 적용하는 단가나 마감이 바뀌는 경우가 있다. 기기 검산을 통과한 뒤에 `END.ko.md`와 `CheckEnd.pyz`로 최신 상품 조건을 대조할 수 있다. 모든 상품을 처음에 검산 후보로 선택하면 시도할 시간이 부족해도 다음 방문에서 다시 뽑지 않는다. 여러 시점 내내 할인하는 상품을 미리 나눌 때는 `END.ko.md`의 `split`을 참고한다.

기존 `OfferWatch-CheckPlan.zip` 안에서 사용한다. 기본 명령은 계속 예고가 있는 상품의 예약 시각만 계산한다. 새 `discover` 모드는 허용한 상품의 현재 공개 목록을 함께 조회할 수 있는 호스트용이다. **키트가 직접 인터넷에 접속하거나 주문과 알림을 실행하지 않는다.** 사용자가 정한 범위와 실제 동의를 호스트가 먼저 확인한다.

## 시작하기

Linux와 Python 3.11 이상에서 ZIP 파일 그대로 실행한다.

```sh
python3 -I -B OfferWatch-CheckPlan.zip discover demo
python3 -I -B OfferWatch-CheckPlan.zip discover example | python3 -I -B OfferWatch-CheckPlan.zip discover preview
```

첫 명령은 격리 매장에서 저장한 공개 목록과 새 비회원 장바구니 합계를 모의시계에서 재생한다. 예고한 WX-1은 99,000원, 예고하지 않은 WX-4는 96,000원이다. 서로 다른 종료 정보가 있으므로 두 상품의 `end_known`이 달라야 한다. 결과의 `verified`는 가격 검산이다. 화면 표시와 주문은 0건이다.

두 번째 명령은 8초 간격 8개 시각에서 두 번 살펴볼 계획을 계산한다. 실습 페이지에서 받은 `discover.json`도 `discover preview < discover.json`으로 읽을 수 있다. 미리보기는 감시 등록을 만들지 않는다. 실습 시각은 고정된 예시다.

## 권한과 시간 범위

- 매장 한 곳의 일반 상품을 하나씩 살 때를 다룬다. 기기의 `policy.skus`는 ASCII 순서로 정렬한 최대 100개 SKU다. `rows`는 매장이 사전 공개한 상품의 구간이며 하나도 없으면 빈 배열로 둔다. 매장 자료가 관심 상품을 늘릴 수 없다.
- 사용자가 원래 허용한 접속 가능 시각만 `policy.slots_ms`로 남긴다. 실제로 기기가 깨어 있거나 호스트가 실행 가능한 UTC Unix 밀리초 목록이다. 1~192개 시각에서 `visits`회만 사용한다. 최대 16회이며 마지막 기동 뒤에도 검산과 표시 여유 안에 동의가 남아야 한다. 미리보기 파일에서 동의와 전체 목록 확인은 모두 꺼져 있다.
- `max_gap`은 처음 방문하기 전, 방문 사이와 마지막 방문 뒤에 건너뛰는 허용 시각 수의 상한이다. 간격이 일정하지 않을 때는 시간 단위로 해석할 수 없다. `impossible`이면 제약을 동시에 만족시킬 수 없으므로 제시된 `minimum_gap`을 확인한다. 사용자가 정한 횟수를 자동으로 늘리지 않는다.
- `priority`가 `spread`이면 사전 예고를 가장 많이 포함하는 일정 중 가장 긴 공백부터 줄인다. `opening`이면 동일한 적중 수에서 각 상품의 첫 확인 가능 시각을 우선한다. 단 한 칸뿐인 미공개 행사는 어떤 방식도 보장하지 못한다.
- `cap`은 한 상품의 배송비 포함 한도다. 실제 공개 목록 요청에 SKU가 들어가므로 판매자와 프록시가 관심 목록을 알 수 있다. 기기 저장 파일과 티켓, 매장 URL을 분석 로그와 모델 대화에 남기지 않는다. 호스트는 매장과 기기를 직접 묶어 관리한다. 판매자가 보낸 자료나 언어 모델에게 동의와 실행 권한을 맡기지 않는다.

## 지속형 비서의 호스트에서 쓰기

실제 사용자 동의를 확인한 호스트가 미래 시각과 관심 상품을 다시 검토하고 `policy.consent`와 `allow_catalog`를 모두 참으로 설정한 `approved.json`을 준비한다. 별도 동의가 없는 경우 기본 예고 확인 명령을 그대로 쓴다. 한 번의 등록에 새 파일을 사용한다.

```sh
dir=$(mktemp -d)
db="$dir/visits.db"
python3 -I -B OfferWatch-CheckPlan.zip discover start "$db" < approved.json
python3 -I -B OfferWatch-CheckPlan.zip discover next "$db"
python3 -I -B OfferWatch-CheckPlan.zip discover wait "$db"
```

1. `next`가 반환한 시각에 호스트가 `take`를 호출하거나 `wait` 한 번으로 전경 대기한다. 꺼진 장치를 깨우지 않는다. `catalog`가 오면 해당 방문을 이미 사용한 상태다. `path`는 신뢰하는 매장에만 연결할 상대 경로다. 실패하거나 지연된 방문은 다시 발급하지 않는다. 이 모드는 최초에 승인한 시간을 고정하며 놓친 시간은 `missed`에 센다.
2. 호스트가 별도 승인된 시험 매장에서 최신 HTTP 200 응답을 읽는다. 압축 파일의 `STORE.ko.md`에 조건과 예시가 있다. `scan`은 표준 입력으로 `{"ticket":T,"products":P,"checked_ms":A}`를 받는다. T는 발급한 티켓, P는 응답을 엄격히 파싱한 원본 상품 배열(요약 결과인 `summary`를 넣으면 상품 ID가 빠져 보류된다), A는 기기에서 확인한 시각이다. 성공 응답은 `checkouts`와 검산할 SKU다. 저장된 이전 응답으로 시각을 갱신하지 않는다. `STORE.ko.md`의 `scan_input` 함수처럼 티켓과 시각을 포함한 CLI 입력 전체를 128 KiB 이내로 유지한다.
3. 각 SKU에 대해 별도로 허가받은 시험 장바구니 한 개를 새로 검산한다. `quote`에 `ticket, sku, qty, unit, fee, total, checked_ms, on_sale, stock`을 넣는다. 수량 1, 원화 정수, 세금·추가 쿠폰 없이 상품 단가와 배송비를 더한 합계다. 가격과 시간은 관측값만 넣는다. 검산 지시를 발급할 때 해당 SKU의 한 번을 소진한다. 실패나 중복 지시는 재사용할 수 없다.
4. `verified`는 현재 장바구니에서 가격이 맞았다는 응답이다. `announced_end_ms`가 null이면 종료 시각은 모른다. `until_ms`는 이번 기기 확인의 상한일 뿐이다. 기한 내 표시가 필요하면 별도 원본에서 종료 시각을 얻고 매장·기기·동의 상태를 다시 확인한다. 종료를 입증할 수 없다면 기한 내 알림으로 세지 않는다.
5. `guard`에는 `{"ticket":T}`를 보내 같은 확인이 아직 유효한지 검사한다. 현재 상태는 `current`다. 가격 확인 결과의 상품별 시각도 별도로 지킨다. `cancel`은 미래 방문과 현재 티켓을 무효화한다. 즉시 외부 예약과 화면도 닫는다. 시계 역행, 상태 불명, 연결 오류 또는 종료 코드 2의 `hold`는 보류한다. 가격 검산과 표시 승인, 실제 3초 이상 화면 표시, 열람과 주문 기록은 각각 분리한다.

기본 모드와 이 모드의 DB는 호환되지 않는다. 등록할 때 자료를 선택한다. 기존 사용자가 새 모드를 활성화하거나 기존 DB를 변환해야 할 필요는 없다.
## 상품이 많을 때 한 번 실행한 프로그램으로 처리하기

Linux 호스트가 상품별로 Python을 새로 시작하는 시간을 줄이려면 방문마다 아래 명령을 한 번만 실행한다. 이 명령은 `take` 또는 `wait`로 티켓을 받은 뒤 사용한다. 호스트가 자식 프로세스의 표준 입력과 출력을 비공개 파이프로 연결한다. 새 방문 발급, 등록, 취소, 다른 DB 선택은 파이프에서 할 수 없다.

```sh
python3 -I -B OfferWatch-CheckPlan.zip discover session "$db"
```

한 줄에 UTF-8 JSON 객체 하나를 보내고 출력 한 줄을 확인한 뒤에만 다음 요청을 보낸다. 한 줄은 LF를 제외한 전체가 128 KiB 이내다. `op`는 `scan`, `quote`, `guard` 중 하나이고 `data`는 위의 단건 명령과 같은 객체다. 아래 함수는 신뢰하는 로컬 호스트에서 파이프를 연결한 뒤 사용한다. 파이프를 텍스트 모드로 열지 않는다.

```python
import json

def ask(child, op, data):
    line = json.dumps({"op": op, "data": data}, ensure_ascii=False,
                      allow_nan=False, separators=(",", ":")).encode("utf8")
    if len(line) > 131072:
        raise ValueError("session input too large")
    child.stdin.write(line + b"\n")
    child.stdin.flush()
    reply = child.stdout.readline(131073)
    if not reply.endswith(b"\n"):
        raise ValueError("incomplete reply")
    result = json.loads(reply)
    if result.get("status") == "hold":
        raise ValueError("hold")
    return result
```

다음은 티켓 상태를 확인하는 호스트 예시다. `kit`과 `db`는 호스트가 미리 정한 절대 경로이고 `ticket`은 현재 방문에서 발급한 값이다. 실제 목록 확인과 검산도 같은 `with` 블록 안에서 처리한다.

```python
import subprocess
import sys

def check_visit(kit, db, ticket):
    cmd = [sys.executable, "-I", "-B", kit, "discover", "session", db]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        state = ask(child, "guard", {"ticket": ticket})
        child.stdin.close()
        if child.wait(timeout=5) != 0:
            raise ValueError("hold")
        return state["status"] == "current"
```

- `ask(child, "scan", packet)`에 쓰는 `packet`은 `STORE.ko.md`의 `scan_input` 반환값을 `json.loads`로 읽은 객체다. `products`는 원본 상품 배열이다. `checkouts`일 때만 나열된 상품의 허가된 검산을 진행한다.
- `ask(child, "quote", bill)`에는 실제로 받은 상품별 증거를 즉시 전달한다. `verified`에서만 가격을 인정하고 종료 시각은 별도로 검증한다. 상품마다 새 검산과 최신 시각이 필요하다. 아직 처리하지 못한 오래된 요청의 시각을 덮어쓰지 않는다.
- `ask(child, "guard", {"ticket": ticket})`로 방문이 여전히 유효한지 확인한다. 호스트가 별도 프로세스에서 `cancel`하면 이후 요청에도 취소가 반영된다. EOF로 파이프를 닫고 자식의 종료 코드를 확인한다. 파이프 종료는 등록 취소가 아니다. 형식 오류는 `hold` 한 줄과 종료 코드 2로 처리한다. 끊긴 연결·시간 초과·알 수 없는 결과는 보류하며 소진된 증거를 재사용하지 않는다.
- 유지되는 것은 프로세스다. 매 요청마다 기기 DB에서 현재 상태를 다시 읽어 한 건씩 처리한다. 명령에 네트워크, 계정 접근이나 백그라운드 실행 권한을 추가하지 않는다.
