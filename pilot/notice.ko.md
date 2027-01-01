# 포장비를 바꾸기 전에 알리는 실습

감시를 허가한 사용자가 원하는 것은 가격이 맞는 최우선 상품 한 개입니다. 판매자가 여러 상품의 포장비를 편집할 때, 기기는 배송지를 전송하기 전에 저장 결과를 기다릴 수 있습니다. 상품을 고른 뒤에는 선택한 상품과 더 선호하는 상품의 변경을 받으면 표시를 멈춥니다.

## 1. 매장 없이 30개 조합 재현

Linux, Python 3.12 이상입니다. 아래 명령은 인터넷 연결, 사용자 화면과 사용자 계정을 사용하지 않습니다.

```sh
python3 -I -B OfferWatch-Notice.zip demo
```

결과는 상황별 여섯 줄의 자료를 담은 JSON입니다. raise는 A 인상, waive는 A 면제, urgent는 짧은 기회, cancel은 미변경, lost는 완료 유실입니다. screen은 시뮬레이터가 처음 넘긴 상품입니다. withdrawn은 이후 변경 신호로 닫은 경우입니다. first_ms와 closed_ms는 준비 후 경과 시간입니다. restart가 done이면 쓴 기회를 재시작으로 복원하지 않았습니다.

| 방식 | 배송지 직전의 행동 | 변경 신호 처리 |
|---|---|---|
| plain | 준비되면 바로 진행 | 없음 |
| after | 준비되면 바로 진행 | 저장 완료 뒤 보류 또는 회수 |
| timer | 준비 후 항상 600ms 대기 | 완료 뒤 보류 또는 회수 |
| notice | 예고한 편집이 끝날 때까지 대기 | 시작과 완료 |
| pace | 표시 여유 1,200ms 이상이면 최대 600ms 대기, 완료가 오면 앞당김 | 완료만 |
| room | pace와 같은 여유 확인, 진행 중인 편집은 완료까지 기다림 | 시작과 완료 |

위 시간은 시험값입니다. 한 가지가 항상 우수한 것은 아닙니다. 데이터가 무관할 때도 기다리면 짧은 기회를 놓칩니다. 저장 예고가 취소돼도 이미 닫은 화면은 복구하지 않습니다.

## 2. 판매자와 기기를 별개로 연결하기

압축을 새 폴더에 풀면 테스트했던 OfferWatch-Handoff.zip, 클라이언트와 판매자 쪽 파이썬 예제가 있습니다. 하위 ZIP은 그대로 보존하세요. [Handoff 실습](handoff.ko.md)과 [Packing의 매장 설정](packing.ko.md)을 따라 임시 매장에서 Select, Sprint, Next를 켭니다. 하위 ZIP 안의 docs/next.ko.html로 후보 파일을 만듭니다. 원화 단순 상품, 한도와 시험 배송지, 우선순위, 수량 1개가 실습 범위입니다.

```sh
python3 -I -B OfferWatch-Handoff.zip begin watch --stage address --share-list --guest-cart < bouquet-watch.json
python3 -I -B OfferWatch-Handoff.zip pending watch
```

관심 상품 번호 목록의 공유와 비회원 전용 카트 개설은 따로 허가합니다. 이 예제는 이 감시의 tick 한 번만 다룹니다. 판매자 신호가 조회나 사용자 승인을 대신할 수 없습니다. 승인한 앱이 다음 시각을 예약합니다.

판매자 쪽에서 이미 권한을 확인한 관리 기능을 다음처럼 감쌉니다. 해당 상품에 영향을 주는 편집을 시작하기 전에 호출합니다. 함수 인자는 앱에서 제공해야 합니다.

```python
from tools.notice import publish

def edit_fees(send_bytes, write_and_read_back):
    return publish([10, 11], send_bytes, write_and_read_back)
```

write_and_read_back은 저장하고 다시 읽어서 변경을 확인하면 True, 변경이 없음을 확인하면 False를 반환합니다. 모르면 예외를 냅니다. 예외 때는 완료를 발행하지 않습니다. 시작 전송이 예외를 내면 예시 함수는 저장을 호출하지 않습니다. 실사용 매장의 저장 경로를 차단하지 않도록 전용 시험 작업에서만 호출합니다. 전송할 값은 정렬된 영향 상품 번호 1~10개, 임의의 편집 식별자, opening 또는 saved 또는 unchanged 및 고정 형식 이름입니다. 가격·한도·배송지·목록 순서·카트 토큰을 싣지 않습니다. 직접 SQL, 다른 관리자, 연동 시스템을 통한 우회 변경은 감지하지 못합니다.

기기 앱의 한 감시에 한 표시 주체와 한 Gate를 둡니다. 아래 예시는 앱이 제공하는 send, close, window, listen, ready_now 콜백을 연결하는 방법입니다. 별도 스레드나 이벤트 루프에서 poll과 신호 처리를 계속합니다.

```python
from pathlib import Path
import subprocess
import sys
from tools.bouquet import Display
from tools.handoff import current
from tools.notice_owner import collect
from tools.notice_window import Window

def check_once(folder, send, close, window, listen, ready_now):
    path = Path(folder).resolve()
    state = current(path)
    if state["stage"] != "address":
        raise ValueError("address stage required")
    gate = Window(state["policy"]["watch"], Display(send, close), "room")
    # listen starts the edit receiver and polling independently. Its cleanup
    # callback also cancels an active notification on host shutdown.
    cancel = listen(gate.receive, gate.poll, gate.stop)
    try:
        with subprocess.Popen(
            [sys.executable, "-I", "-B", "OfferWatch-Handoff.zip", "tick", path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as child:
            result = collect(child, gate, window)
        if ready_now() and gate.deliver(result):
            return gate, cancel
    except Exception:
        gate.stop()
        cancel()
        raise
    gate.stop()
    cancel()
    return None
```

- window은 기기가 직접 정한 표시 가능 시작과 새 표시 마감의 Unix 밀리초 두 개를 즉시 돌려줍니다. 기기 준비, 사용자 동의 또는 화면 확보에 실패하면 거절합니다. 미리 공급한 시간이 무효가 되는 즉시 gate.stop을 호출하세요. 사용자와의 대화를 기다리며 마지막 승인을 지연시키지 않습니다.
- 외부에서 온 바이트를 자식 프로세스에 넣지 않습니다. 판매자를 먼저 인증하고 해당 매장에 연결된 전용 채널의 메시지만 gate.receive에 보냅니다. 이 ZIP은 공개 서버와 인증 기능을 제공하지 않습니다. 다른 감시나 다른 매장의 메시지를 섞지 않습니다. 프로세스 중단 시 수신이 끊긴 메시지를 복구하지 못합니다.
- send는 한 알림과 유지 시간(ms)을 받고 닫기 ID를 반환합니다. 성공한 경우 반환된 gate와 수신기를 유지하고, 표시 종료·철회·오류 시 gate.stop과 cancel을 호출합니다. poll은 기한이 되면 기존 알림을 닫습니다. 실제 기기 표시 성공은 앱에서 확인해야 합니다. 네트워크 기한과 독립적으로 기존 알림을 정리합니다.

```sh
python3 -I -B OfferWatch-Handoff.zip stop watch
```

stop은 폴더를 중지합니다. 기존 외부 요청, 이미 전달된 알림, 기기의 예약과 수신기는 앱에서 정리해야 합니다. 같은 기회로 다시 카트를 만들지 않습니다. 주문, 결제, 재고·가격 고정은 하지 않습니다.
