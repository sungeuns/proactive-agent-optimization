# 저장한 할인 공지를 새 프로세스에서 다시 읽기

판매자가 웹훅으로 보낸 상품 변경을 수신기가 디스크에 기록한 직후 프로세스가 멈추면, 에이전트는 그 변경을 전달받지 못할 수 있다. 이 실험에서는 별도의 프로세스가 허용된 경로의 최신 순번을 다시 읽는다. **재조회에 성공해도 표시 전에 남은 시간과 동의, 배송 포함 총액을 다시 확인한다.**

[실험 계획](catch-renew-handoff-plan.ko.md) · [SQLite 모듈](../tools/offerwatch_renew_handoff_relay.py) · [검증 코드](../tests/test_catch_renew_handoff_relay.py)

## 직접 재생하기

저장소 최상위 폴더에서 Python 표준 라이브러리만으로 실행할 수 있다. 첫 프로세스는 가격 공지를 저장하고 다음 단계에 전달하기 전에 종료한다. 두 번째 프로세스에는 기대하는 순번을 넘기지 않는다. 예시 시각은 고정된 밀리초이며 실제로 알림을 발송하지 않는다.

```sh
python3 -B -S - <<'PY'
from pathlib import Path
import subprocess
import sys
import tempfile
from tools.offerwatch_renew_handoff_relay import latest

writer = """
import os, sys
from pathlib import Path
from tools.offerwatch_renew_handoff_relay import append

packet = {
    "arm": "queue", "record": [2, 3000, 100000, 1],
    "prior": [1, 1200, 105000, 1], "received": 3150,
    "end": 7000, "http": 204, "size": 2300, "sale_to": 7000,
}
if not append(Path(sys.argv[1]), packet):
    raise ValueError("Expected a new revision")
os._exit(43)
"""
with tempfile.TemporaryDirectory() as home:
    db = Path(home).resolve() / "relay.sqlite"
    child = subprocess.run([sys.executable, "-B", "-S", "-c", writer, db])
    assert child.returncode == 43
    assert latest(db, ("ledger",)) is None
    newest = latest(db, ("queue", "both"))
    print(newest["record"], newest["end"] - 4550)
PY
```

결과는 `[2, 3000, 100000, 1] 2450`이다. 두 번째 변경은 3,000ms에 적용됐고 수신기가 3,150ms에 받았다. 4,550ms에 다시 확인한다면 마감까지 2,450ms가 남는다. 모듈은 만료된 최신 행도 그대로 반환한다. 만료된 최신 가격을 건너뛰고 그보다 앞선 할인 가격으로 돌아가면 이미 끝난 행사를 다시 안내할 수 있다.

## 수신기와 에이전트의 역할

- 수신기가 먼저 전송 출처와 상품 범위를 확인한다. 이 예시의 파일 한 개는 한 매장의 상품 RP-01, 배송 지역 63122, 원화 금액만 담는다. 다른 매장·지역·상품·통화는 별도 파일을 사용한다. 모듈은 서명을 검증하지 않는다.
- `record`와 `prior`의 순서는 순번, 적용 시각, 배송 포함 총액, 구매 가능 여부다. 이 실험은 재고가 있는 상품만 다룬다. 첫 순번에는 직전 값이 없고 그 이후에는 바로 앞 순번이 필요하다. 원문, 비밀키, 사용자 식별자, 관심 목록이나 예산을 기록하지 않는다.
- `append`는 현재 경로의 새 순번을 커밋한 뒤 `True`를 반환한다. 같은 경로로 같은 내용이 다시 오면 최초 수신 시각과 크기를 유지하고 `False`를 반환한다. 서로 다른 경로가 같은 순번을 받으면 수신 사실을 각각 남긴다. 가격, 시각, 기한이나 직전 이력이 충돌하면 해당 쓰기를 거부한다. 기록 오류가 나면 저장을 확인한 것으로 처리하지 않는다.
- `latest`에 조회할 경로들을 지정한다. 경로별 실제 수신 중 가장 높은 순번을 선택한다. 같은 순번이면 수신 시각이 빠른 쪽을 택하고 시각까지 같으면 먼저 기록한 쪽을 택한다. 전달받은 직전 가격이 있다고 해서 그 가격의 별도 수신이 있었다고 추정하지 않는다. 파일이나 해당 경로의 기록이 없으면 `None`이다.
- 기기는 재조회 결과와 평소 받은 공지에 같은 중복 방지·동의 검사를 적용한다. [이전 순번 처리 모듈](../tools/offerwatch_renew_postmark_merge.py)처럼 메모리에만 마지막 순번을 보관하면 프로세스 종료 시 상태가 사라진다. 이미 발급했는지는 기기별 저장 기록에서 확인해야 한다.

## 확인 범위

Python 3.12와 3.14에서 각각 10개 테스트를 실행했다. 수신기 종료 후 새 프로세스의 복구, 처음 쓰는 여덟 작업의 경합, 실패한 쓰기의 되돌림, 경로 조합 15개, 순서 역전과 만료 뒤 재조회가 포함된다. 로컬에서 다음 명령으로 재현한다.

```sh
python3 -B -S -m unittest tests.test_catch_renew_handoff_relay
```

소유자 전용 임시 폴더와 파일을 쓰는 Linux 실험이다. 폴더 권한은 `0700`, 파일 권한은 `0600`이다. 경로 필터는 같은 파일에 접근 가능한 다른 프로세스의 권한을 제한하지 않는다. 예시가 끝나면 임시 폴더도 사라진다. 수신 전에 사라진 변경, 디스크 유실, 재시작 후 경로 재설정, 여러 서버 사이의 복제, 오래된 기록 정리와 실제 사용자 열람은 이 모듈의 검증 범위 밖이다.
