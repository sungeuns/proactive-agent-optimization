# OpenClaw 재시작 뒤 예약 시각과 실제 실행 구분하기

사용자가 조회를 허용한 비서라면 **다시 켜질 때 한 번 확인하고, 앞으로 남은 예약도 복원됐는지 확인**하는 편이 좋다. 아직 시각이 오지 않은 예약과 이미 지나간 예약은 다르게 처리될 수 있다. 할인 종료까지 수십 초만 남았다면 재개 직후 확인하는 작업이 특히 중요하다.

## 설치본의 예약 복원 실험

[이전 재시작 실험](clock-jobs.ko.md)의 OpenClaw 2026.12.12 내부 `CronService`와 `GatewayScheduler`를 [격리 실행 환경](../optional/catch_finish_host.py)에 불러왔다. 네트워크 인터페이스는 루프백 하나였고, 임시 홈과 처음에는 존재하지 않는 `/tmp/state`를 사용했다. 개인 설정, 기존 예약, 운영 게이트웨이와 모델은 사용하지 않았다.

1. 첫 Node 프로세스에서 예약 서비스 시작 후 8500ms 뒤에 한 번 실행할 작업을 추가했다. `schedule.kind`는 `at`, `sessionTarget`은 `isolated`, `deleteAfterRun`은 참이었다. 등록 확인 시 8435ms가 남았다. 콜백 없이 서비스를 정지하고 프로세스를 종료했다.
2. 같은 격리 공간의 새 Node 프로세스에서 서비스를 시작했다. 예약까지 5408ms가 남은 시점에 활성화 여부, 예약한 원시 시각과 스케줄러가 계산한 다음 실행 시각을 모두 확인했다. 두 시각은 첫 프로세스가 지정한 UTC 밀리초 값 `1798562450958`과 같았다.
3. 로컬 콜백 진입 시각은 `1798562450980`이었다. 예정 시각보다 **22ms 뒤** 한 번 호출됐다. 콜백 호출을 관찰하고 서비스가 유휴 상태가 될 때까지 기다린 뒤 비활성 예약까지 포함한 목록이 비어 있음을 확인했다.

실험 중 `OPENCLAW_STATE_DIR=/tmp/state`와 `storePath=/tmp/state/cron/jobs.json`을 사용했다. 종료 직전 임시 저장소에서 `state/openclaw.sqlite`가 확인됐다. `jobs.json` 파일의 유무로 복원 여부를 추측하는 대신 서비스의 실제 예약 목록을 조회했다. 데이터베이스 내용은 직접 읽거나 수정하지 않았다. 임시 저장소는 격리 환경과 함께 폐기했다.

이 수치는 한 번의 연결 확인 결과다. 프로세스 안에서 주입한 `runIsolatedAgentJob`이 고정된 작업 ID와 메시지를 확인하고 진입 시각만 기록했다. 판매자 가격 조회나 화면 표시 지연을 포함하지 않는다. [MCP 본문을 실제로 읽은 실험](catch-renew-openclaw.ko.md)은 따로 진행했다.

## 통합 시험에서 확인할 값

[설치본을 사용하는 코드](../optional/clock_jobs.cjs)와 [일회성 예약 예제](../optional/wake_service.cjs)에서 내부 모듈 이름과 초기화 인자를 볼 수 있다. 설치 버전이 달라지면 내부 모듈 경로나 동작도 달라질 수 있다. 다음 코드는 두 프로세스에서 각각 `start()`를 마친 후, 예정 시각 전인 경우에만 쓰는 검사다. `dueMs`는 처음 등록할 때 별도로 기록한 시각이다.

```js
const jobs = await cron.list({ includeDisabled: true });
const pending = jobs.find((job) => job.id === jobId);
assert.ok(pending?.enabled);
assert.equal(Date.parse(pending.schedule.at), dueMs);
assert.equal(pending.state.nextRunAtMs, dueMs);
assert.ok(Date.now() < dueMs);
```

콜백 시작, 공개 가격표 응답, 최종 유효성 판단, 화면 표시 시각은 각각 기록한다. `waitForIdle()`은 미래 예약이 실행되었다는 증거로 쓸 수 없다. 콜백 진입을 별도로 확인하고 정리할 때는 `cron.stop()`, `await cron.waitForIdle()`, `await scheduler.stop()` 순서로 종료한다. 재시작할 때 콜백 함수는 새 프로세스에서 다시 연결한다.

## 공식 문서와 실험의 경계

- [OpenClaw 실행과 복구 안내](https://docs.openclaw.ai/automation/cron-jobs/how-it-works)에 따르면 일반 운용에서는 게이트웨이가 동작해야 예약이 실행된다. 예약과 이력은 재시작 뒤에도 남고 일회성 작업은 기본적으로 성공 후 삭제된다. 전달 전에 중단된 작업을 다시 실행하면서 같은 동작을 반복할 수도 있다. 비서는 실제 표시가 확인된 상품과 행사를 별도로 기록해 중복을 막아야 한다.
- [예약 일정 안내](https://docs.openclaw.ai/automation/cron-jobs/schedules)는 기동 시 이미 기한이 지난 에이전트 실행과 기본 세션 이벤트에 약 2분의 대기가 생길 수 있다고 설명한다. 이번 22ms 측정은 기한 전에 재기동이 끝난 경우다. 급한 할인은 사용자 동의와 남은 시간부터 재확인한다.
- [실행 유형 안내](https://docs.openclaw.ai/automation/cron-jobs/payloads)의 일반 `agentTurn`은 모델을 사용한다. 이번에는 해당 실행기를 실험용 JS 콜백으로 교체해 모델 호출을 생략했다. `delivery.mode=none`은 전달 설정이다. 모델을 쓰지 않는 정식 명령 작업은 호스트에서 별도 프로세스를 실행하며 관리자 권한과 실행 범위 검토가 필요하다. 이번에 그 경로는 시험하지 않았다.
