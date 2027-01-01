# Node-RED에서 중단된 할인 확인을 한 번만 복구하기

[실험 결과](../research/still-host.ko.md) · [기동 흐름](../optional/dispatch_host/flow.json) · [SQLite 수신기](../optional/still_host/receiver.cjs) · [시험 실행기](../optional/still_host/run.cjs)

사용자별 카트를 한 번 확인한 뒤 로컬 수신함에 기록하기 전에 프로세스가 멈춘 경우를 다룬다. 이 실습은 모의 상품과 임시 저장소만 사용한다. 실제 매장이나 사용 중인 Node-RED 설정에 연결하지 않는다.

## 저장한 기록 확인

프로젝트 최상위에서 Python으로 원본 기록을 검산한다. Node.js 24 이상이 있으면 두 번째 명령이 메모리 DB에서 오류와 재시도도 재현한다.

```sh
python3 -B -m optional.still_host
python3 -B -m unittest discover -s tests -p 'test_still_host.py'
```

각 행의 세 묶음이 원문 전체 일치, 단가와 상한 일치, 마지막 변경 판 확인 결과다. 묶음 안은 순서대로 보이는 수, 현재 금액 오류 수, 지금 금액은 같지만 도중에 바뀐 수다. 예를 들어 `oneWon`의 `48/16/0`은 총 48개가 보였고 그중 16개는 잘못된 총액이었다는 뜻이다.

새 실습은 Linux, Bubblewrap, Node.js 24, Node-RED 5.0.12가 이미 설치된 환경에서 진행한다. 경로에는 별도 실습용 Node-RED 패키지를 포함한 `node_modules` 상위 폴더 자체를 넣는다. 임시 파일시스템에서 실행하고 기존 측정 파일은 보존한다. 재시작이 느려 원래 15초 시한을 지키지 못하면 검산에 실패한다.

```sh
python3 -B -m optional.still_host --measure /path/to/node_modules
```

## 기존 자동화에 적용할 순서

1. **발행 범위를 고정한다.** 같은 행사, 상품 순서, 단품, 배송지와 비회원 배송 규칙을 유지한다. [발행 예](../optional/still_host/publish.cjs)는 판매자가 관측한 모든 저장을 `Stamp.next`에 차례대로 넣는다. 공개 파일에는 행사 난수, 관측 완전성, 기존 500원 상한 공지, 상품 순서에 맞춘 마지막 변경 판 배열만 넣는다. 이 파일은 기존 Rung 수신기를 실험하기 위한 형식이다. [Still 도구](../tools/still.cjs)의 단품 단위 발행과 같은 원리를 쓰지만 파일 형식은 다르다.
2. **확인 전에 연결한다.** [원래 스키마](../optional/dispatch_host.py)의 `DDL`에 [추가 스키마](../optional/still_host.py)의 `DDL`을 적용한다. `edition` 한 행에 최초 승인된 행사 난수와 원문을 고정한다. 카트 결과와 대기 지문을 함께 기록할 때 트리거가 등록별 승인과 체크포인트도 묶는다. 이전 확인 시점에 이 정보가 없었다면 뒤늦게 만들어 붙이지 않는다. 기존 등록의 권한을 철회한 뒤 같은 키를 재사용하지 않는다.
3. **매장에서 현재 상태를 별도로 확인한다.** 신뢰하는 최신 판 번호를 `authority`에 둔다. 복구 파일에서 읽은 번호를 이 칸에 다시 쓰면 누락된 새 판을 알아낼 수 없다. 실습에서는 시나리오별로 이 값을 미리 정했다. 원본 인증이나 완전성 확인을 구현하지 않은 운영 환경에서는 이전 알림을 보류한다.
4. **한 작성자만 복구한다.** 승인과 저장소를 관리하는 로컬 호스트가 아래처럼 공개 원문을 전달한다. 이 예제에서 `db`는 한 행사 전용 SQLite 연결이다. `visible`은 내부에서 수신함을 걸러 읽는 키이므로 판매자나 공유 메시지에 넘기지 않는다. 비교 시험용 `controlForLab`은 자동화에 사용하지 않는다.

```js
const { recover } = require("./optional/still_host/receiver.cjs");
function refreshLocalInbox(db, authenticatedText, replaceVisible) {
  // Drop the previous view even if the new source is missing or malformed.
  replaceVisible([]);
  if (typeof authenticatedText !== "string") return;
  const checked = recover(db, authenticatedText);
  if (checked.ok) replaceVisible(checked.visible);
}
```

5. **열 때마다 다시 대조한다.** 현재 판, 승인, 시한, 실제 판별 범위 중 하나라도 확정하지 못하면 숨긴다. 새 공지로 원래 카트 시한을 연장하지 않는다. 사용자가 화면을 열기 전에 또 바뀌면 방금 계산한 목록도 폐기한다. 로컬 수신함 쓰기와 대기 해제만 같은 트랜잭션이다. 외부 발송은 별도의 중복 방지와 철회 처리가 필요하다.

이 예제는 관심 등록과 사용자 예산을 로컬에 둔다. 판매자가 같은 구간 안의 1원 차이를 관측하지 못한 사례에서는 상품별 변경 판 검사도 16건의 오류를 남겼다. 하나의 판이 모든 사용자의 배송비를 대표할 수 없는 경우에는 이 복구 방식을 적용하지 않는다.
