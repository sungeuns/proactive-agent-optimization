# 여러 상품의 가격 변화를 이어받기

**리눅스 로컬 실험용 · Python 3.11 이상과 SQLite, renameat2 지원 환경**. Python 3.14에서 검증했다. 별도 패키지나 키가 필요 없다. 매장 계정, 외부 통신, 자동 알림, 주문이 없다.

## 1분 안에 매장과 비서의 역할 확인하기

```console
python3 -I -B OfferWatch-Changes.zip watch demo
```

같은 매장을 본 비서가 42번의 가격 변경 뒤 다시 켜진다. 10만 원 한도의 비서에는 커피와 책이 각각 3회와 42회부터 조건을 충족했다고 나온다. 커피 예산만 103,000원으로 올린 다른 비서에는 책만 남는다. 커피는 내내 이 비서의 예산 안에 있었기 때문이다. 예시가 끝나면 임시 DB도 사라진다.

### 비서가 계속 사용하는 상품별 기록

현재 시각의 신뢰할 수 있는 원화 상품표가 있는 로컬 실험용이다. ZIP을 웹 루트 밖의 비공개 새 폴더에 푼다. `before.csv`는 최신 상품 전체, `after.csv`는 이후 관측한 같은 매장의 전체 표다. 파일 형식은 아래 ‘내 파일을 쓰려면’에 있다. 예전 날짜의 예시 CSV는 아래 `audit`에서 쓴다. 관심 상품의 ID와 예산을 담은 비공개 `caps.json`은 예를 들어 `{"COFFEE":100000,"BOOK":100000}`이다. 매장과 기기 DB는 각각 새 경로로 시작한다.

```console
python3 -I -B . watch capture shop.db Cafe < before.csv
python3 -I -B . watch start agent.db shop.db Cafe caps.json
python3 -I -B . watch capture shop.db Cafe < after.csv
python3 -I -B . watch resume agent.db shop.db Cafe
```

- 매장 프로세스가 첫 줄로 가격표를 저장한다. 비서는 이용자가 요청했을 때 둘째 줄로 관심 상품을 등록한다. 이후 매장이 세 번째 줄로 관측을 이어 가고 비서가 네 번째 줄로 언제든 복귀한다. `watch resume`은 기본 한 번만 확인한다. `--checks 3 --seconds 5`를 붙이면 5초 간격으로 세 번 확인한다. 정기 작업을 설치하지 않는다.
- `pending`은 지금 재확인할 후보, `origin`은 그 예산 구간이 시작된 변경 번호다. `through`는 적용한 마지막 변경 번호다. 최초 회차는 1이다. 상품가·운임·현재 할인 종료 중 하나가 바뀌어야 새 번호를 발행한다. 같은 조건을 새로 관측하면 확인 시각만 갱신한다.
- 매장 전체에 몇 회의 변경이 있었는지와 관계없이 상품당 최대 32개의 총액·번호 쌍을 저장한다. 예산 초과 시점을 입증하기 어려운 상품은 `unknown`에 남는다. 이때 다른 상품은 계속 검산할 수 있다. 보류는 반복 조회로 풀리지 않는다. 나중에 한도를 넘은 기록을 새로 확인하면 다시 판정한다.
- 매장당 발행자는 하나만 사용한다. 승인과 관측이 유효한 동안만 실험한다. 기본 허용 시차는 90초다. `--age`로 허용 초를 바꿀 수 있지만 발행 실패나 승인 만료는 별도로 감지해 중지해야 한다. DB를 바꾸거나 같은 번호에 서로 다른 내용을 넣지 않는다. 과거 백업으로 되돌렸다가 새로 발행하는 경우를 완전히 검출할 수 없다.
- 철회는 `python3 -I -B . watch withdraw agent.db`로 처리한다. 원본 예산과 복사본은 별도다. 다른 모드의 DB와 섞거나 전체 일괄 처리용 `ack`를 사용하지 않는다.

### 가격이 내려가면 비서를 깨우기

위의 첫 두 줄로 새 매장과 기기를 등록한 뒤 이후 입력에는 `watch capture` 대신 `wake publish`를 쓴다. 같은 파일에 두 명령을 차례로 쓰면 중복 발행으로 처리되어 신호가 없다. 아래는 한 기기에 두 번의 새 관측을 연결하는 Bash 예다. 두 파일의 날짜가 각각 직전 관측보다 뒤여야 한다. 비서의 첫 확인이 발행과 겹쳐도 시작할 때 최신 DB를 직접 읽는다.

```console
set -o pipefail
(
  python3 -I -B . wake publish shop.db Cafe < after.csv &&
  python3 -I -B . wake publish shop.db Cafe < next.csv
) | python3 -I -B . wake listen agent.db shop.db Cafe --checks 3 --seconds 5
```

- 매장은 전체 가격표를 저장한 뒤 배송비 포함 총액이 하나라도 내려갔을 때만 표준 출력에 `!` 한 바이트를 쓴다. 개별 SKU와 가격, 예산이 들어 있지 않다. 개인의 관심 상품과 무관한 하락도 신호를 만든다. 한 파이프에는 한 기기만 연결한다. 신호 시각 자체로 매장 변동을 추측할 수 있으므로 신뢰하는 로컬 경로에서만 쓴다.
- 비서는 최초 확인(`startup`), 하락 신호(`signal`), 정기 확인(`timer`)을 합쳐 지정 횟수만큼 읽는다. 여러 신호를 한 번에 읽으면 한 번만 재확인한다. 파이프가 닫혀도 남은 정기 확인은 실행한다. 신호는 정기 확인 시각을 미루지 않는다. 판매자 파일 실패나 비정상 종료가 발생하면 호스트가 처리를 멈추고 원본을 다시 검증한다.
- 출력은 비공개다. 신호나 `result.pending`은 표시 허가가 아니다. 처리 전에는 같은 후보가 다시 나올 수 있다. 종료가 지난 후보도 남을 수 있다. 실제 장바구니와 화면을 가진 호스트는 다음처럼 확인한다. CLI는 화면 표시나 발송을 실행하지 않는다.

```python
from tools.lantern_latch_pulse_continuous import visit

reply = visit(
    device_path, source_path, "Cafe",
    allowed=permission_still_valid, carts=guest_cart_check, emit=emit_local,
    page=1, capacity=2,
)
```

호스트가 세 함수를 직접 제공한다. 동의와 판매자 허가·최신 발행 성공을 확인하고, 아래 장바구니 규약에 따라 품절과 최신 운임·마감까지 대조한다. 마감 없는 상품은 보류한다. 신호가 겹쳐도 같은 회차에 같은 페이지를 자동으로 다시 표시하지 않는다. 실패한 예약이나 강제 종료로 누락될 수 있다. `emit_local`은 두 DB가 잠긴 상태에서 호출되므로 빠르게 끝내고 DB에 재진입하지 않는다. WooCommerce에서는 아래 실습의 PHP 출력만 `watch capture` 또는 `wake publish`로 전달하고, 기기 등록·복귀에는 이 절의 명령을 그대로 쓴다.

## 비서가 여럿이면 누락된 요청만 다시 보내기

압축을 풀기 전에 아래 명령으로 세 기기의 예산을 모의한다. 임시 폴더에서 실제 저장 도구를 사용하고 5초 대기만 가상 시계로 진행한다.

```console
python3 -I -B OfferWatch-Changes.zip relay demo
```

다른 상품이 하락하면 `other_drop`이 빈 목록이다. 커피가 배송비 포함 99,000원이 되면 `first`에 1번과 2번만 나온다. 1번이 읽고 2번이 놓치면 `retry_after_5s`에 2번만 나온다. 둘이 철회한 뒤에는 다시 내려가도 두 기기 모두 제외된다.

### 이미 등록한 기기에만 후보 저장

압축을 푼 폴더에서 앞 절의 `watch capture`와 `watch start`로 같은 매장에 각각 등록한 기기 파일을 사용한다. 한 기기만 있어도 된다. 매장 관측 직후 비공개 호스트에서 다음 고정 명령을 실행한다.

```console
python3 -I -B . relay collect shop.db Cafe agent.db second.db --quiet
```

성공 시 출력은 비어 있다. 실패한 명령은 종료 코드가 0이 아니므로 처리 성공으로 간주하지 않는다. `--quiet`을 빼면 갱신된 기기 수를 확인할 수 있다. 예약 실행이나 외부 전송을 설치하지 않는다. 수신한 후보는 해당 기기의 `watch resume`으로 확인한다. 이는 개인 정보가 포함될 수 있어 매장이나 공개 로그에 보내지 않는다. 실제 표시 직전에는 위의 `visit` 절차를 다시 거친다.

### 매장 하락을 즉시 반영

이미 각각 등록된 두 기기와 이전 표보다 나중에 관측한 새 표를 사용한다. 매장 발행자는 기존과 동일한 `wake publish`만 실행한다. 아래 예제에서 두 번째 명령은 비서 측 전용이다.

```console
set -o pipefail
python3 -I -B . wake publish shop.db Cafe < after.csv |
  python3 -I -B . relay listen shop.db Cafe agent.db second.db --seconds 12 --timers 1 --retry 3
```

- `slots`는 인수 순서대로 1부터 시작하는 비공개 기기 번호다. 한 기기에 여러 상품이 해당해도 한 번만 나온다. 각 줄을 받은 호스트가 해당 파일로 `visit` 또는 `watch resume`을 실행한다. 명령만 실행하면 기기 번호를 출력하고 기다리므로, 응답하지 않는 기기는 다시 나타날 수 있다.
- 매장 신호가 시작과 겹치면 `startup`에서 이미 발견할 수 있다. 신호는 정기 확인을 미루지 않는다. 파이프가 닫혀도 12초째 한 번 더 확인하고 종료한다. 마지막 정기 확인 뒤에는 추가 재시도가 없다. `--retry 0`이면 짧은 재시도를 끈다.
- 기기 DB가 해당 변경까지 읽으면 수신으로 간주한다. 표시 여부나 사람이 읽었는지는 알 수 없다. 새 가격 구간이 이미 끝났거나 수신·철회됐다면 재시도를 생략한다. 기한 정보가 없는 후보도 재확인 대상으로 나올 수 있어 별도 검산 없이 화면에 표시하면 안 된다.
- 시작과 정기 확인에서 기존 대기 항목을 정리한다. 가격 인상만으로는 매장 신호가 오지 않아 정기 확인 전까지 과거 후보가 남을 수 있다. 가격표와 기기 DB가 독립적이므로 중단 후 같은 기기 목록으로 다시 시작하고, 읽은 후보도 호스트가 별도로 처리한다. 파일이 오래됐거나 손상되면 중지하고 원본을 갱신한다.
- 같은 사용자 소유의 신뢰하는 로컬 기기 파일 1~512개만 함께 쓴다. 중계기는 실행 중 예산을 메모리에 보관한다. 목록을 바꾸거나 철회 즉시 메모리에서 지워야 하면 프로세스를 종료하고 다시 시작한다. 같은 계정의 파일 접근은 격리하지 않는다. 판매자에게는 입력 표와 매장 신호만 맡긴다. 기기 번호, 수신 기록, 예산과 명령 출력을 반환하지 않는다.

## 기본 파일 비교 예시

다운로드 폴더에서 압축을 풀지 않고 실행한다.

```sh
python3 -I -B OfferWatch-Changes.zip demo
```

COFFEE가 99,000원에서 예산 10만 원을 넘었다가 98,000원에 다시 진입하고 99,000원이 됐다. 첫날과 마지막 날의 가격은 같다. 원래 할인은 끝났고 새 할인은 세 번째 관측에서 시작됐다. BOOK은 사이에 끝났다. 이 예시에서 5번째 관측의 재확인 대상은 COFFEE 하나다.

**일부 상품만 살 수 있다면** `python3 -I -B OfferWatch-Changes.zip cart-demo`를 실행한다. 두 번째 예시에서는 책과 커피가 함께 예산 안으로 들어온다. 기기 안에서 가짜 시계와 장바구니를 사용하며 결과는 메모리에만 모은다.

| 상황 | 결과 |
| --- | --- |
| 커피 품절 | `out_of_stock`에 책 99,000원만 남는다. |
| 같은 요청 재시도 | `retry`에 책이 다시 나타나지 않는다. |
| 커피가 103,000원으로 인상 | `higher_price`에서 보류한다. |
| 커피 재입고와 98,000원 일치 | `restocked`에 커피만 남는다. |
| 재시도 | `last`가 비어 있다. `sent`는 계속 거짓이다. |

## 저장된 가격표로 놓친 할인을 확인하려면

새 폴더에서 ZIP을 푼 다음 아래 명령을 실행한다. `audit`은 과거 파일을 **적은 순서로 한 장씩** 읽는다. 예산은 개인 기기에서 가정한 값이다. 매장에 전달하지 않는다.

```console
python3 -I -B . audit example/budgets.json --after 1 --pairs 8 example/day1.csv example/day2.csv example/day3.csv example/day4.csv example/day5.csv
```

첫 파일까지 확인한 비서가 다섯 번째에 돌아온다. 처음과 마지막 총액을 비교한 `current_only`는 빈 목록이다. `starts`의 `COFFEE` 값 3은 세 번째 파일부터 예산을 다시 충족했다는 뜻이다. 책의 할인은 이미 끝났다.

- 실제 파일은 아래 ‘내 파일을 쓰려면’의 형식을 따른다. 같은 매장의 고정된 상품 전체를 시각 순으로 제공한다. `--after`는 마지막 정상 확인 파일 번호다. 첫 파일은 1번이며 마지막 파일보다 앞이어야 한다. 순서가 뒤집히거나 같은 시각이 반복되면 중단한다.
- `--pairs`는 상품당 보관하는 총액과 관측 번호 쌍의 상한이다. 1·2·4·8·32 중 하나를 쓴다. 기본값은 32다. 위 명령은 같은 자료에서 상한을 8로 줄였을 때의 예시다. 이전 총액 이상으로 올라오면 그 이전 기록은 더 최근 가격으로 대체할 수 있다. 가장 최근에 예산을 넘은 증거의 다음 파일이 시작이다. 용량 초과로 판별할 수 없는 상품은 `unknown`에 남는다. 같은 자료로 상한을 늘려 다시 비교할 수 있다.
- 예산 내에서 이어진 가격과 할인 재개를 구분하는 **기기 내 진단**이다. 파일 사이의 변화, 기한 내 구매 가능 여부, 실제 수신은 알 수 없다. 과거 파일을 허용하고 DB나 알림을 만들지 않는다. 출력은 비공개로 관리한다. 아래 `resume`의 32칸 제한을 자동으로 우회하지 않는다.

## 매장이 계속 관측하고 비서만 쉬면

`python3 -I -B OfferWatch-Changes.zip local-demo`로 먼저 실행해 본다. 매장을 모의로 40회 읽어 최초 한 번과 두 번의 변경을 1·2·3회에 저장한다. 같은 조건을 37번 더 확인해도 변경 기록은 그대로이고 마지막 확인 시각만 갱신된다. 비서는 최신 번호를 입력하지 않고 커피 99,000원을 찾아낸다.

### 격리 WooCommerce와 연결하는 선택 실습

테스트용 단일 호스트에서만 쓴다. 위의 파일 실습에는 WordPress가 필요 없다. 여기서는 WooCommerce와 전체 미리보기 배포본의 `offerwatch-tag-0.5.0.zip`만 활성화한 별도 로컬 WordPress와 WP-CLI가 필요하다. 그 외 플러그인, 필수 플러그인, 실제 계정이나 운영 데이터가 없는 환경을 쓴다. PHP 파일은 웹 루트 밖에 보관한다.

1. 외부 접근이 차단된 합성 매장에 `WP_ENVIRONMENT_TYPE`을 `local`, `WP_HTTP_BLOCK_EXTERNAL`과 `DISABLE_WP_CRON`을 참으로 설정한다. 매장은 공개 상태인 모의 사이트여야 한다. 통화는 원화, 소수점 0, 한국 전국 배송 구역 하나와 세금 없는 정액 배송을 쓴다. 무료배송을 병용하면 무료일 때 유료 운임을 숨긴다. 결제 시 별도 추가 비용이 없는 단품 비회원 조건이다.
2. 매장 담당자가 직접 승인한 공개·노출·재고 보유 일반 배송 상품만 쓴다. 상품별 배송 등급과 세금은 없어야 한다. 아래 예시의 번호와 SKU를 실제 실습 값으로 바꾸고 `until`에는 지금부터 24시간 안에 끝나는 **고정된 유닉스 초**를 넣어 로컬 `wp-config.php`에서 WordPress를 불러오기 전에 정의한다. 0은 승인 거부다. 기존 Tag 공개 설정은 변경하지 않는다.

```php
define('OFFERWATCH_CHANGES', [
    'profile' => 'KR-single-no-extras-v1',
    'items' => [44 => 'SKU0000', 45 => 'SKU0001'],
    'until' => 0,
]);
```

3. ZIP을 푼 비공개 폴더에서 `/path/to/wordpress`를 바꾼다. 비서의 비공개 `caps.json`에는 예컨대 `{"SKU0000":100000,"SKU0001":100000}`을 넣는다. 한 호스트에서 서로 신뢰하는 실습 프로세스만 이 폴더를 사용한다. 다른 사용자가 접근할 수 있는 곳이나 웹 폴더를 피한다.

```console
wp --path=/path/to/wordpress --skip-packages --no-color eval-file "$PWD/tools/lantern_latch_pulse_woo.php" | python3 -I -B . capture source.db Cafe
python3 -I -B . start watch.db source.db Cafe caps.json
```

첫 줄은 매장이 관측할 때마다 실행한다. 둘째 줄은 사용자 동의 후 처음 한 번만 실행한다. 상품가·배송비·활성 할인 종료 중 하나가 바뀌면 한 칸을 쓴다. 다른 시각에 읽은 같은 조건은 `observed`, 중복 자료는 `duplicate`다. 비서는 복귀 시 아래 첫 명령으로 한 번 확인하거나, 둘째 명령으로 5초 간격으로 세 번 확인한다. 마지막 명령은 사용자가 철회했을 때만 쓴다.

```console
python3 -I -B . resume watch.db source.db Cafe
python3 -I -B . resume watch.db source.db Cafe --checks 3 --seconds 5
python3 -I -B . withdraw watch.db
```

- 직접 실행하는 명령이다. 상주 서비스나 예약을 설치하지 않는다. 원본은 기본 90초 이내여야 한다. `--age`는 허용 초를 지정한다. DB 교체, 시각 역행, 32회 초과 변경은 보류한다. `capture`가 실패하면 이전 관측은 남는다. **매장 확인 실패나 승인 만료 시 호스트가 즉시 후속 처리를 멈춰야 한다.** 읽기 승인 만료는 이미 내보낸 자료를 삭제하지 않는다.
- `resume`은 처리하지 않은 후보를 반복해서 돌려줄 수 있다. 그 자체로 장바구니를 열거나 메시지를 보내지 않는다. 기기별 전용 DB를 쓰고 다른 발행·동기화 방식과 섞지 않는다. `withdraw`는 예산 원본이나 출력 사본까지 지우지 않는다.
- 호스트는 아래의 장바구니 규약에 맞춰 `tools.lantern_latch_pulse_local.visit(device_path, source_path, series, allowed=permission_still_valid, carts=guest_cart_check, emit=emit_local)`을 호출할 수 있다. `allowed`는 사용자 동의, 매장 허용 기간, 원본 상태를 모두 다시 확인한다. 최신 가격과 배송비, 재고, 상품별 마감이 맞아야 한다. 마감 없는 후보는 보류한다. 마지막 표시 함수가 실행되는 동안 두 DB가 잠기므로 빠른 로컬 처리만 한다. 실행 중 종료되면 해당 페이지가 누락될 수 있다. 아래의 일반 `ack`와 섞지 않는다.

## 직접 해보기

빈 작업 폴더에 이 ZIP의 내용을 풀고 그 폴더에서 실행한다. 아래의 `python3 -I -B .`은 방금 푼 도구를 실행한다. 판매자와 기기를 한 기계에서 실습한다. 실제 적용 시 판매자 DB와 개인 DB는 분리한다.

판매자는 예시에 포함된 다섯 시점의 CSV를 차례로 읽는다. `public` 폴더에 생기는 상품 번호, 가격과 관측 이력은 그 매장이 공개해도 되는 정보여야 한다. 인터넷에는 올리지 않는다.

```sh
mkdir public
python3 -I -B . publish seller.db Sample --outbox public < example/day1.csv
python3 -I -B . publish seller.db Sample --outbox public < example/day2.csv
python3 -I -B . publish seller.db Sample --outbox public < example/day3.csv
python3 -I -B . publish seller.db Sample --outbox public < example/day4.csv
python3 -I -B . publish seller.db Sample --outbox public < example/day5.csv
```

비서는 첫 관측 시점에 등록하고 5번에 복귀한 상황을 재생한다. 예산은 기기의 `example/budgets.json`에만 입력한다. 아래의 1과 5는 미리 확인한 실습용 발행 번호다. 재시도해도 같은 원본 번호가 남는다.

```sh
python3 -I -B . enroll private.db Sample example/budgets.json 1 < public/Sample-1.json
python3 -I -B . cursor private.db
python3 -I -B . pull private.db public 5
python3 -I -B . pull private.db public 5
```

서버가 구간 응답을 만들어 줄 수 있다면 판매자 쪽 `fetch`와 비서 쪽 `sync`를 쓴다. 예시에서는 두 번째 비서가 같은 네 번의 변화를 한 번에 받는다. `--compact`는 gzip 적용 시 가장 작은 표현을 고른다. 출력은 JSON이며 전송 시 압축은 호스트가 맡는다. 동일한 결과가 나와야 한다.

```sh
python3 -I -B . enroll second.db Sample example/budgets.json 1 < public/Sample-1.json
python3 -I -B . fetch seller.db 1 --compact | python3 -I -B . sync second.db 5
```

`pending`은 다시 확인할 목록이다. 현재 재고와 실제 배송비 포함 결제 금액, 구매 자격, 동의, 남은 시간을 별도로 확인해야 한다. 실습에서 처리를 마쳤다고 가정하고 해당 회차 전체를 확인 처리한 뒤 재시도하고 철회해 본다.

```sh
python3 -I -B . ack private.db 5
python3 -I -B . pull private.db public 5
python3 -I -B . withdraw private.db
python3 -I -B . pull private.db public 5
```

## 평소에는 현재가만 읽는 호스트

현재 가격표와 함께 출처, 최신 발행 번호, 관측 시각을 이미 확인하는 호스트를 위한 경로다. 다음은 예시 매장에 순서대로 1·2·5번에 접속하는 세 번째 비서다. 위에서 만든 `public` 폴더와 `seller.db`를 그대로 둔다. 아래 시각은 예시 파일의 정확한 UTC 밀리초다.

```sh
python3 -I -B . publish mirror.db Sample < example/day1.csv
python3 -I -B . catalog mirror.db | python3 -I -B . join third.db Sample example/budgets.json 1 1796083200000
python3 -I -B . publish mirror.db Sample < example/day2.csv
python3 -I -B . plan third.db 2
python3 -I -B . catalog mirror.db | python3 -I -B . advance third.db Sample 2 1796169600000
python3 -I -B . plan third.db 5
python3 -I -B . fetch seller.db 2 --compact | python3 -I -B . advance third.db Sample 5 1796428800000
```

`mirror.db`는 같은 예시 매장의 처음 두 시점만 재생한다. 2번에서 `current`이면 현재 가격표를, 5번에서 `changes`이면 마지막 번호 이후의 이력을 쓴다. 접속하지 않은 구간의 가격이 보이지 않으면 새 할인과 끝난 할인을 구분하기 어렵다. 별도 시각·번호 확인을 할 수 없다면 임의로 만들지 않는다. CLI는 빈 응답을 수락하지 않는다. Python 연동에서만 신뢰하는 캐시의 동일 자료를 명시적으로 재검증한 경우에 한해 `advance`에 `None`을 넣을 수 있다. 통신 실패나 확인하지 않은 응답은 해당하지 않는다.

## 상품마다 마감이 다를 때

**바로 실행하기**　`python3 -I -B OfferWatch-Changes.zip time-demo`

예시 매장은 오전 9시에 원가를 등록하고 10시에 두 상품의 할인을 발표한다. 커피는 11시, 책은 18시에 끝난다. 정오에 비서가 돌아오면 두 상품이 모두 가격 기준을 통과하지만 책만 장바구니에서 확인한다. 출력에서 `checked`는 BOOK 하나이고 `simulated`에 98,000원이 남는다. 같은 요청을 다시 보내면 `replayed`가 나온다. 시계와 장바구니는 실습용이며 실제 알림은 보내지 않는다.

### 판매자가 마감표 내보내기

새 폴더에 압축을 풀고 그 폴더에서 실행한다. 같은 매장의 같은 파일을 사용한다. 마지막 명령은 DB를 갱신하지 않는다.

```console
python3 -I -B . publish timed.db Cafe < example/open.csv
python3 -I -B . publish timed.db Cafe < example/sale.csv
python3 -I -B . ends timed.db < example/sale.csv
```

`ends`는 최신 발행에 사용한 원본과 한 바이트라도 다르면 중단한다. 출력의 `notice`에는 매장, 발행 번호와 관측 시각, 가격표 검산값, 상품 ID별 종료 시각만 담긴다. 이 목록은 공개 정보다. 날짜 열은 `sale_price_effective_date`이며 시작과 끝에 시간대를 명시한다. 발행 시각에 진행 중인 할인만 대상이다. 종료가 없거나 아직 시작하지 않았거나 이미 끝난 상품은 `null`이다. 기한을 추정하지 않는다.

`stamp`는 마감표의 검산값이다. 파일을 보낸 경로와 같은 경로에서 받은 값만으로 발행자를 인증할 수 없다. 비서 호스트는 매장과 최신 발행 번호, 신뢰하는 검산값을 따로 확인한다. 시작과 종료 시각을 바꿔 발행하는 경우에도 새 회차의 전체 파일을 사용한다. 회차가 바뀌어도 예산 안에 계속 머무는 상품을 새 할인으로 간주하지 않는다.

### 비서에서 필요한 상품만 확인하기

아래 함수는 이 키트의 `enroll`과 `sync` 또는 `join`과 `advance`를 마친 기기에서 쓴다. 기존 `deliver`, `deliver_page`나 일괄 확인 `ack`와 섞지 않는다. 아래의 인자와 함수는 호스트가 제공한다. 실행 가능한 전체 예시는 `tools/lantern_latch_pulse_time_demo.py`에 있다.

```python
from tools.lantern_latch_pulse_time import visit

result = visit(
    device_path, packet["notice"], stamp=trusted_stamp,
    allowed=permission_still_valid, carts=guest_cart_check, emit=emit_local,
    page=1, capacity=2,
)
```

- `guest_cart_check(ids)`는 입력된 상품 ID만 지금 확인한다. 반환값은 아래 장바구니 형식의 사전이다. 동의 없는 요청과 종료가 불분명한 상품은 장바구니에 보내지 않는다. 확인 전에 이미 받아 둔 결과를 재사용할 수 없다. 기한 연장 안내가 늦게 왔다면 원래 마감을 유지하고, 단축은 즉시 적용한다.
- 한 번에 최대 `capacity`개만 검산한다. 같은 회차에서는 아직 보지 않은 후보를 우선하며, 그 안에서 마감이 빠른 순서로 고른다. 한 상품이 품절이어도 같은 페이지에서 유효한 다른 상품은 처리한다. 다음 페이지는 사용자가 요청할 때만 연다. 권한이 있더라도 장바구니 자체가 개인 정보를 노출하거나 매장 분석에 영향을 줄 수 있으므로 검증된 접속 경로를 사용한다.
- 응답을 잃으면 같은 페이지 번호로 재시도한다. 이미 예약한 페이지에는 검산을 반복하지 않는다. 다음 페이지를 처리 중인 요청과 겹쳐 호출하면 `busy`가 나온다. `cursor(device_path)`의 마지막 예약 번호는 화면 표시 증거가 아니다. 철회되면 `reserved`는 `None`이다. 처리 중 프로세스가 강제 종료되면 해당 회차가 다음 발행까지 잠길 수 있다. 진행 중인 검산은 철회 뒤 끝날 수 있으나 이후 표시 단계에서 권한을 다시 대조한다.
- 새 회차가 오면 페이지 번호는 1부터 시작한다. 동일 회차에서 판매자가 마감표를 바꾸면 보류한다. 이 경로에서 회차가 다른 과거 마감을 자동 복원하지 않는다. 현재 회차와 검산 결과 모두를 확인한다.

## 장바구니가 있는 비서에 연결하려면

압축을 푼 뒤 `tools/lantern_latch_pulse_cli.py`의 `cart_demo()`를 먼저 읽는다. 아래는 Python 호스트가 직접 제공해야 하는 입력을 보여준다. CLI에는 실제 발송 명령이 없다.

```python
from tools.lantern_latch_pulse_gate import deliver

result = deliver(
    device_path,
    {"series": series, "through": revision, "deadline": published_end_ms, "carts": carts},
    emit_local,
    allowed=permission_still_valid,
)
```

- 호스트가 출처와 최신 번호, 해당 회차의 원래 행사 마감, 사용자 동의와 배송지별 구매 자격을 확인한다. 동의가 없으면 장바구니 조회도 하지 않는다. 발행물에는 마감이 보존되지 않으므로 따로 인증한 마감을 넘겨야 한다. 모든 시간은 UTC 기준 유닉스 밀리초다. 서로 다른 마감이 있다면 가장 이른 기한을 적용한다.
- `carts`는 상품 ID별로 방금 확인한 단품 장바구니 결과다. `at`과 `end`는 확인 시작과 완료, `until`은 최신 판매 마감이다. `sku`, `currency`(KRW), `unit`, `fee`, `total`, `stock`, `quantity`가 필요하다. 수량은 재고가 있을 때 1, 품절이면 0이고 품절 때 운임과 총액은 `None`이다. 회원가, 묶음 구매, 쿠폰과 합배송은 검증 범위 밖이다.
- `permission_still_valid()`는 현재 권한이 있을 때만 `True`를 반환한다. `emit_local(items, limit_ms)`는 신뢰하는 로컬 함수다. 상품 ID와 총액의 쌍만 받는다. 호출 직전까지 1,600ms 이내의 증거와 700ms 초과 남은 마감을 요구한다. 함수도 시각을 다시 확인하고 기한 내에 표시를 지울 수 있어야 한다. 표시 요청을 수락한 경우에만 `True`를 반환한다. 판매자가 전달한 함수나 코드를 실행하지 않는다. 두 함수는 기기 DB 잠금 안에서 호출되므로 같은 DB에 재진입하거나 네트워크 응답을 기다리지 않는다.
- 통과한 상품은 호출 전에 개별 처리된다. 나머지는 보류되고 같은 회차를 다시 처리할 수 있다. 이 경로에서는 미처리 상품까지 지우는 전체 `ack`를 함께 쓰지 않는다. `accepted`는 호출 수락만 뜻한다. 프로세스 종료, 응답 오류나 `uncertain`이면 표시가 누락될 수 있다. 자동 재전송하지 않는다. 실제 화면에는 별도 관측이 필요하다.

### 한 화면에 담을 수 없을 때

`python3 -I -B OfferWatch-Changes.zip page-demo`는 책과 커피가 모두 유효하지만 한 번에 한 상품만 볼 수 있는 예시다. 첫 요청은 책만 남긴다. 첫 페이지 요청을 반복해도 다음 상품이 자동으로 나오지 않는다. 두 번째 페이지에서 커피 가격이 오르면 보류하고 총액이 다시 맞을 때만 통과한다.

Python에서는 위의 `deliver` 호출을 `tools.lantern_latch_pulse_page.deliver_page`로 대체하고 `page=1, capacity=2`처럼 요청한다. 표시 가능한 상품 중 기한이 이른 순서로 고르고 기한이 같으면 상품 ID 순서로 고른다. 나머지는 기기에 보관한다. 알림을 연달아 보내지 않는다. 사용자가 다음 목록을 열면 동의와 최신 회차, 장바구니를 다시 확인하고 같은 회차일 때만 다음 페이지 번호를 준다. 새 회차는 1부터 시작한다.

재시도에는 같은 번호를 쓴다. `cursor(device_path)`의 `reserved`는 이 모듈에서 마지막으로 예약한 번호다. 철회하면 `None`이다. 표시 전 중단돼도 번호가 소모될 수 있다. 예약 번호로 열람을 추정하거나 자동으로 다음 장을 넘기지 않는다. 한 번에 한 화면을 처리하고 일반 `deliver`나 전체 `ack`를 같은 기기에서 섞지 않는다.

## 내 파일을 쓰려면

- 예제와 다른 새 DB, 매장 식별자와 비어 있는 폴더로 시작한다. `id,price,shipping,availability,observed_at` 열을 가진 UTF-8 CSV 또는 TSV를 쓴다. 날짜는 시간대가 있는 같은 관측 시각이어야 한다. 예를 들어 `2026-12-01T09:00:00+09:00`이다. 정수 원화 가격과 한국 단일 고정 운임이 필요하다. 무료도 `KR:::0 KRW`로 명시한다. 예산 파일은 상품 ID가 키이고 정수 원화 한도가 값인 JSON 객체다.
- 고정된 1~2,000개 상품의 **완전한** 파일을 한 번에 4 MiB까지 처리한다. 한 상품이라도 사라지거나 재고·배송 조건이 불분명하면 전체 발행을 보류한다. 품절 신호를 자동으로 발행하지 않으므로 별도 철회 경로가 필요하다. 일반 `publish`는 합계가 같아도 새 관측이면 발행 번호가 증가한다. 관측 사이의 미기록 변화와 ID 재사용은 복구하지 못한다.
- 기존 카탈로그에 새로 등록할 때 `fetch seller.db 0`으로 현재 전체 가격을 받는다. 등록 직후 이미 예산 이내인 상품은 재통지하지 않는다. `pull`은 최신 번호까지 빠진 파일만 읽는다. 한 번에 최대 32회분이다. `fetch seller.db N`은 N 다음부터 최신까지 최대 32회분을 제공한다. 범위를 넘으면 보류하고 사용자가 동의한 새 등록으로 시작한다. 과거 누락은 복원되지 않는다.
- 출처와 최신 발행 번호는 호스트가 독립적으로 확인한다. 파일의 검산값은 출처 인증 기능이 없다. 같은 판매자의 여러 작업자는 한 순서로 발행한다. 외부 파일 저장이 실패하면 동일한 최신 원본을 다시 넣어 복구한다. 기존 번호의 다른 내용은 덮어쓰지 않는다. 공개 폴더의 오래된 파일은 자동 삭제하지 않는다.
- 한 기기에서 한 작업자가 전체 재확인 목록을 처리한다. 병렬 소비자나 장애 재시도는 같은 후보를 다시 받을 수 있다. 후속 처리를 안정적으로 기록한 뒤에만 `ack`를 쓴다. `withdraw`는 해당 기기 DB의 관심 내역을 지우고 재개를 막는다. 예산 파일, 복사본, 다른 기기는 별도다. 개인 DB·예산·후보·출력 로그를 판매자에게 보내지 않는다.
