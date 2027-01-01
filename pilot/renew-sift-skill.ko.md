# OpenClaw에서 겹친 할인 실측 기록 재생하기

[스킬 ZIP](../docs/downloads/offerwatch-sift-skill.zip) · [기존 실측과 코드 예제](renew-sift.ko.md) · [격리 실행 기록](../results/measured/catch-renew-sift-skill.json)

이 스킬은 두 상품의 할인이 겹칠 때 비서가 어떤 신호에서 가격을 다시 확인했는지 보여 준다. 실제 매장에 관심을 등록하거나 백그라운드 감시를 시작하지 않는다. 측정 당시의 화면 기록을 함께 돌려준다.

## 1. 한 폴더에서 먼저 재생하기

바깥쪽 `offerwatch-sift-skill.zip`만 새 폴더에 푼다. `offerwatch-sift/` 안에 `SKILL.md`와 `OfferWatch-Sift.zip`이 함께 있어야 한다. 안쪽 ZIP은 압축 상태로 유지한다. 그 디렉터리에서 Python 3.12 또는 3.14로 다음 명령을 실행한다.

```sh
python3 -I -B -S OfferWatch-Sift.zip demo both
```

OpenClaw 없이도 실행된다. JSON의 `cases.both.strategies.json`에서 세 번째 신호에 반응해 배송 포함 100,000원을 확인했다. 행사 시작 1,568ms 뒤에 가격 응답이 도착했고, 1,590ms에 OS 접수를 확인했다. 실제 실험 화면의 연속 표시 구간은 1,626~2,804ms였다.

## 2. OpenClaw의 별도 시험 작업공간에서 찾기

사용자가 선택한 별도 시험 작업공간의 `skills/` 아래에 바깥 폴더를 둔다. 구조는 `skills/offerwatch-sift/SKILL.md`와 `skills/offerwatch-sift/OfferWatch-Sift.zip`이다. 다음은 해당 스킬을 명시적으로 선택하는 입력이다.

```text
/skill offerwatch-sift demo
```

스킬 선택은 실행과 별개다. 사용 중인 호스트의 도구 허용 범위에 따라 명령 실행이 제한될 수 있다. 이 자료의 재생에는 모델이나 게이트웨이가 필요하지 않다. 연결된 실제 비서의 대화가 어떤 서비스로 전송되는지는 호스트 설정에 달려 있다.

## 3. 무엇을 검증했나

2027-01-01에 Linux의 일회용 격리 환경에 배포 ZIP을 풀고 OpenClaw 2026.12.12, Node 24.19.0, Python 3.14.4에서 실행했다. 별도 홈과 임시 설정을 사용하고 네트워크 인터페이스는 내부 루프백만 허용했다. 호스트는 설치된 Node 버전에 대한 경고를 표시했다. 이 기록은 온라인 운영 환경에 대한 검증을 포함하지 않는다.

| 검사 | 관찰 |
| --- | --- |
| 사용 가능한 스킬 목록과 프롬프트 | 이름과 설명이 한 번씩 노출됨 |
| 명시적 선택과 Read | 지시문 위치와 허용된 샘플 명령 확인 |
| Exec과 직접 실행 | 줄 끝을 제외한 JSON의 SHA-256 일치 |
| 스킬 비활성화 | 프롬프트에서 사라지고 선택도 차단됨 |
| 안쪽 ZIP 누락 | 프롬프트에는 보였지만 명령 실행은 종료 코드 2로 실패 |

검증 코드가 고정 명령을 직접 Exec 도구에 전달했다. 모델 호출과 실제 게이트웨이 연결은 없었다. 자연어만으로 모델이 스스로 이 스킬을 선택할 확률, 실제 구매나 알림 전송은 여기서 측정하지 않았다.

기본 검산은 OpenClaw가 설치되지 않은 환경에서도 가능하다. 아래 명령은 저장소 최상위에서 실행한다.

```sh
python3 -B -S -m optional.catch_renew_sift_skill
python3 -B -S -m unittest tests.test_catch_renew_sift_skill
```

스킬 ZIP을 다시 만들 때는 첫 명령에 `--write`를 덧붙인다. 해당 버전의 OpenClaw와 Node, Python, bwrap이 설치된 Linux에서만 첫 명령에 `--measure`를 붙여 임시 환경에서 재측정할 수 있다. 새 측정치는 표준 출력에만 쓰며 원래 기록을 덮어쓰지 않는다. 이 경로는 버전에 종속된 OpenClaw 내부 함수를 사용한다.
