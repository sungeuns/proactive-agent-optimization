# 재시작 후에도 가격 이력 변경 감지하기

판매자가 공개한 과거 정상가 한 줄이 바뀌면 비서가 같은 할인을 새 행사로 판단할 수 있다. 이 선택형 파일럿은 로컬 MCP 서버가 마지막으로 받아들인 CSV의 **처음부터 끝까지 모든 바이트**를 다음 실행에서도 대조한다. 공개 응답과 주소는 기존 가격 조회 서버와 같다.

## 임시 파일로 재현하기

저장소 루트에서 아래 명령을 실행한다. 로컬 POSIX 파일시스템과 표준 라이브러리의 SQLite가 필요하다. 처음 두 번의 관측을 확인한 판매자가 한 번만 초기화한다.

```sh
case_home="$(mktemp -d /tmp/offerwatch.XXXXXXXX)"
case_home="$(cd "$case_home" && pwd -P)"
mkdir -m 700 "$case_home/private"
csv="$case_home/public.csv"
ledger="$case_home/private/ledger.sqlite"
head -n 9 examples/renew-calendar/shift.csv > "$csv"
python3 -B -m tools.offerwatch_renew_checkpoint init Demo "$csv" "$ledger"
```

다음은 판매자가 새 관측을 추가하고, 서버 종료 뒤 실수로 이전 버전을 배포하는 실험이다. 표준입력을 닫아 서버가 시작 검사를 마치면 종료되도록 했다. 첫 실행과 복구 후 실행은 성공하고, 가운데 실행만 표준오류에 `hold`를 출력하고 종료 코드 2를 돌려준다.

```sh
cp examples/renew-calendar/shift.csv "$case_home/next"
mv "$case_home/next" "$csv"
python3 -B -m tools.offerwatch_renew_checkpoint mcp Demo "$csv" "$ledger" </dev/null
head -n 9 examples/renew-calendar/shift.csv > "$case_home/next"
mv "$case_home/next" "$csv"
python3 -B -m tools.offerwatch_renew_checkpoint mcp Demo "$csv" "$ledger" </dev/null
cp examples/renew-calendar/shift.csv "$case_home/next"
mv "$case_home/next" "$csv"
python3 -B -m tools.offerwatch_renew_checkpoint mcp Demo "$csv" "$ledger" </dev/null
```

## 호스트에 연결하기

- 실제 운영에서는 재시작 후에도 유지되는 전용 경로를 쓴다. 운영자가 직접 관리하는 절대 경로를 사용하고 심볼릭 링크와 하드 링크는 피한다. 판매자별로 다른 상점 코드와 전용 원장을 쓰고 원장 디렉터리는 소유자 권한 `0700`, 원장 파일은 `0600`을 유지한다. 원장과 SQLite 보조 파일은 공개 폴더에서 분리한다.
- 검토한 원본에 대해 위의 `init`을 한 번 실행한다. 이후 MCP 호스트가 저장소 루트에서 `python3 -B -m tools.offerwatch_renew_checkpoint mcp STORE /abs/public.csv /abs/private/ledger.sqlite`를 표준입출력으로 시작한다. Python에서는 `initialize(csv_path, state_path, store)`를 최초 한 번 호출하고 매번 `Session(csv_path, state_path, store)`을 생성한다.
- 비서는 연결할 때마다 `offerwatch://local/regular-prices`를 읽고 갱신 신호가 오면 다시 읽는다. 서버 시작, 명시적 읽기, 구독 갱신 검사에서 유효한 새 가격판을 확인하면 응답 전에 SQLite 트랜잭션으로 상점 코드, CSV 경로, 파일 길이, SHA-256 요약을 저장한다. 이 기록은 서버가 확인한 이력이다. 고객이 알림을 수신했는지는 별도로 확인해야 한다.
- CSV는 기존 머리글과 줄바꿈까지 그대로 두고 같은 전체 상품의 더 늦은 관측을 붙인 뒤 원자적으로 교체한다. 검증 실패 시 새 응답과 갱신 신호를 보류한다. 실행 중 읽기 오류가 나면 비서도 해당 가격에 따른 행동을 보류한다. 마지막으로 확인한 원본을 정확히 복구하고 완전한 관측을 덧붙여 다시 읽을 수 있다.
- 원장 손상이나 유실 시 자동 초기화하지 않는다. 기존 원장을 덮어쓰지 않고 중단해 신뢰 가능한 최신 백업을 확인한다. 복구할 수 없거나 가격표 한도에 도달하면 운영자가 새 기준 이력을 검토하고 별도 원장으로 시작한다. 이때 이전 이력과의 연속성 보장은 끝난다.

이 검사는 신뢰하는 운영자와 로컬 디스크를 전제로 한다. 원장과 CSV가 함께 과거 시점으로 복원된 경우, 서버가 한 번도 관측하지 못한 변경, 상점의 진위와 가격의 정확성, 최신성은 판별할 수 없다. 개인 관심사와 계정 정보는 입력에 넣지 않는다.

회귀 검사는 `python3 -B -m unittest tests.test_catch_renew_checkpoint`로 실행한다.
