# 판매자 이력과 공개 가격표를 함께 저장하기

같은 상품 집합의 새 가격을 순서대로 받는 **로컬 판매자 프로그램용 Python 실험**이다. 매번 누적 CSV 파일을 교체하는 대신 관측 원본을 추가하고 공개 JSON을 같은 SQLite 트랜잭션에서 갱신한다. 이전 원본 전체를 다시 읽어 대조하며, 새 관측 한 판만 가격 변환기에 넣는다. 비서가 읽는 JSON 바이트는 기존 [가격표 생성기](../tools/offerwatch_renew_calendar.py)와 같다.

## 예제 실행

저장소 루트에서 아래 명령을 실행한다. POSIX 로컬 파일시스템과 SQLite를 포함한 Python이 필요하다. 임시 폴더에서 테스트 판매자와 호스트를 함께 실행하며, 끝나면 폴더를 지운다.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from optional.catch_renew_atomic import get, put
from tools.offerwatch_renew_atomic import Seller, initialize

rows = Path("examples/renew-calendar/shift.csv").read_bytes().splitlines(keepends=True)
start = b"".join(rows[:9])
next_panel = rows[0] + b"".join(rows[9:13])
with TemporaryDirectory() as tmp:
    home = Path(tmp).resolve()
    db, log = home / "shop.sqlite", home / "receipts"
    first = initialize(db, "Demo", start)
    put(log, 0, first.receipt)
    with Seller(db, "Demo") as seller:
        second = seller.append(next_panel, get(log, 1))
        put(log, 1, second.receipt)
        print(second.packet.decode("ascii"))
    with Seller(db, "Demo") as reopened:
        assert reopened.read(get(log, 2)) == second.packet
        assert reopened.history(get(log, 2)) == start + b"".join(rows[9:13])
PY
```

첫 두 관측으로 초기화한 뒤 세 번째 관측을 추가한다. 공개 JSON은 판매자와 호스트가 각자 저장을 마친 다음에만 출력한다. 예제의 `get`과 `put`은 단일 작성자가 별도 로컬 파일에 마지막 확인값을 남기는 시험 코드다. 실제 외부 저장소의 접근 제어, 장애 격리, 여러 작성자의 조정은 구현하지 않는다.

## 판매자와 호스트의 책임

- 신뢰하는 로컬 운영자가 소유한 전용 폴더 `0700`과 원장 `0600`을 사용한다. 심볼릭 링크와 하드 링크를 피한다. 상점과 절대 경로를 고정한다. SQLite가 사용하는 `-wal`, `-shm` 파일을 임의로 이동하거나 지우지 않는다. 원장과 확인값은 모두 비공개로 둔다.
- `initialize(path, store, raw)`는 직접 검토한 최소 두 판의 CSV를 받는다. 기존 원장을 덮어쓰지 않는다. `Seller(path, store)`는 `with` 안에서 사용하고 연결을 여러 스레드가 공유하지 않는다. `append(panel, receipt)`는 머리글을 포함한 새 관측 한 판만 받는다.
- 머리글은 `sku,from_ms,to_ms,regular,unit`이며 BOM 없이 모든 줄을 LF로 끝낸다. 같은 상품 전체를 판마다 정확히 한 번씩 넣는다. 상품 코드는 영문자·숫자·점·밑줄·하이픈으로 1~64자다. UTC 밀리초 관측 구간은 이전 판 이후에 시작한다. 정상가와 판매가는 같은 최소 단위의 양의 정수이며 판매가는 정상가를 넘지 않는다. 누적 CSV 전체는 머리글 하나를 포함해 512 KiB 이내, 상품 수 100개 이내, 본문 5천 행 이내다.
- `initialize`와 `append`는 트랜잭션이 커밋된 뒤 공개할 `packet` 바이트와 새 확인값 `receipt`를 돌려준다. **호스트는 이전 확인값과 보낼 원본을 보존하고, 새 확인값을 별도 신뢰 저장소에 동기화한 다음에만 공개한다.** 같은 호스트에서 요청 순서를 직렬화한다. 같은 확인값으로 경합하면 한 번만 저장된다. `read(receipt)`는 현재 공개 바이트를, `history(receipt)`는 검산한 누적 원본을 반환한다.
- 확인값은 원장별 식별자, 상점, 경로, 순서와 원본, 마지막 관측 종료 시각과 공개 JSON을 묶는다. 이미 저장된 모든 원본과 확인값을 매번 비교하므로 저장 이력 크기에 따라 비용이 늘어난다. 판매자가 검증한 최신 확인값은 호스트가 따로 알고 있어야 한다. 원장에서 임의로 읽은 값으로 외부 기준을 대체하면 과거 원장으로 되돌린 경우를 감지할 수 없다.

## 저장 중 중단됐을 때

1. 미완료 요청에 대해 고정한 직전 확인값으로 `read`가 성공하면 기존 상태다. 같은 새 관측과 그 확인값으로 `append`를 다시 요청할 수 있다.
2. 원장 저장 직후 호스트의 확인값 기록 전에 중단됐을 수 있다. 이때 `recover(panel, receipt)`에 **그 요청의 정확한 원본과 직전 확인값**을 전달한다. 서버가 직전 이력을 다시 변환해 확인하고 바로 다음에 저장된 마지막 한 판이 요청과 바이트 단위로 같을 때만 기존 결과를 돌려준다. 호스트는 확인값을 보존한 다음 결과를 사용한다.
3. 어느 쪽도 검증되지 않으면 공개를 보류한다. 초기 원장 생성 중 중단되어 첫 확인값이 없거나 확인값 저장소까지 손상된 경우 자동 복구하지 않는다. 신뢰 가능한 백업과 운영자가 검토한 원본을 확인한다. 새 기준으로 초기화하면 이전 원장과의 연속성 보장은 끝난다.

이 실험은 신뢰하는 작성자와 호스트를 가정한다. SQL 제약은 정상적인 사용 중 과거 블록의 덮어쓰기와 삭제를 막는다. 시스템 관리자의 고의적 조작, 원장과 외부 기준의 동시 복원, 처음 받은 데이터의 오류나 수집되지 않은 중간 관측은 판별할 수 없다. 확인값은 고객이 알림을 받았다는 증거가 아니다. 고객 데이터·계정·주문을 넣지 않는다.

회귀 검사는 `python3 -B -m unittest tests.test_catch_renew_atomic`로 실행한다.
