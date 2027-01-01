# OpenClaw에서 OfferWatch 신호를 놓치는 조건

같은 기기에서 1초마다 조회하면 최신 상태가 그 사이 여러 번 바뀔 때 중간 신호를 놓친다. 설치된 OpenClaw 2026.12.12의 격리 세션 3개로 비교했다. 고유 신호 240개 중 1초 조회는 24개, 별도 MCP 구독 후 세션에서 재조회하는 방식은 147개, 파일 감시 후 재조회하는 방식은 240개를 읽었다. 이 조건에서 파일 감시는 1초 조회보다 **10배 많은 상태**를 관찰했다. 각 상태는 설명과 상품 ID가 없는 일시적인 신호다. 여기서는 개인별 알림 도달률이나 사용자의 반응을 측정하지 않았다.

## 언제 차이가 났나

| 세션이 리소스를 읽는 계기 | 250ms 간격 | 50ms 간격 | 전체 | 관찰된 건의 지연 p95 | 기동·데모 포함 읽기 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1초 간격 | 12/48 | 12/192 | 24/240 | 193ms | 36회 |
| 별도 MCP 구독 프로세스의 갱신 통지 | 48/48 | 99/192 | 147/240 | 75ms | 156회 |
| 로컬 폴더의 파일 변경과 5초 안전 조회 | 48/48 | 192/192 | 240/240 | 5ms | 255회 |

- 동일한 Compact 실행 ZIP의 `pulse`로, 독립된 Python 프로세스가 매회 250ms 간격 16건, 이어서 50ms 간격 64건을 보냈다. 이 간격은 각 기록 후 대기 시간이다. 3회 모두 한 디렉터리를 세 경로가 동시에 관찰했고 세션과 리소스가 같았다. 각 상태의 유효 시간은 약 2초다. 마지막 기록 후에도 1.3초 이상 지켜봤다.
- `candidate`, `submitted`, `unconfirmed`를 순환했다. 식별 기준은 상태와 발행·만료 시각 세 값이 모두 같고, 호스트 콜백이 만료 전에 실행된 최초 한 번이다. 발행 시각은 임시 파일을 쓰기 직전의 기기 시계다. 지연은 콜백 시각과의 차이며, 수신한 건만 정렬해 p95를 계산했다. 누락은 분모에 남겼다. 먼저 수행한 별도 `signal-demo`와 그 파일 재기록은 이 분모에서 제외했다.
- 읽기 횟수에는 경로마다 시작 시 1회와 데모·재조회·중복이 포함된다. 별도 프로세스의 파일 확인, 직접 수행한 안전성 검사, 카탈로그 조회는 제외했다. 파일 감시의 리소스 읽기는 1초 조회의 약 7.1배였다. 전력이나 CPU 사용량은 측정하지 않았다.
- 이 ZIP의 [stdio 구현](../tools/offerwatch_catch_origin_mcp.py)은 구독자가 있을 때 약 100ms마다 변경을 확인한다. [상태 저장 방식](../tools/offerwatch_renew_bulletin_host.py)은 파일 하나를 덮어쓴다. 250ms 간격에서는 두 기상 방식이 같은 수를 읽었다. 50ms 간격에서는 다음 확인 전에 상태가 바뀔 수 있었다. 이 결과는 구독 규격 전반이나 일반 매장의 알림 빈도에 적용할 수 없다. 실험 순서가 고정됐고 조회 위상이 동기화될 수 있다. 세 번의 반복은 독립 사용자 240명의 표본과 다르다.

### 재실행과 실패 사례

고정 기록을 만든 뒤 같은 3회를 별도로 재실행했다. 240개 중 폴링 25개, MCP 구독 147개, 파일 감시 240개로 파일 감시와 1초 조회의 차이는 9.6배였다. 반복 시 정확한 배수는 달라진다. 별도 재실행은 추가 점검이며 위 표는 원본 시각과 읽기 기록을 보존한 최초 3회의 집계다.

또 다른 로컬 단위 시험에서 구독자가 한 번도 상태를 확인하지 못하는 사이 합성 상태 64개를 연속으로 기록했다. 구독자에게 돌아온 갱신은 마지막 한 건이었다. 상품이 달라도 상태·발행 시각·만료 시각이 같으면 추가 갱신이 없었다. 파일 감시도 이미 덮어쓴 상품을 복구할 수 없다. 판매자에게 보여줄 지표에는 개별 상품별 검증 이력을 따로 확보해야 한다.

## 기동과 재시작에서 확인한 것

1. CLI의 `config` 출력 원문을 OpenClaw 내부 세션 생성 함수의 `cfg`에 넣었을 때 서버는 0개였다. 아래 매핑을 적용하면 서버 1개, 리소스 1개, 도구 0개였다. 이번 런타임에서 세션 객체가 노출한 메서드에는 `readResource`가 있었고 직접 구독 메서드는 없었다. 별도 구독 실험은 같은 ZIP에서 두 번째 `serve`를 실행해 MCP `2025-11-25`의 `resources/subscribe`를 사용했다. 통지 본문에는 리소스 URI만 있었다.
2. 모듈을 불러온 후 세션 생성부터 카탈로그 수신까지 608·495·478ms가 걸렸다. 이전 세션을 종료하고 별도 Node 프로세스를 실행해 첫 상태를 읽기까지는 2,632·1,402·2,755ms가 걸렸다. 두 측정의 시작점이 다르다. 2초 데모는 호스트 준비 후에 실행해야 한다.
3. 새 프로세스는 15초 동안 살아 있는 동일한 `submitted` 신호를 **3회 모두 다시 읽었다**. 같은 리더에서 데모 파일을 다시 써도 콜백은 한 번이었다. 중복 억제 기록은 메모리에만 있다. 프로세스 경계를 넘는 중복 방지와 누락 복구에는 별도의 영속 이력이 필요하다. 이 신호로 사용자에게 재발송하거나 결제를 승인하지 않는다.
4. 데모 만료 후 공개 리소스를 직접 읽었을 때 세 번 모두 `quiet`였다. 추가 필드, 0644 권한, 미래 발행, 만료 시각 도달, 15초 초과 수명, 알 수 없는 상태를 하나씩 넣은 18회에도 본문은 `{"state":"quiet"}`였다. 정상 신호의 리소스 본문은 세 필드만 허용했고 합성 상품 식별자가 통과하지 않았다. 만료 후에도 기기 파일에는 마지막 상태가 남는다. 시각·상태 자체가 활동을 드러낼 수 있다.
5. 단일 Linux 기기의 임시 파일시스템에서 진행했다. 파일 이벤트가 합쳐지거나 프로세스가 멈추는 경우, 느린 호스트, 네트워크 파일시스템, 여러 판매자, 동시에 등록한 다른 비서는 검증하지 않았다. 한 번의 빠른 기상만으로 모든 할인을 복구할 수 없다. 상용 적용 전에 실제 고객 환경에서 누락·오경보·중복·배터리 비용을 함께 비교해야 한다.

## 같은 기기에서 직접 확인하기

저장소 루트에서 첫 명령은 기존 기록과 소스 지문, 각 시각·중복·집계를 오프라인으로 검산한다. 두 번째 명령은 로컬 의존성이 있는 Linux에서 새로 3회 측정하고 기존 기록을 유지한다. 측정은 bwrap으로 네트워크·프로세스·IPC를 분리하고 임시 홈·전용 설정을 만든다. 읽기 전용으로 설치된 Node 24.19.0, OpenClaw 2026.12.12와 Python 3.14.4를 사용했다. 개인 설정, 실사용 게이트웨이, 판매자 서버, 모델과 알림 채널을 쓰지 않는다.

```sh
python3 -B -S -m optional.catch_renew_launch_host
python3 -B -S -m optional.catch_renew_launch_host --replay
python3 -B -S -m unittest discover -s tests -p test_catch_renew_launch_host.py
```

### Launchpad 교차 확인

최초 시험용 Launchpad ZIP(`6eccb24ca1d02c9fda620a68d84c210bc8637ea83acfc9861bf6d2cd19380aae`)과 Compact의 공통 Python 파일 15개가 바이트 단위로 일치했다. 해당 Launchpad ZIP을 같은 격리 경로에 연결해 추가로 한 회 실행했다. 80개 중 폴링 8개, 별도 구독 49개, 파일 감시 80개를 읽었다. 재시작 시 유효한 신호를 한 번 더 읽었다. 위 표에는 이 회차도 합산하지 않았다.

아래 명령은 현재 Launchpad ZIP을 대조한다. 경로는 내려받은 ZIP 위치에 맞춘다. 사용 안내서가 수정되면 전체 파일 지문은 바뀔 수 있다. 공통 모듈은 측정한 Compact와, 추가 실행 파일은 저장소의 빌드와 대조한다. `--replay`는 한 차례 실험까지 수행한다. 격리 환경 안에서는 비교 조건을 일정하게 유지하도록 두 버전 모두 같은 파일명으로 마운트한다.

```sh
python3 -B -S -m optional.catch_renew_launch_host_zip artifacts/OfferWatch-Launchpad.zip
python3 -B -S -m optional.catch_renew_launch_host_zip artifacts/OfferWatch-Launchpad.zip --replay
```

### 호스트 개발자용 기동 순서

호스트를 만드는 개발자는 별도 임시 디렉터리에서 CLI의 설정 출력을 읽을 수 있다. 설정에는 기기의 절대 경로가 담긴다. 공유하거나 기존 개인 설정을 덮어쓰지 않는다.

```sh
KIT="$PWD/artifacts/OfferWatch-Launchpad.zip"
TEMP_HOST=$(mktemp -d)
python3 -I -B -S "$KIT" config "$TEMP_HOST/events"
```

생성한 JSON을 `config` 변수로 읽고, [실험 코드](../optional/catch_renew_launch_host.cjs)처럼 전용 세션을 시작한다. 이것은 OpenClaw의 내부 런타임 인수다. 사용자의 게이트웨이 설정을 수정할 필요가 없다.

```js
const cfg = { mcp: { servers: config.mcpServers } };
const server = "offerwatch-bulletin";
const uri = "offerwatch://local/board";
await runtime.getCatalog();
await runtime.readResource(server, uri);
```

호스트가 준비된 뒤 같은 셸에서 합성 신호를 넣는다. 2초 안에 다시 읽으면 `candidate`, 기한 후에는 `quiet`를 기대한다.

```sh
python3 -I -B -S "$KIT" signal-demo "$TEMP_HOST/events"
```

[폴더 감시 도우미](../optional/catch_renew_launch_host_watch.cjs)는 실험용으로만 둔다. 디렉터리 감시를 먼저 설정하고 한 번 읽은 뒤, 파일이 교체되거나 안전 조회 시점이 되면 같은 리소스를 읽는다. 읽기는 순차 처리하고 파일 본문은 직접 사용하지 않는다. `close()`로 정리한다. 키트에 자동 등록되지 않는다. 판매자의 실제 상품을 등록하거나 외부 발송을 실행하는 단계는 이 시험에 없다.

이미 생성한 전용 세션에서 시험할 때는 위의 `signal-demo` 실행 전에 아래 감시를 시작한다. `folder`는 CLI가 생성한 동일 디렉터리의 절대 경로다. 콜백에서는 상태 수만 집계한다.

```js
const { listen } = require("./optional/catch_renew_launch_host_watch.cjs");
let observed = 0;
const watcher = listen(runtime, folder, () => { observed += 1; });
await watcher.ready;
// 15초 안에 셸에서 signal-demo를 한 번 실행한다.
await new Promise(resolve => setTimeout(resolve, 15000));
watcher.close();
console.log({ observed, reads: watcher.stats.reads, failures: watcher.stats.failures });
```

## 근거

[비교 계획](catch-renew-launch-host-plan.ko.md) · [측정 기록](../results/measured/catch-renew-launch-host.json) · [검산 코드](../optional/catch_renew_launch_host.py) · [오류 입력 시험](../tests/test_catch_renew_launch_host.py)
