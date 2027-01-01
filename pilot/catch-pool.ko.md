# 비서가 같은 매장을 볼 때 공개 목록 조회를 합치는 방법

같은 호스트 안의 비서들이 한 매장의 **동일한 공개 가격과 마감**을 읽을 때 쓴다. 지켜보는 상품, 한도, 쿠키, 배송지, 장바구니와 표시 권한은 각 비서가 관리한다. 회원·지역·언어·세금·통화·채널에 따라 내용이 다르거나 공개 여부가 불확실하면 합치지 않는다. 그룹에 사람이 한 명뿐이라면 일반적으로 기다릴 이유가 없다.

## 바로 실행하기

CheckPlan의 `CheckEnd.pyz` 또는 단독 검사기와 Python 3.11 이상만 쓴다. 예시는 가상 시각으로 저장된 매장 원문을 읽고 외부로 보내거나 주문하지 않는다.

```sh
python3 -I -S -B CheckEnd.pyz pool demo
python3 -I -S -B CheckEnd.pyz pool example | python3 -I -S -B CheckEnd.pyz pool estimate
```

첫 결과는 6개 비서가 같은 읽기 1회를 사용해 1·2·6번만 일치하는 경우다. 두 번째는 같은 시각에 확인하는 4개 비서가 각각 읽으면 4회, 판매자가 정한 공개 묶음을 호스트가 한 번씩 읽으면 2회, 각 비서가 필요한 묶음을 따로 받으면 5회가 되는 예다.

`pool estimate`에는 아래 형태의 가상 목록을 표준 입력으로 넣는다. 매장의 비공개 상품, 고객 식별자와 실제 주문을 사용할 필요가 없다. 비서는 하나의 호스트에서 승인된 묶음 안의 상품만 본다고 가정한다. 1~256개 묶음과 1~256개 관심 목록, 한 목록당 최대 100개 상품을 지원한다. 공개 묶음끼리 중복 SKU는 허용하지 않는다. 개인별 관심 상품은 그룹을 넘을 수 있다.

```json
{"groups":[["A","B","C"],["D","E"]],"watches":[["A"],["B"],["A","D"],["D","E"]]}
```

- `individual_reads`와 `identical_reads`는 각각 개인별 목록 조회 수와 완전히 동일한 요청만 묶었을 때의 수다.
- `shared_reads`는 해당 라운드에 필요한 공개 목록 수다. `private_items`와 `shared_items`로 항목 수가 커지는지도 비교한다. `without_shared_host`는 단말이 각각 공개 목록을 내려받는 수다.
- 겹침이 적거나 참여율이 낮다면 공동 조회가 손해다. 상품별 공개 가격과 정책이 같은 경우에도 관심 목록이 외부에 알려지는 범위에 차이가 있다. 비용이 낮다는 이유로 개인 SKU를 보내는 경로로 자동 전환하지 않는다.

## 호스트에 연결하는 최소 예제

다음은 첫 명령의 단독 파일 안에 있는 패키지를 별도 Python 프로세스에서 사용하는 예다. 신뢰한 로컬 파일 경로를 고정한다. `entries`는 이전 `notice` 설명의 검산 레코드와 같은 형식이다. 원본 읽기와 동의·철회 확인 코드는 호스트가 제공한다. 데모가 읽은 과거 응답을 실시간 확인으로 사용할 수 없다.

```python
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path("CheckEnd.pyz").resolve(strict=True)))
from tools import offerwatch_catch_pool as pool
from tools.offerwatch_catch_pool_round import RoundGroup

async def review_round(approved, entries, fetch, has_consent, current_guard):
    # 한 번의 고정된 모의 라운드에만 사용한다.
    group = RoundGroup("shop", approved, fetch, expected=len(entries),
                       release_at=10, wait_ms=500, reserve_ms=300)
    async def one(index, entry):
        sku = entry["bill"]["sku"]
        return await pool.check(
            group, store="shop", product_id=approved[sku],
            bill=entry["bill"], verified=entry["verified"],
            consent=lambda: has_consent(index),
            guard=lambda: current_guard(index),
        )
    try:
        return await asyncio.gather(*(one(i, v) for i, v in enumerate(entries)))
    finally:
        await group.close()
```

이 예시는 한 신뢰 경계 안의 통합 시험용이다. 실제 비서 호스트는 각 작업의 결과도 해당 비서에만 돌려준다. 금액이나 시각이 고객마다 달라지면 공개 공통 목록을 사용하지 않는다. 예상 수는 이미 검산을 마치고 참여를 승인한 호출자 수다. 먼저 받은 견적을 대량으로 모아 오래 기다리면 시간이 만료되므로 실제로는 각 견적이 끝날 때 바로 해당 작업을 시작한다.

1. 한 호스트의 한 이벤트 루프에서 인증한 매장과 동일한 공개 정책·고정 그룹마다 한 인스턴스를 쓴다. `approved`는 매장이 미리 승인한 SKU → 정수 상품 ID다. 매장에 보내는 쿼리는 전체 그룹으로 고정한다. 개별 고객의 요청 시각과 그룹 인기도까지 숨기는 방식은 아니다.
2. 호스트의 `async fetch(path)`가 확인한 원점으로만 조회한다. 동일한 공개 경로와 등록된 호스트, 상태 200, 캐시 및 중간 병합 없이 시작한 최신 응답, 크기·타임아웃 제한을 독립적으로 검증한다. 성공할 때만 `pool.Origin("shop", path, 원문바이트, True, 200)`을 반환한다. 상품 본문이나 판매자 입력이 최신성을 선언할 수 없다. 인증 헤더나 쿠키, 개인 식별자가 필요한 조회는 제외한다. 전송 콜백은 비서별 상태를 캡처하지 않는다.
3. `has_consent`와 `current_guard`는 해당 비서의 현재 동의와 티켓 상태를 동기적으로 확인한다. 취소된 호출은 재사용하지 않는다. 판매자 변경 신호나 그룹 세대가 바뀌면 같은 이벤트 루프에서 `group.invalidate()`로 대기 중이거나 전달 전인 응답을 폐기한다. 이후 정책이 바뀌었으면 인스턴스를 닫고 새로 만든다. 표시한 뒤의 변경에는 호스트 자체 철회 절차가 필요하다.
4. `PublicGroup`은 기본 대기 0ms이며 조회를 시작한 뒤에 도착한 호출은 항상 다음 요청에 넣는다. 연속 감시에서는 한 번의 조회에 합류하지 않은 요청을 계속 다음 차례로 보낸다. `ReadyGroup`은 정한 수가 먼저 모이면 출발한다. `RoundGroup`은 전체 참여자 수를 아는 단일 회차용으로 완료한 수만큼 남은 목표를 줄인다. 참여 전에 취소되어 `read`에 도달하지 않는 자리를 호스트가 확실히 구분할 때만 해당 자리마다 한 번 `group.skip()`을 호출한다. 구분할 수 없다면 타이머를 사용한다.
5. 상한은 진행·대기 합계 256개, 최대 대기 500ms, 기본 수신 시간 제한 900ms다. 요청 전 남겨 두는 서버 처리 여유는 기본 300ms다. 실측 응답 시간과 남은 표시 시간을 보고 조정한다. `matched`는 표시 승인이 아니다. 실제 표시 직전까지 동의와 기한을 재확인하고 판매자 변경·가격 불일치·취소·기한 경과 시 보류 또는 철회한다.

공개 시간 필드 설정은 함께 배포하는 `NOTICE.ko.md`에 있다. 입점 매장과 고객 계정 없이도 위 두 명령으로 실험할 수 있다.

## 먼저 온 비서가 이미 예정된 후속 조회를 기다리는 선택 기능

`from tools.offerwatch_catch_pool_follow import FollowGroup`으로 불러온다. 위 예제의 그룹 생성 부분만 `group = FollowGroup("shop", approved, fetch, wait_ms=0)`으로 바꿔 시험할 수 있다. 첫 결과가 도착했을 때 후발 비서가 다음 차례를 요청한 경우, 먼저 온 비서도 그 결과를 한 번만 기다린다. 새로운 요청을 추가하지 않는다. 대기 중인 후속 요청이 모두 취소되거나 오류가 나면 원래 가격으로 되돌리지 않는다.

두 실험 기록에서 후속 응답 지연이 900ms이면 변동 없는 여섯 상품도 기한을 넘겨 보류했다. 여유가 부족하거나 후속 응답 지연이 큰 매장은 기존 경로와 비교해 결정한다. 후속 수요가 없거나 그 뒤 또 바뀐 경우에는 이 기능도 최신성을 보장할 수 없다. 판매자 변경 통지와 실제 표시 직전의 확인 절차를 유지한다.
