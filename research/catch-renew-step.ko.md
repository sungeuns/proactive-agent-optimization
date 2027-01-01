# 가격표를 매번 처음부터 만들 필요가 있을까

2026년 12월 29일 UTC · [변환 시간 계획](catch-renew-step-plan.ko.md) · [시간 원자료](../results/measured/catch-renew-step.json) · [별도 실행 계획](catch-renew-step-cli-plan.ko.md) · [별도 실행 기록](../results/measured/catch-renew-step-cli.json) · [갱신 도구](../tools/offerwatch_renew_step.py)

**실행 중인 판매자 프로그램이 직전 공개 JSON과 새 가격표 한 장으로 다음 판을 만들면, 매번 누적 CSV 전체를 읽을 때보다 변환 시간이 약 1/21로 줄었다.** 매번 Python을 새로 실행하고 파일을 교체할 경우 총 시간은 43.90초에서 38.95초로 줄었다. 이 결과는 판매자의 공개 가격표 생성 비용에 적용한다. 기한 내 표시 결과는 [별도의 매장 시험](catch-renew-reconnect.ko.md)에서 확인했다.

## 같은 가격표 784개를 만드는 시간

[고정한 공개 자료](https://github.com/scos-lab/steamcozy-prices/tree/110aaa2de166c1a62a1256f44dd756ae51ce1b54/data)의 [7월 시작](../results/measured/catch-renew-calendar-inputs.json)과 [10월 시작](../results/measured/catch-renew-spacing-inputs.json) 기간에서 각각 첫 50판을 읽었다. 미국·독일·영국·호주·캐나다·일본·브라질·중국 시장별로 50판 모두 유효하고 첫 판에서 할인 중인 유료 상품을 앱 번호 오름차순으로 100개씩 골랐다. 선택을 위해 이후의 관측 여부를 사용했으므로 누락 없는 자료의 변환 성능에 한정한다.

2개 기간 × 8개 시장 × 첫 두 판부터 50번째 판까지 49개 출력이다. 16개 목록 모두 첫 두 판은 원래 변환기로 처리했다. 그 뒤부터 전체를 다시 읽거나 직전 결과에 새 CSV를 한 장씩 반영했다. 모든 방법에서 새 가격표의 상품과 금액, 시각 순서를 검사한다. 실행 순서 여섯 가지를 한 번씩 사용했다. 같은 판을 만든 세 방법의 출력은 **여섯 번 모두 784개씩 바이트 단위로 같았다**.

| 실행 중인 프로그램에서 한 묶음을 처리하는 방식 | 경과 시간 중앙값 | CPU 시간 중앙값 | 전체 재처리 시간 ÷ 해당 시간 |
| --- | ---: | ---: | ---: |
| 각 시점까지의 전체 CSV 변환 | 8,429.33ms | 8,428.68ms | 1 |
| 직전 JSON 재검증과 새 CSV 한 판 | 399.44ms | 399.36ms | 21.10 |
| 검증한 직전 상태를 메모리에 보관하고 새 판 반영 | 230.08ms | 229.97ms | 36.64 |

회차별 전체 변환과 직전 JSON 방식의 경과 시간 비율은 20.88~21.44였다. Python 3.14.6에서 메모리에 준비한 입력을 사용했고, 직렬화와 첫 두 판의 변환을 포함했다. 원본 이력 준비, 디스크, 서버 운영, 장부 대조, 비서 전송과 구매 검산은 제외했다. **이미 검증한 상태를 메모리에 갖고 있는 시스템이라면 그 상태를 유지하는 편이 이 시험에서 가장 빨랐다.** 가격 이력을 보유하지 못하는 비서에 전달할 내용은 [보관량 비교](catch-renew-retention.ko.md)를 참조한다.

## 실행할 때마다 Python을 시작한다면

위 결과를 확인한 뒤 [추가 시험](../optional/catch_renew_step_cli.py)을 진행했다. 같은 판마다 두 방식의 순서를 교대로 바꿔 총 1,568개 프로세스를 실행했다. 표준입력과 표준출력, 같은 임시 폴더에서의 파일 교체가 포함된다. 직전 JSON 방식이 784회 중 631회 빨랐다. 전체 변환과의 총 시간 비율은 **1.127배**다. 각각의 출력은 서로 같고 위 실험의 시장별 지문에도 일치했다. 디스크 강제 동기화는 생략했다. 다른 회귀 검사와 겹친 단일 실행이므로 시스템에 따른 편차가 있을 수 있다.

## 판매자 실습

저장소 최상위에서 임시 폴더를 쓰는 아래 예시는 [공개 예제](../examples/renew-calendar/shift.csv)의 앞 일곱 판을 먼저 변환한다. 마지막 판을 추가한 결과가 여덟 판 전체를 읽은 결과와 같은지 검사한다. 실제 판매자 파일이나 서버 설정은 바꾸지 않는다.

```sh
python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys
from tools import offerwatch_renew_calendar as calendar

raw = Path("examples/renew-calendar/shift.csv").read_bytes()
rows = raw.splitlines(keepends=True)
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "prior.json"
    path.write_bytes(calendar.pack(b"".join(rows[:-4])))
    current = rows[0] + b"".join(rows[-4:])
    job = run([sys.executable, "-B", "-m", "tools.offerwatch_renew_step",
               str(path), "1768003200100"], input=current, capture_output=True, check=True)
    assert job.stdout == calendar.pack(raw)
    print(calendar.inspect(job.stdout, 1767657600100, 1768089600000))
PY
```

운영 중인 판매자 프로그램에서는 `advance(previous, raw, previous_end_ms=expected)`를 호출한다. 이전에 신뢰한 공개 JSON과 같은 상품 전부가 한 번씩 담긴 새 CSV를 바이트로 제공한다. 직전 관측의 종료 시각은 판매자 쪽의 신뢰하는 순서 기록에서 별도로 얻는다. 성공 시 새 JSON이 반환된다. 누락·중복 상품, 가격 범위 위반, 역행 또는 선행 시각 불일치가 있으면 보류한다.

직전 판의 시각도 잘못 알려 주면 중간 판의 누락을 발견할 수 없다. [누락 실험](../tests/test_catch_renew_step.py)에서 중간 정상가를 빼고 옛 시각을 함께 제공하자 재할인을 놓쳤다. 이 변환기에는 이전 기록을 인증하는 기능이 없다. [재연결 서버](../pilot/renew-checkpoint.ko.md)는 전체 원본과 장부를 대조하는 별도 도구이며 현재 이 변환기를 사용하지 않는다. 속도 때문에 서버의 이력 대조를 생략하지 않는다.

## 재현

```sh
python3 -B -m optional.catch_renew_step
python3 -B -m optional.catch_renew_step_cli
python3 -B -m unittest tests.test_catch_renew_step
```

보관된 기록과 소스 지문을 대조한다. [원자료 가공](../optional/catch_renew_step_data.py)과 [시간 측정](../optional/catch_renew_step.py)은 원본 CSV가 기존 두 자료 폴더에 있을 때만 재실행한다. `python3 -B -m optional.catch_renew_step_data`로 전용 로컬 캐시를 한 번 만들고, 준비된 경우 `python3 -B -m optional.catch_renew_step --replay`와 `python3 -B -m optional.catch_renew_step_cli --replay`를 실행한다. 캐시를 배포본에 넣지 않았다.
