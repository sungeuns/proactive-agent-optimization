# Hermes가 OfferWatch를 찾고 실행할 수 있을까

[스킬 실험 전체 보기](skill.ko.md) · [스킬](../pilot/offerwatch/SKILL.md) · [격리 실행 코드](../optional/skill_hermes.py) · [관측값](../results/skill-hermes.json) · [검증 테스트](../tests/test_skill_hermes.py)

설치된 Hermes 코드로 **스킬 발견, 본문과 연결 파일 읽기, 지정한 데모의 실행**을 확인했다. 시험 코드가 스킬을 지정하고 도구를 호출했다. 모델의 자율 선택이나 사용자의 자발적인 설치를 측정하지 않았다.

## 짧은 목록에 남은 한국어

이번 설치본의 빈 프로필에서 `skills_list`는 전체 설명을 반환했다. `agent.prompt_builder.build_skills_system_prompt`가 만든 스킬 목록에는 60자 한도가 적용됐다. 동일한 패키지의 설명만 바꿔 두 프로필에서 해당 항목을 확인했다.

| 설명 배치 | Hermes가 만든 요약 설명 |
|---|---|
| 한국어를 뒤에 둔 이전 문안 | Check or stop an approved local OfferWatch price watch... |
| 한국어를 앞에 둔 현재 문안 | OfferWatch 가격 알림. Check, stop or demo a local price... |

현재 문안은 요약 목록에 ‘가격 알림’과 ‘demo’가 함께 남는다. [별도 로컬 모델의 선택 실험](skill-selection.ko.md)에서는 두 문안 모두 한국어 요청 24회 중 16회에 올바른 선택을 했다. Hermes의 자율 실행 결과로 해석할 수 없다.

## 실행 순서와 결과

1. 일회용 프로필의 `skills_list`에 항목이 없었고 `skill_view("offerwatch")`도 실패했다.
2. 생성한 프로필의 스킬 폴더에 프로젝트 파일 네 개를 복사했다. 목록에 `offerwatch` 한 개가 나타났다. `skill_view`가 반환한 이름, 설명, 본문이 원본과 일치했고 준비 상태는 `available`이었다.
3. 연결 파일 목록에 있던 [실행 스크립트](../pilot/offerwatch/scripts/watch.py)와 [입력 안내](../pilot/offerwatch/references/inputs.md)를 같은 도구로 각각 열어 내용이 원본과 일치하는지 확인했다.
4. `skill_view`가 알려 준 디렉터리에서 Hermes의 `terminal_tool`에 고정 명령 `python3 -I -B scripts/watch.py demo`를 전달했다. 종료 코드는 0이었다. 합성 결제액이 한도를 넘은 뒤 새 견적에서 90,000원 후보가 한 번 나오고, 재확인과 중지 후에는 각각 `repeat`, `stopped`를 반환했다. 데모가 보고한 발송 수는 0건이다.
5. 패키지를 프로필의 검색 경로 밖으로 옮기자 목록이 다시 비었고 이름으로도 열리지 않았다.

## 재현 범위

Hermes 설치본의 커밋 `3158e0779add50282a6fa69e16e4eb2a26a9a623`에서 실행에 사용할 소스와 설치된 Python 환경을 읽었다. Bubblewrap에서 네트워크와 프로세스 공간을 분리하고 환경 변수를 비운 뒤 임시 홈과 프로필만 지정했다. 기존 프로필, 계정, 자격 증명, 실제 고객 자료는 사용하지 않았다. 번들 스킬과 다른 사용자 스킬도 불러오지 않아 경쟁 항목이 많은 목록에서의 동작은 알 수 없다.

다음 검사는 Python 표준 라이브러리만 사용한다. 현재 패키지의 파일 구성과 설명, 데모 명령, 저장한 비교 결과와 합성 출력값을 확인한다. 본문과 연결 파일 전체의 일치는 격리 실행 시점에 비교했다.

```sh
python3 -B -m optional.skill_hermes --check
python3 -B -m unittest discover -s tests -p test_skill_hermes.py
```

동일한 설치 이력과 Python 3.14 환경, Git, Bubblewrap이 있고 격리 공간을 만들 수 있는 Linux에서는 `python3 -B -m optional.skill_hermes --measure`로 도구를 다시 실행한다. `--save`는 검증을 통과한 결과만 저장한다.
