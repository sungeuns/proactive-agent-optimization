# OpenClaw에서 OfferWatch를 찾고 실행할 수 있을까

**OpenClaw 2026.12.12가 워크스페이스 스킬을 발견했습니다.** 실험 코드가 OpenClaw 내장 실행 도구로 데모를 호출했을 때와 Python으로 직접 실행했을 때 모두 90,000원 후보가 한 번 나왔습니다. 발송은 0건입니다. 반면 실행 파일을 뺀 사본도 프롬프트 목록에는 표시됐습니다. 배포 점검에는 목록 확인과 함께 데모 실행을 포함하는 편이 좋습니다.

[실험 결과](../results/skill-openclaw.json) · [스킬 안내](../pilot/offerwatch/SKILL.md) · [격리 실행](../optional/skill_openclaw.py) · [호스트 호출 코드](../optional/skill_openclaw.cjs)

## 어디까지 확인했나

| 단계 | 확인한 결과 |
|---|---|
| 작업 공간 등록 | 임시 작업 공간의 `skills/offerwatch` 아래에 안내, Python 스크립트, 입력 안내, 에이전트 메타데이터 네 파일을 읽기 전용으로 연결했습니다. |
| 발견 | `openclaw skills info offerwatch --json`과 `openclaw skills list --eligible --json`에 같은 이름과 설명으로 한 번 표시됐습니다. 출처는 `openclaw-workspace`입니다. |
| 프롬프트 | 설치된 로더가 이름, 설명, `SKILL.md` 위치를 스킬 목록에 넣었습니다. |
| 명시적 선택 | OpenClaw의 명령 해석 함수가 `/skill offerwatch demo`에서 스킬 하나를 골라 안내 문서를 읽으라는 지침을 생성했습니다. 이 단계에서 Python이 자동 실행되지는 않았습니다. |
| 지침 읽기 | 실험 코드가 선택된 경로를 OpenClaw 내장 읽기 도구에 전달해 `SKILL.md`와 `references/inputs.md`를 읽고 데모 명령과 스크립트 위치를 확인했습니다. |
| 직접 실행과 내장 실행 | 스킬 폴더에서 고정된 `python3 -I -B scripts/watch.py demo` 명령을 직접 실행하고, 별도로 OpenClaw의 실제 `exec` 도구에 전달했습니다. 두 결과 모두 종료 코드 0이며 JSON이 일치했습니다. |

두 실행에서 한도 초과(`above_limit`), 새 후보(`candidate`), 반복 확인(`repeat`), 중지 후 확인(`stopped`) 순으로 나왔습니다. 테스트 코드가 호출할 명령을 미리 정했습니다. 모델 호출, 실제 Gateway, 메시지 발송, 상시 감시는 사용하지 않았습니다. 자연어로 요청했을 때 모델이 이 스킬을 골라 실행하는 비율은 측정하지 않았습니다.

공식 문서에는 [워크스페이스 스킬과 명령 전달 설정](https://docs.openclaw.ai/tools/skills), [CLI의 목록과 정보 조회](https://docs.openclaw.ai/cli/skills), [명시적 스킬 선택](https://docs.openclaw.ai/tools/slash-commands), [실행 도구의 작업 폴더](https://docs.openclaw.ai/tools/exec)가 설명돼 있습니다. 이번 검사는 설치된 버전의 내부 함수도 직접 사용했습니다. 다른 버전에서는 해당 함수의 파일명과 내보내기 이름이 바뀔 수 있습니다.

## 실패 대조군

- 별도 임시 작업 공간에 같은 `SKILL.md`만 복사했습니다. 프롬프트에는 여전히 스킬이 나타났지만 데모의 Python 실행은 스크립트를 찾지 못해 종료 코드 2로 끝났습니다.
- 전체 파일을 유지하고 실험용 설정에서 이 스킬을 비활성화했습니다. 프롬프트에서 사라졌고 명시적 선택도 차단됐습니다.

## 재현

```sh
python3 -B -m optional.skill_openclaw --check
python3 -B -m unittest discover -s tests -p 'test_skill_openclaw.py'
python3 -B -m optional.skill_openclaw --measure
```

첫 두 명령은 Python 표준 라이브러리로 저장 결과와 배포 파일 구성을 검사합니다. 세 번째 명령은 설치된 OpenClaw 2026.12.12, Node.js, Linux의 Bubblewrap과 시스템 Python을 사용합니다. 저장 결과를 교체하려면 `--measure`를 `--save`로 바꿉니다.

Bubblewrap으로 네트워크, 프로세스, IPC를 분리했습니다. 환경 변수를 비우고 임시 홈, 설정, 상태 저장소를 만들었습니다. 사용자 홈이나 기존 계정 설정을 연결하지 않았습니다. 호스트 측 도구에는 빈 저장 환경을 전달했습니다. 시스템 도구와 설치 패키지는 읽기 전용입니다. 측정 환경은 Node.js 24.19.0과 Python 3.14.4였습니다. OpenClaw가 Node 버전에 관한 경고를 출력했고, 외부 통신은 차단된 상태였습니다.
