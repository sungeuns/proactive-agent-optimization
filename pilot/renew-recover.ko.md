# 비서가 중단되고 예약 티켓까지 잃었을 때

한 번에 A와 B를 확인하는 비서가 A에 대한 전송 허가만 소비하고 중단됐다. A가 이미 화면에 떴는지는 모른다. 이때 **A를 격리하고 B만 새로 검산**할 수 있다. [비공개 표시 장부](renew-delivery.ko.md)를 쓰는 단일 호스트용 실험이다. 소스에서만 실행한다.

## 실제 프로세스 종료로 점검

저장소 루트에서 SQLite가 포함된 Python을 쓴다.

```sh
python3 -B -m optional.catch_renew_recover --replay
python3 -B -m unittest tests.test_catch_renew_recover
```

첫 명령은 임시 장부 16개와 격리된 자식 프로세스를 사용한다. 실행마다 새 임시 디렉터리를 만들고 정리한다. 판매자 관측, 동의, 시각, 장바구니와 표시 영수증은 예시다. 실제 화면, 발송, 주문이나 외부 계정에 접근하지 않는다. [결과와 해석](../research/catch-renew-recover.ko.md)을 참고한다.

## 호스트가 먼저 해야 할 일

1. 동일한 사용자 승인과 상점에 연결된 원래 로컬 장부를 찾아 다른 작업자의 접근과 재시작을 차단한다. 해당 경로를 누가 쓸 수 있는지 확인한다. 소유자 전용 디렉터리와 0600 일반 파일이 필요하다. 잃어버린 장부를 새로 만들거나 이전 복사본으로 되돌리면 중복 방지가 깨진다.
2. 이전 프로세스가 끝났거나 더는 접근할 수 없음을 독립적으로 확인한다. 발송 권한과 이미 대기 중인 전송도 무효화한다. 단순한 시간 경과나 응답 지연만으로 복구하지 않는다. 차단을 확인할 수 없다면 중단한다.
3. 최신 사용자 동의와 절대 기한, 신뢰할 수 있는 UTC 시계를 확인한다. 철회 시에는 발송 중단과 기존 장부의 `cancel` 절차를 따른다. 호스트가 확인한 값만 다음 함수에 전달한다. 두 함수 모두 이전 작업자를 찾거나 전송을 중단시켜 주지는 않는다.

```python
from tools import offerwatch_renew_recover as recovery

report = recovery.inspect(path, store=store, scope=scope, consent=consent)
result = recovery.recover(
    path,
    store=store,
    scope=scope,
    consent=consent,
    snapshot=report["snapshot"],
    prior_fenced=prior_worker_excluded,
    send_revoked=old_delivery_authority_revoked,
)
```

`inspect`는 예약 수와 시도 수, 해당 상태에만 적용할 비공개 식별자 `snapshot`을 돌려준다. 이 식별자는 상태가 바뀌었는지 비교할 때만 쓰며 권한 확인은 호스트의 책임이다. 파일, 식별자와 티켓 모두 외부에 공유하지 않는다. 두 호출 사이에 시도가 추가되거나 예약이 바뀌면 복구가 거절된다. 이때는 이전 작업자 차단부터 다시 점검한다.

`recover`는 동일한 SQLite 트랜잭션에서 `once`가 이미 커밋된 상품을 격리하고 이전 티켓을 무효화한다. 검증된 기존 표시 이력과 승인 종료 시각은 그대로 둔다. 반환값 `blocked`는 전체 격리 상품 수, `confirmed`는 표시 이력이 있는 상품 수다. 시도 결과가 모호하면 새 정상가가 관측돼도 해당 장부에서 그 상품은 계속 제외한다. 자동 해제 기능은 없다.

호스트는 새 공개 관측으로 `claim`부터 다시 진행한다. 장바구니와 기한을 새로 검산한 뒤 `once`가 성공적으로 반환된 경우에만 외부 표시를 시도해야 한다. 기존 예약에 있던 가격이나 허가를 재사용하지 않는다. 복구 직후에도 기한이 부족하거나 동의가 사라졌다면 멈춘다. 이 실험은 운영 중인 전달 서비스를 교체하거나 자동으로 복구 작업을 예약하지 않는다.
