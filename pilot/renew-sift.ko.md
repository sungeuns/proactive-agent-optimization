# 다른 상품이 먼저 할인되는 경우 실습

[두 상품 가상 실습](../docs/renew-sift.ko.html) · [화면 실측 결과](../research/catch-renew-sift.ko.md) · [가격 이력 분석](../research/catch-renew-sift-data.ko.md)

## 실측 기록을 한 줄로 재생하기

[OfferWatch-Sift.zip](../docs/downloads/OfferWatch-Sift.zip)을 내려받은 폴더에서 Python 3.12 또는 3.14로 실행한다. 설치나 압축 해제 없이 저장된 공개 할인 신호와 최종 가격 응답을 다시 판정한다. 새 네트워크 요청, 알림 표시, 주문과 로컬 상태 저장은 없다.

```sh
python3 -I -B -S OfferWatch-Sift.zip demo
python3 -I -B -S OfferWatch-Sift.zip demo both
```

첫 명령은 첫 매장의 `both`(다른 상품 할인과 한도 1원 초과), `over`(한도 1원 초과), `restock`(재입고)와 대조 매장의 `cancel`(판매자 취소)을 JSON으로 출력한다. 두 번째 명령에서는 `both` 대신 원하는 사례 이름을 쓸 수 있다. 전체 12건을 대표하는 표본은 아니다.

- `cases.both.strategies`에서 `any`는 첫 번째, `id`는 두 번째, `html`과 `json`은 세 번째 신호에서 다시 확인한다. `fixed`는 두 번 정기 조회해 `event_id`가 없다.
- `rechecks`는 응답 도착 시각, 총액, 후보 판정과 이유를 담는다. `target_absent`는 최신 할인 목록에 대상이 없다는 뜻이다. `cancel`에서는 신호가 왔어도 최신 확인 때 상품이 빠져 후보가 생기지 않는다.
- 모든 시각은 해당 행사의 예정 시작을 0으로 한 밀리초이며, 음수는 행사 전이다. `submitted_ms`는 실험 당시 OS 접수 시각, `screen_ms`는 관찰한 최장 연속 표시 구간, `shown`은 마감 전 300ms 이상 정확히 보였는지다. `restock`은 같은 정보에도 응답 지연으로 표시가 달라진 사례다.

저장소에서 실행할 때는 `python3 -B -S -m optional.catch_renew_sift_kit`으로 ZIP이 코드·측정 기록과 일치하는지 검증한다. `--write`를 붙이면 ZIP을 다시 만든다.

## 판매자

1. 내려받은 저장소에서 `docs/renew-sift.ko.html`을 브라우저로 연다. 입력은 이 탭에서 계산하며 외부로 보내지 않는다.
2. 먼저 다른 상품 할인과 예산을 1원 넘는 할인을 켠다. 비서가 한 번만 가격을 확인할 때 어느 순간에 그 기회를 쓰는지 본다.
3. 예산을 1원 올리거나 상품 코드 재사용과 취소를 켜 본다. 실습에서는 재조회에 250ms가 걸리고 일치가 없으면 4초에 확인한다. 실측과는 시계가 다른 가상 모델이다.

## 비서 개발자

Python 3.12 또는 3.14로 저장소 최상위에서 실행한다. 아래 예제는 비서가 공개 할인 신호를 순서대로 읽다가 세 번째에 가격을 다시 확인하기로 결정한다. 네트워크나 구매 요청은 없다.

```sh
python3 -B -S - <<'PY'
from tools import offerwatch_renew_sift as sift

local = {10: ("CL-01", 100000)}
updates = [
    [[11, "CL-02", 89000]],
    [[10, "CL-01", 100001], [11, "CL-02", 89000]],
    [[10, "CL-01", 100000], [11, "CL-02", 89000]],
]
for seq, offers in enumerate(updates, 1):
    frame = sift.event("json", seq, offers)
    if sift.match("json", frame, seq, local):
        print("Recheck the public snapshot", seq)
        break
PY
```

실험용 공개 신호의 각 행은 상품 번호, SKU, 배송 포함 원화 합계다. 판매자는 승인한 비회원 상품 중 현재 재고가 있고 할인 중인 것만 공개한다. 이 실험에서는 목록 전체를 매번 보낸다. 시각이나 가격이 오래된 신호도 있으므로 신호만으로 알림을 보내면 안 된다.

- [매장 관찰 코드](../optional/catch_renew_sift_live.py)는 로컬에서 지켜보는 항목과 금액을 대조한 뒤, 최신 공개 목록을 받아 기한·재고·동의·가격을 다시 확인한다. 번호가 건너뛰거나 부분 목록이 오면 실험을 중단한다. 이벤트 해석기는 이 실험의 제한된 직렬화 형식만 받는다.
- [공동 재확인 코드](../optional/catch_renew_sift_batch_live.py)는 같은 호스트에서 한 번의 확인을 기다리는 기록들을 처리한다. 독립된 데이터베이스를 읽을 권한이 있는 실험용 호스트라는 전제가 있다. 매장이나 가격 조건이 다르면 묶지 않는다.
- [판매자 훅](../optional/catch_renew_sift.php)은 임시 실험 매장에서만 실행한다. 설치용 Launchpad에는 이 스트림을 포함하지 않았다.

## 결과 검증

```sh
python3 -B -S -m optional.catch_renew_sift
python3 -B -S -m optional.catch_renew_sift_data
python3 -B -S -m unittest tests.test_catch_renew_sift tests.test_catch_renew_sift_data
```

첫 명령은 저장한 원자료, 화면 표본, 요청별 시각과 최신 가격, 실험 결과를 검산한다. 두 번째는 공개 가격 이력 집계를 검사한다. 원본 88개를 로컬에 보유한 경우에만 `--raw artifacts`를 덧붙여 재집계한다.

[Flash와 동일한 실험 의존성](../research/catch-renew-flash.ko.md)을 갖춘 Linux에서만 다음 명령으로 새 자료를 얻는다. 프로젝트의 사전 설치 런타임과 가상 디스플레이, 격리용 bwrap이 필요하다. 새 결과에는 다른 타임스탬프가 기록되며 저장소의 원자료를 바꾸지 않는다.

```sh
set -eu
out=$(mktemp -d)
printf 'New measurements in %s\n' "$out"
for group in first again silent batch; do
  sh optional/catch_renew_sift_run.sh "$group" > "$out/$group.json"
done
```
