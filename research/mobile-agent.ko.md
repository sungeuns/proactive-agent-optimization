# OpenClaw에서 마감 전 확인 시간을 계산할 수 있을까

2026년 12월 26일, Linux에 설치된 OpenClaw 2026.12.12의 `read`와 `exec`로 [배포 스킬](../pilot/offerwatch/SKILL.md)의 `plan`을 시험했다. [17개 입력](../results/mobile-agent.json)에서 출력 JSON과 종료 코드가 직접 실행한 Python CLI 및 사전에 정한 예상값과 모두 일치했다. 8건은 확인 시각을 계산했고 2건은 시간이 부족했으며 7건은 잘못된 입력을 거절했다.

## 에이전트가 결과를 읽을 때

**OpenClaw가 실행을 마쳤다는 사실만으로 확인할 시각이 생겼다고 판단하면 안 된다.** 17건 모두 도구 상태가 `completed`였다. 이 버전에서는 잘못된 입력에도 같은 상태가 나오며 출력 JSON 아래에 `(Command exited with code 2)`가 붙었다. 종료 코드를 먼저 검사하고, 0일 때 JSON의 상태를 확인한다.

| 종료 코드 | JSON 상태 | 처리 |
|---|---|---|
| 0 | `planned` | 상대 시각을 제안한다. 별도 동의가 필요하다. |
| 0 | `too_short` | 남은 시간 안에 확인과 전달을 마칠 수 없다. 확인 목록은 비어 있다. |
| 2 | `invalid` | 입력을 바로잡는다. `--approved`나 `--dir`로 계산과 등록을 합칠 수 없다. |

위 표는 17개 입력에서 관찰한 응답이다. 별도로 Python CLI에 `--first 0.5`를 넣으면 정수 인수 검사에서 종료 코드 2와 사용법 안내만 돌아온다. 따라서 오류가 나면 JSON을 기대하지 말고 계산을 중단한다.

예를 들어 다음 명령을 스킬 디렉터리에서 실행하면 42,885초 후와 82,785초 후를 제안한다.

```sh
python3 -I -B scripts/watch.py plan --window 86400 --lead 3600 --latency 15 --first 42885
```

두 번째 시각에 확인을 시작해 15초 안에 보여 주면 마감까지 적어도 한 시간이 남는다. 첫 확인을 82,770초 후에 시작하면 두 번 모두 가능하다. 1초 늦으면 마지막 확인만 남는다. 첫 확인과 마지막 확인이 같은 시각이면 한 번만 제안한다. 행동 시간을 0초로 요청해도 마감 전에 보여 주려면 최소 1초를 남겨야 한다. 전달에 15초를 잡았을 때 16초가 남으면 즉시 확인할 수 있고 15초가 남으면 보류한다.

## 범위와 재현

[실행기](../optional/mobile_agent.py)는 기존 패키지 빌더가 메모리에 만든 ZIP에서 네 파일을 꺼내 읽기 전용으로 연결한다. Bubblewrap으로 네트워크와 프로세스를 분리하고 임시 홈, 설정, 작업 공간만 사용한다. [검증 코드](../optional/mobile_agent.cjs)가 `/skill offerwatch plan …`으로 스킬을 명시적으로 골라 안내문과 [입력 규칙](../pilot/offerwatch/references/inputs.md)을 읽은 다음 고정 명령을 실행한다. OpenClaw가 작업 공간에 남긴 항목은 빈 `.openclaw/tmp` 경로의 두 디렉터리뿐이었다. 유효한 반환값은 모두 `armed=false`, `sent=0`이었다.

실제 모델과 게이트웨이 호출은 없었다. 모델이 자발적으로 스킬을 고르는지, 실제로 알림을 예약하거나 사용자에게 제때 보여 주는지는 이 시험으로 알 수 없다. [Android 화면 관찰](mobile-runtime.ko.md)은 별도 실험이다.

기록과 현재 패키지 해시는 OpenClaw 없이 확인할 수 있다.

```sh
python3 -B -m optional.mobile_agent --check
python3 -B -m unittest discover -s tests -p 'test_mobile_agent.py'
```

실제 도구를 다시 실행하려면 위 OpenClaw 버전과 Node.js, Python, Bubblewrap이 설치되고 격리 공간 생성이 허용된 Linux에서 다음 명령을 사용한다. 측정 환경은 Node.js 24.19.0, Python 3.14.4였다. 측정 명령은 기록을 바꾸지 않는다. 패키지가 바뀌어 다시 측정하고 기록을 교체할 때만 `--save`를 사용한다.

```sh
python3 -B -m optional.mobile_agent --measure
```
