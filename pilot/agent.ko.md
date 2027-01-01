# OfferWatch를 내 에이전트로 시험하기

[화면에서 실험을 고르고 스킬 받기](../docs/agent.ko.html)

이미 수신함에 들어간 가격이 화면에 나타나지 않았다면 [저장 이후의 중단 실습](resume.ko.md)으로 이동하세요.

목표는 한 상품의 배송 조건만 바뀌었을 때 9만 원짜리 유효 후보를 한 번 기록하는 것입니다. 이 실습은 인터넷 연결, 계정, 모델, 메시지 권한이 필요 없습니다. 실제 쇼핑몰이나 개인 폴더에 연결하지 마세요.

## 1분 안에 실행 확인하기

위 페이지에서 **스킬 ZIP 받기**를 선택하거나 실습 ZIP에 들어 있는 OfferWatch-Agent.zip을 풉니다. Linux와 Python 3.10 이상에서 `offerwatch` 폴더로 이동합니다. 프로젝트 원본에서는 `pilot/offerwatch`입니다.

```sh
python3 -I -B scripts/watch.py demo
```

`above_limit → candidate → repeat → stopped` 순서에 `total_krw`가 90000이고 `sent`가 0이면 통과입니다. 매장 상품가는 10만 원, 쿠폰은 1만 원입니다. 배송비만 15,000원에서 0원으로 바뀝니다. 이 명령은 임시 폴더를 정리하고 끝납니다.

## 수신 프로그램을 다시 실행하는 1분 실습

처음부터 복구를 시험하려면 이 단락에서 시작합니다. 압축을 푼 `offerwatch` 폴더에서 실행합니다. 기본 감시와 수신함을 사용하는 감시는 등록할 때 구분합니다.

```sh
python3 -I -B scripts/watch.py recovery-demo
```

한도 초과로 바뀐 견적을 보류한 뒤, 다시 한도에 들어온 9만 원 후보를 기록합니다. 저장 응답을 보내기 전에 첫 수신기가 종료됩니다. 새 프로세스로 다시 실행하면 `inserts`가 `[1,0]`입니다. 첫 실행이 한 건을 쓰고 두 번째 실행은 같은 항목을 확인했다는 뜻입니다. `sent`는 0입니다. 화면 알림, 계정 접근, 예약을 하지 않습니다.

직접 단계를 나누려면 아래 블록으로 새 합성 등록을 만듭니다. 가상 등록을 승인한 경우에만 예시 생성을 시작하고 120초 이내에 마칩니다.

```sh
(
  set -eu
  D="$(mktemp -d)/trial"
  python3 -I -B scripts/watch.py sample --dir "$D"
  python3 -I -B scripts/watch.py start --dir "$D" --approved --handoff
  mv "$D/second.json" "$D/cart.json"
  python3 -I -B scripts/watch.py receive --dir "$D" --defer-ack
  python3 -I -B scripts/watch.py status --dir "$D"
  python3 -I -B scripts/watch.py receive --dir "$D"
  python3 -I -B scripts/watch.py check --dir "$D"
  python3 -I -B scripts/watch.py stop --dir "$D"
)
```

| 응답 | 해석 |
|---|---|
| `stored`와 `inserted=true` | 첫 수신기가 비공개 로컬 수신함에 한 건을 기록하고 확인 응답을 생략했습니다. |
| `pending` | 수신 여부가 확정되지 않은 상태입니다. 새로 발송할 권한을 의미하지 않습니다. |
| `accepted`와 `inserted=false` | 새 수신기가 현재 조건과 기존 기록을 확인했습니다. 동일한 항목을 추가하지 않았습니다. |
| `repeat` | 등록 한 건의 수락 처리가 끝났습니다. |
| `stopped` | 이후의 후보 제공이 중단됐습니다. |

수신함 시험은 `inbox.json`에 처음 수락한 가격과 기한, 임의의 로컬 식별자를 한 번 보관합니다. 중지 후에도 과거 기록으로 남습니다. 이 파일로 현재 판매 조건을 판단하거나 만료된 가격을 다시 알리지 마세요. `--defer-ack`는 실습에서만 사용합니다. 운영자가 직접 구현한 수신기와 내장 수신기를 같은 등록에 함께 사용하지 마세요.

## 가상 화면에서 확인하기

[실습 화면](../docs/agent.ko.html)의 두 번째 단락에서 첫 출력 단절, 저장 후 수신 확인 유실, 배송비 상승을 차례로 선택합니다. JSON-LD를 추가한 결과와 수신 방식을 바꾼 결과를 분리해서 보세요. 12쌍의 관측 기록을 내려받고 실습 자료를 푼 폴더에서 아래 명령으로 재채점할 수 있습니다. 기본 비교 파일을 해당 폴더에 놓은 예입니다.

```sh
python3 -B -m pilot.display_cli once-guarded.json
```

A만 성공 0쌍, B만 성공 6쌍, 양쪽 성공 5쌍, 미확정 1쌍을 확인합니다. 응답 유실을 일부러 많이 넣은 실험입니다. 실습 ZIP의 `pilot` 폴더는 채점기입니다. 개별 스킬 ZIP에는 이 채점기가 포함되지 않습니다.

## 에이전트에서 찾을 수 있게 하려면

필요한 시험 환경 한 곳만 선택합니다. 기존 스킬은 덮어쓰지 않습니다. 네 파일을 모두 보관하고 스킬 목록과 실제 데모 출력을 확인합니다. 파일은 `SKILL.md`, `agents/openai.yaml`, `scripts/watch.py`, `references/inputs.md`입니다.

| 시험 환경 | 폴더가 놓일 위치 | 이 프로젝트에서 확인한 범위 |
|---|---|---|
| OpenClaw | 시험 작업 공간의 `skills/offerwatch` | `/skill offerwatch demo` 해석, 내장 읽기와 실행 도구에 명시적으로 요청 |
| Hermes | 별도 시험 프로필의 `skills/offerwatch` | `skills_list`와 `skill_view`로 발견하고 `terminal_tool`에서 명령 실행 |
| Codex | 시험 저장소의 `.agents/skills/offerwatch` | 앱 서버가 루트와 하위 폴더에서 발견함. 데모는 앱 서버 종료 후 별도 실행 |

요청 문구는 “OfferWatch 데모를 실행하고 가상의 실결제액과 발송 수만 알려 줘”로 시작하세요. 모델이 고른 도구 이름은 감시 동의의 근거로 사용할 수 없습니다.

## 직접 등록해 10초 안에 변화를 확인하기

가상 등록에 동의한 경우만 다음 블록을 한 번 실행합니다. `sample`이 파일을 만든 때부터 120초 이내에 마칩니다. 아래 예시의 보조 프로세스는 2초 뒤 가상 견적 한 장을 바꾼 후 종료합니다. 실제 예약 작업은 없습니다.

```sh
(
  set -eu
  D="$(mktemp -d)/trial"
  python3 -I -B scripts/watch.py sample --dir "$D"
  python3 -I -B scripts/watch.py start --dir "$D" --approved
  python3 -I -B scripts/watch.py check --dir "$D"
  (sleep 2 && mv "$D/second.json" "$D/cart.json") &
  updater=$!
  python3 -I -B scripts/watch.py follow --dir "$D" --seconds 10
  wait "$updater"
  python3 -I -B scripts/watch.py check --dir "$D"
  python3 -I -B scripts/watch.py stop --dir "$D"
  python3 -I -B scripts/watch.py check --dir "$D"
)
```

첫 확인은 한도 초과입니다. 두 번째 견적에서는 `candidate`와 90,000원이 나오며 `until`은 그 시각부터 더 이상 유효하지 않다는 뜻입니다. UTC 기준 초 단위입니다. 다시 확인하면 `repeat`, 중지 후에는 `stopped`가 나옵니다. 실습 파일은 임시 폴더에 남습니다.

- `follow`는 1~120초만 실행하며 약 1초마다 로컬 파일을 다시 읽습니다. 멈추라는 요청을 확인하기까지 한 주기가 걸릴 수 있습니다. `timeout`은 이번 실행이 끝났다는 뜻입니다. 등록은 남아 있어 `status`로 확인하고 `stop`으로 중지할 수 있습니다.
- `need_cart`면 현재 상품가와 연결된 새 개인 견적이 필요합니다. `stale`은 기한 경과, `conflict`는 같은 버전에서 내용이 바뀌었거나 이전 버전으로 돌아간 상황입니다. 더 높은 정상 버전으로 갱신하기 전에는 알리지 않습니다.
- `invalid`면 경로와 권한, 금액 합계, 수량, 통화, 파일 형식을 점검합니다. 절대 경로와 본인만 접근할 수 있는 디렉터리(0700)를 사용합니다. 민감한 파일을 대화에 붙이지 않습니다.

## 판매자와 에이전트의 역할

판매자는 기존 `ow-lab/1` 형식의 공개 목록을 제공합니다. 판매자에게는 개인 예산이나 사용자의 관심 목록을 보내지 않습니다. 에이전트 운영자는 신뢰할 수 있는 별도 경로에서 확보한 1개 상품의 세금 포함 실결제 견적을 같은 상품과 구매자에 연결합니다. 두 자료는 별도로 갱신합니다. 이 ZIP에는 원격 수집기, 서명 확인, 개인 계정 로그인 기능이 없습니다.

입력 계약은 ZIP 안의 `references/inputs.md`에 있습니다. 감시 한 건마다 별도 비공개 디렉터리를 사용합니다. 공개 목록, 개인 견적, 등록 요청과 내부 상태는 서로 덮어쓰지 않습니다. 시작 후 요청 파일을 수정해도 동의는 바뀌지 않습니다. 중지 후 새 동의를 받으면 새 디렉터리를 씁니다.

이 실습은 사람에게 도착한 알림을 증명하지 않습니다. 시험 기기가 승인되면 먼저 [가상 화면 판독](../docs/frames.ko.html)으로 관찰 방법을 맞추고 실제 실험은 별도 장부에 기록하세요.
