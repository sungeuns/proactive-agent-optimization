# WooCommerce의 공개 단품 조건을 Pocket CSV로 읽기

**목표는 판매자가 단가·배송비·재고를 직접 옮겨 적는 일을 없애는 것이다.** 저장이 끝날 때마다 호스트가 두 프로그램을 실행한다. PHP는 지정한 상품과 요금 구역 한 쌍을 읽고, Python은 전용 장부에 시각과 순번을 기록해 누적 CSV를 출력한다. 스케줄러와 알림 전송 기능은 포함하지 않는다.

## 1. 실습 범위부터 확인한다

- 실험 전용 오프라인 Linux 환경에서 고객 데이터가 없는 폐기 가능한 합성 매장을 사용한다. 실매장, 실제 회원, 실사용자 주소, 기존 설정 변경은 이 실습의 범위를 벗어난다. WP-CLI가 스크립트를 읽기 전부터 외부망, 메일, 웹 요청을 차단해 둔다.
- 실측 환경은 WordPress 7.2, WooCommerce 11.4.1, WP-CLI 3.0.1, PHP 8.5.4다. 단일 사이트에서 WooCommerce만 활성화하고 별도 필수 플러그인과 가격 필터를 쓰지 않았다. 환경 유형은 `local`이고 `WP_HTTP_BLOCK_EXTERNAL`, `DISABLE_WP_CRON`이 켜져 있다. 매장 외부의 전용 폴더와 sqlite3가 포함된 Python 3.14를 썼다. 장부 재생은 Python 3.12에서도 확인했다.
- 공개 단순 실물 상품 1개, 재고 관리, 입고 대기 판매 없음, 세금·등급·쿠폰·개인화 없음, KRW 정수 가격으로 제한한다. 배송 구역은 국가 KR과 정확한 우편 요금 구역 한 개다. 활성 방식은 주문당 정액 배송 하나로, 수식과 등급별 추가 금액은 지원하지 않는다. 0원 정액은 허용한다.
- 매장 별칭과 SKU는 영문·숫자로 시작하는 1~48자다. 뒤에 점, 밑줄, 하이픈도 허용한다. 요금 구역은 앞자리 0을 보존한 다섯 자리 문자열이다. 매장 별칭은 운영자가 지정하므로 같은 이름을 다른 매장에 재사용하지 않는다.

## 2. 호스트에서 한 쌍씩 읽는다

두 파일 `tools/offerwatch_renew_clerk.php`, `tools/offerwatch_renew_clerk.py`만 사용한다. 아래 예시는 위 조건을 충족한 **격리 환경 내부**의 Bash용이다. 해당 환경의 `SHOP` 변수는 이미 준비한 임시 WordPress 절대 경로다. `tools` 폴더가 있는 위치에서 실행한다.

```bash
set -euo pipefail
umask 077
: "${SHOP:?isolated local WordPress path required}"
private=$(mktemp -d)
db="$private/63122.sqlite"

read_public_offer() {
  WP_CLI_DISABLE_AUTO_CHECK_UPDATE=1 wp --path="$SHOP" \
    --skip-themes --skip-packages --no-color eval-file \
    "$PWD/tools/offerwatch_renew_clerk.php" PocketLab CL-101 63122
}

read_public_offer | python3 -I -B -S tools/offerwatch_renew_clerk.py init "$db"
```

첫 판은 `init`으로 만든다. 이후 **상품·배송비·재고를 모두 저장한 뒤** 같은 셸에서 매번 다음 명령을 실행한다. 요금만 바뀌거나 보류가 해제되어도 호출해야 한다.

```bash
read_public_offer | python3 -I -B -S tools/offerwatch_renew_clerk.py collect "$db"
```

현재 장부에서 다시 꺼낼 때는 다음 명령을 사용한다. 이 명령은 매장을 다시 읽지 않는다.

```bash
python3 -I -B -S tools/offerwatch_renew_clerk.py export "$db"
```

시작과 수집과 내보내기는 성공 시 모두 표준 출력으로 해당 구역의 전체 이력을 준다. 성공 종료와 비어 있지 않은 출력을 함께 확인한다. 구역마다 별도 장부를 사용하고 개인 정보를 인자로 넣지 않는다. CSV 열은 아래 순서다.

```csv
shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms
```

`available=1`은 관측 때 보류분을 뺀 수량으로 한 개를 담을 수 있다는 추정이다. `0`인 판은 구매 가능했던 과거 가격으로 세지 않는다. 세부 수량, 고객, 초안 번호, 카트 증표를 CSV에 넣지 않는다. 이력만으로 경쟁자의 움직임이 드러날 수도 있으므로 외부 공개나 업로드 없이 승인된 실험 범위에서만 쓴다.

## 3. 언제 중지할지 정한다

- 보통 관측 후 30초까지 유효하며 적용 중인 판매 종료가 빠르면 그 시각까지다. 남은 시간이 1초 이하면 사용하지 않는다. 실제 구매 전에 별도 최신 카트로 조건을 확인한다. 이 실습은 결제나 보류를 실행하지 않는다.
- 읽기 거절은 `Clerk: hold`로 표시한다. 잘못된 입력이 `collect`에 들어가면 해당 장부를 중단하고 이후 내보내기도 막는다. 시계 역행, 실행 실패, 저장 도중 장애, 수집을 놓친 정황이 있으면 이력 발행을 멈춘다. 원인을 해결한 뒤 새 장부와 새 구독으로 시작한다. 중단 표시를 지우거나 예전 CSV를 계속 쓰지 않는다.
- 같은 관측을 즉시 재입력하면 순번을 늘리지 않는다. 새 시각에 다시 읽으면 같은 값도 다음 판에 기록한다. 최대 2만 판이다. 이 번호는 호스트가 **관측한 순서**다. 호스트가 호출되지 않은 수정은 번호로 알 수 없다. 저장과 수집 사이의 변경을 막을 수 없거나 모든 수정을 포착할 수 없으면 완전한 이력을 전제로 한 자동 판단을 보류한다.

## 전체 저장소에서만 가능한 재생

매장 없이 과거 실측 자료로 확인하려면 아래 명령을 쓴다. 작은 도구 묶음에는 원자료와 검사 모듈이 없을 수 있다. 이 CSV는 원래 관측 시각을 유지한 과거 자료이며 현재 비서에서 만료로 처리하는 것이 정상이다.

```bash
python3 -B -S -m optional.catch_renew_clerk
python3 -B -S -m optional.catch_renew_clerk --csv 63122 4
python3 -B -S -m optional.catch_renew_clerk --csv 04524 4
```

두 구역 모두 4판에 10만 원이다. 63122만 3판에 배송비가 1원 높아 총액이 상한을 넘었다. 1판부터 보던 비서는 63122만 재확인을 요청한다.
