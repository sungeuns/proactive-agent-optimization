# Python 개인 에이전트로 판매자 예고 읽기

Python 3.11 이상에서 표준 라이브러리만 씁니다. 판매자는 상품 파일을 검토해 최초 할인 예고인 `when-1` JSON 하나를 공유합니다. 에이전트는 본인이 승인한 상품과 시간만 기기에서 대조합니다. 같은 판매자 예고를 Python과 Node 양쪽에서 읽을 수 있습니다.

## 예시로 시작하기

압축을 푼 폴더에서 실행합니다. 테스트 시계와 가상 상품을 사용합니다.

~~~sh
python3 -I -B tools/mixed_agent.py demo
~~~

예시 상품 5개가 두 번의 조회 후보에 들어갑니다. 첫 시각 1800000120에 `read`, 같은 시각 복원 후 `wait`, 1800000480에 두 번째 `read`가 나옵니다. 실제 가격 조회, 알림 전송이나 주문은 없습니다.

## 내 기기에서 확인할 시각 계산하기

판매자가 준 파일은 원문 그대로 보관합니다. CSV, XML이나 매장 관리 화면 응답은 판매자가 공개용 예고로 변환한 뒤에만 이 도구에서 읽을 수 있습니다. 아래 코드는 폴더 최상단에서 실행하는 완결된 가상 예시입니다.

~~~python
from tools.mixed_agent import review, timer

text = '{"v":"when-1","scope":{"store":"demo","country":"KR","currency":"KRW","edition":"one"},"created":1800000000,"windows":[["LAMP",1800000040,1800000130],["BAG",1800000150,1800000260]]}'
settings = {
    "scope": {"store":"demo", "country":"KR", "currency":"KRW", "edition":"one"},
    "created": 1800000000,
    "approved": True,
    "items": ["LAMP", "BAG", "MUG"],
    "registeredAt": 1800000000,
    "until": 1800000300,
    "slots": [1800000060, 1800000120, 1800000180, 1800000240],
    "budget": 2,
    "reserve": 10,
    "slack": 2,
    "strategy": "announced",
    "localId": "device1",
}
plan = review(text, settings)
assert plan["times"] == [1800000060, 1800000180]
assert plan["covered"] == ["LAMP", "BAG"]
assert plan["withoutNotice"] == 1

agent = timer(text, settings)
decision = agent.advance(1800000060)
assert decision["state"] == "read"
saved = agent.checkpoint()
restored = timer(text, settings, saved)
assert restored.advance(1800000060) == {"state":"wait", "due":1800000180}
restored.stop()
assert restored.advance(1800000180) == {"state":"closed"}
~~~

- 실제 파일은 `Path("notice.json").read_bytes().decode("utf-8")`로 읽습니다. 먼저 `from pathlib import Path`를 실행하세요. 줄바꿈 추가, 공백 변경, 키 재정렬은 허용하지 않습니다. 원문은 최대 512 KiB입니다.
- 호스트가 별도로 확인한 매장, 국가, 통화, SKU 버전과 작성 시각을 `scope`, `created`에 넣습니다. 예고 파일의 값을 그대로 복사해 발행자를 인증할 수 없습니다. 사용자 동의가 있어야 `approved`를 참으로 둡니다. 매장에서 상품 코드가 같은 옵션을 가리키는지도 확인하세요.
- 공개 예고와 개인 관심 목록은 각각 1~2,000개까지입니다. 대소문자가 정확히 맞아야 동일한 상품입니다. 목록 안에서 대소문자만 다른 두 코드는 허용하지 않습니다. 예고에 없는 MUG는 `withoutNotice`에 포함됩니다. 누락만으로 판매자가 할인을 취소했다고 판단하지 않습니다.
- 시각은 Unix 초 정수입니다. `slots`는 등록과 예고 작성 이후, 감시 종료까지 여유를 둔 후보 1~1,024개입니다. 오름차순으로 중복 없이 지정합니다. `budget`은 0~32회이며 후보 개수 이내입니다. `reserve`는 검증과 표시를 위한 양의 여유 초입니다. 예시에서 1800000120은 스탠드 할인 종료까지 정확히 10초라 후보에서 해당 상품을 제외합니다.
- `review`는 매장 예고를 기준으로 지정한 횟수만큼 시각을 고릅니다. `reachable`은 모든 후보를 쓸 때 도달할 수 있는 관심 상품 수, `covered`는 선택한 후보와 겹치는 상품 목록입니다. `preferStarts`를 참으로 두면 같은 수의 상품을 포함하는 일정 중 할인 시작에 맞는 경우를 우선합니다. 다음으로 후보 순번 간격의 제곱합 `gap`이 작은 쪽을 고릅니다. 후보 개수에 여유가 있으면 아무 할인과도 겹치지 않는 시각이 선택될 수 있습니다.
- `timer`의 `strategy`는 예고를 활용하는 `announced`와 후보 순번만 고르게 나누는 `spread`를 지원합니다. `slack`은 기동 후 허용할 최대 지연 초이며 0 이상, `reserve`와 인접 후보 간격보다 작습니다. 사용자가 관심을 철회하면 `stop()`을 호출하고 종료 상태를 보관합니다.

명령줄로 시각만 비교하려면 `text`와 `settings`를 키로 둔 JSON 객체를 표준 입력으로 전달합니다. `text`는 예고 원문을 담은 문자열입니다. 전체 입력 한도는 1.5 MiB입니다. 결과에는 선택한 관심 상품 코드와 시각이 포함되므로 개인 기기에만 둡니다.

~~~sh
python3 -I -B tools/mixed_agent.py review < input.json
~~~

## 중단 후 안전하게 이어가기

1. 한 구독의 최신 상태를 한 프로세스만 쓰도록 호스트에서 관리합니다. `advance(now)`의 시계는 뒤로 움직일 수 없습니다. 이미 지난 시각은 허용 지연 이내에만 사용합니다. 놓친 요청을 한꺼번에 실행하지 않습니다.
2. `read`는 조회 한 번을 차감했다는 뜻입니다. 요청을 보내기 전에 호스트가 `checkpoint()`의 최신 결과를 영구 저장하세요. 저장할 수 없다면 요청을 보류합니다. 실제 요청에 실패해도 이미 차감한 기회가 복구되지는 않습니다.
3. 실제 표시 전에는 최신 가격, 대상 옵션과 재고, 배송비 포함 총액, 기한과 알림 권한을 다시 확인해야 합니다. 정정이나 철회가 오면 이전 타이머를 중단하고 남은 예산을 확인합니다. 이 도구는 정정을 자동으로 병합하지 않습니다.
4. 재시작 시 같은 예고 원문, 같은 설정, 같은 `localId`로만 최신 상태를 복원합니다. Node의 `tools/when_agent.cjs`와 교대할 때는 설정의 `scope` 키 순서까지 유지합니다. 저장 상태의 `binding`은 다른 등록을 잘못 이어 쓰는 일을 감지합니다. 사용 주체의 인증과 예전 상태로의 되돌리기 방지는 호스트에서 별도로 처리해야 합니다.

## 행사가 하루 밀릴 수 있을 때

`compare(text, settings)`는 86,400초 간격의 후보 14개와 조회 1회 또는 2회를 사용합니다. 매장 예고대로 여는 경우와 모든 할인이 하루 밀리는 경우에 각각 몇 상품을 확인할 수 있는지 비교합니다. 후보별로 행사 기간과 검증 여유를 먼저 적용하고, 남은 후보만 한 칸 늦춥니다. 마지막 날 뒤로 넘어간 후보는 제외합니다. 처음부터 확인할 수 없던 할인은 두 경우 모두 제외합니다.

| 비교 결과 | 시각 선택 기준 |
|---|---|
| `spread` | 예고대로 열렸을 때 확인 가능한 상품 수, 동률이면 첫 확인 기회에 맞는 상품 수 |
| `hold` | 예고대로 열렸을 때의 상품 수를 최대화한 뒤, 하루 밀렸을 때의 상품 수, 두 경우의 첫 확인 기회 수 합계 순 |
| `buffer` | 두 경우의 상품 수 합계, 동률이면 두 경우의 첫 확인 기회 수 합계 |

모든 점수가 같으면 후보 순번 간격의 제곱합이 작은 일정을 고릅니다. 그래도 같으면 마지막 확인을 더 일찍 하는 일정, 이어서 첫 확인을 더 일찍 하는 일정 순입니다. 각 경우의 상품 수는 `onTime`과 `late`, 그중 첫 확인 기회에 맞는 수는 `starts`와 `lateStarts`입니다. 한 상품이 두 경우에 각각 한 번씩 포함될 수 있습니다.

아래 코드는 앞 예시의 `settings`를 사용합니다. 4일째 하루만 할인하는 상품이 하루 밀리면 5일째 조회가 필요합니다.

~~~python
import json
from tools.mixed_agent import compare, timer

def day(n):
    return 1800000000 + 86400 * n

spans = [(2,11), (5,8), (6,14), (4,5), (4,11)]
rows = [[f"P{i}", day(a), day(b)] for i,(a,b) in enumerate(spans)]
notice = json.dumps({
    "v":"when-1", "scope":settings["scope"], "created":day(0), "windows":rows
}, separators=(",",":"))
grant = settings | {
    "items":[r[0] for r in rows], "slots":[day(i) for i in range(1,15)],
    "until":day(15), "strategy":"hold", "localId":"two-weeks"
}
results = compare(notice, grant)
assert results["spread"]["times"] == [day(4), day(6)]
assert results["hold"]["times"] == [day(4), day(7)]
assert results["buffer"]["times"] == [day(5), day(7)]
watch = timer(notice, grant)
assert watch.times == (day(4), day(7))
~~~

이 예시에서 예고대로 열리는 경우와 하루 늦게 열리는 경우를 순서대로 보면 `spread`는 5개와 3개, `hold`는 5개와 4개, `buffer`는 4개와 5개입니다. 두 시나리오의 실제 발생 확률은 측정하지 않았습니다. 타이머에서 `hold` 또는 `buffer`를 고르면 위 비교의 해당 일정을 사용합니다. 기존 타이머의 `strategy="spread"`는 예고를 쓰지 않는 균등 분산 옵션이어서 `compare`의 동명 항목과 구분해야 합니다. 전략을 바꾸면 기존 저장 상태를 그대로 재사용할 수 없습니다.
