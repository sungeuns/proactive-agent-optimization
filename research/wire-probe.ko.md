# 예약 할인을 저장할 때 가격이 언제 일치하는지 확인하기

[OfferWatch Wire 단일 PHP 파일](../woocommerce/offerwatch-wire/offerwatch-wire.php)은 지정한 단순 상품 하나의 저장 콜백에서 상품 객체 가격과 WordPress 가격 메타데이터를 비교한다. 요청이 끝날 때 마지막 콜백의 객체 가격과 메타데이터를 다시 비교한다. 결과에는 비교 횟수와 일치 여부만 남긴다.

## 비공개 시험 매장에 연결

1. 이미 `WP_ENVIRONMENT_TYPE`을 `local` 또는 `staging`으로 명시한 WordPress 단일 사이트를 쓴다. 운영 사이트의 환경 설정을 바꾸지 않는다. 비공개 시험용 단순 상품 하나를 고른다.
2. 해당 시험 매장의 `wp-config.php`에서 WordPress 로드 전에 `define( 'OFFERWATCH_WIRE_PRODUCT', 11 );`을 둔다. 11은 예시다. 문자열이나 배열을 쓰면 비활성화된다.
3. [시험 매장용 설치 안내](../pilot/wire.ko.md)에 따라 `OfferWatch-Wire.zip`을 일반 플러그인으로 설치하고 활성화한다. 개발자가 직접 관리하는 경우에는 `offerwatch-wire.php` 파일 하나를 `wp-content/mu-plugins/` 바로 아래에 두는 방법도 있다. 두 방법 중 하나만 쓴다.
4. 기존 WP-CLI 작업이 실행되는 터미널의 표준 오류 출력을 확인한다. 관리자 화면에서 저장하거나 웹 요청으로 예약 작업이 실행될 때는 아래 로컬 액션에 디버거를 연결한다. 다음 정상 편집 요청, 예정된 시작 작업, 종료 작업을 관찰한다. 진단 도구가 작업을 만들거나 예약을 앞당기지는 않는다.
5. 실험 후 일반 플러그인은 비활성화해 제거한다. 직접 배치했다면 해당 PHP 파일을 제거한다. 두 경우 모두 선택 상수를 제거한다. WordPress는 일반 플러그인 활성화 목록을 갱신한다. 관측 도구 자체는 테이블이나 옵션, 로그 파일을 만들지 않는다.

일반 HTTP 응답과 관리자 화면에는 출력하지 않는다. WP-CLI 외의 요청은 같은 프로세스 안에서 `offerwatch_wire_probe` 액션으로만 집계를 전달한다. 예를 들어 시험 매장의 개발용 플러그인에 다음 리스너를 연결하고 함수 안에 디버거 중단점을 놓는다. 다른 터미널에서 WP-CLI를 실행해 이전 요청의 결과를 조회할 수는 없다.

```php
add_action( 'offerwatch_wire_probe', static function ( array $report ) {
    $status = $report['final']; // 이 줄에서 $report를 확인한다.
} );
```

## 결과 읽기

```json
{"format":"offerwatch-wire-1","updates":1,"starts":1,"ends":0,"differed":1,"unknown":0,"final":"match"}
```

- `updates`는 대상 상품의 `woocommerce_update_product` 호출 수다. `starts`와 `ends`는 각각 예약 시작·종료 액션 안에서 관측된 호출 수다. 요청 하나에 여러 저장이 있으면 합쳐서 한 번만 출력한다.
- `differed`는 콜백 우선순위 100에서 객체의 `get_price('edit')`와 `get_post_meta(..., '_price', false)`의 단일 금액이 달랐던 횟수다. `unknown`은 값이 없거나 여러 개거나 숫자로 비교할 수 없었던 횟수다. 문자열 소수점 뒤의 불필요한 0은 무시한다.
- `final`은 WordPress `shutdown`에서 마지막 콜백의 객체 가격과 그때 읽은 메타데이터를 비교한 결과다. `match`, `mismatch`, `unknown` 중 하나다. 예시처럼 콜백 때 불일치하고 종료 시 일치하면, 콜백에서 즉시 다시 읽은 값만으로 전송 여부를 결정하는 로직을 점검한다. 여러 번 편집한 요청의 마지막 일치만으로 앞선 편집이 각각 반영됐다고 볼 수 없다.

선택 상품 갱신이 없으면 보고도 없다. 무출력은 일치 판정이 아니다. 메타데이터는 WordPress 캐시와 필터가 반영된 읽기 값이며 원시 DB 행을 직접 검사하지 않는다. 표시 가격·결제액·재고·실제 웹훅 전송도 측정하지 않는다. 플러그인은 저장·예약·외부 전송·파일 기록을 하지 않는다. 별도로 연결한 리스너와 호스트의 표준 오류 수집 정책은 확인한다.

## 격리 매장 실측

일반 플러그인 경로도 별도 임시 매장에서 확인했다. `OfferWatch-Wire.zip`이 로컬 소스로 만든 패키지와 바이트 단위로 같은지 확인한 뒤 `wp-content/plugins/`에 압축을 풀고 WordPress의 `activate_plugin()`을 실행했다. 다음 요청에서 가상 상품에 즉시 할인을 저장하자 `updates=1`, `differed=0`, `unknown=0`, `final=match` 한 건이 나왔다. `deactivate_plugins()`를 실행한 뒤 또 다른 요청에서 정상가로 되돌렸다. 상품 갱신 콜백이 한 번 실행되고 저장값도 바뀌었지만 관측 결과는 0건이었다. 웹 관리자 화면의 파일 업로드는 시험하지 않았다.

WordPress 7.2와 WooCommerce 11.4.1을 별도 로컬에 설치하고 이 파일을 `mu-plugins`에 넣었다. 가상 상품 생성 뒤 서로 다른 PHP 요청에서 정상 저장과 실제 Action Scheduler 시작·종료 작업을 실행했다. 외부 HTTP는 차단했고 주문은 0건이었다. 결과는 로컬 액션에서 수집했다.

| 요청 | 대상 갱신 | 콜백 불일치 | 종료 시 비교 |
|---|---:|---:|---|
| 아무 상품도 저장하지 않음, 다른 상품만 변경 | 0 | — | 보고 없음 |
| 값 변경 없이 다시 저장 | 1 | 0 | 일치 |
| 한 요청 안에서 설명 두 번 변경 | 2 | 0 | 한 건으로 보고, 일치 |
| 정상가 변경, 미래 할인 예약 저장 | 각각 1 | 0 | 각각 일치 |
| 예약 할인 시작 | 1 | 1 | 일치 |
| 예약 할인 종료 | 1 | 1 | 일치 |

미판정은 0건이었다. 이 판본의 `wc_apply_sale_state_for_product()`는 상품을 저장한 뒤 `_price`를 별도로 갱신한다. 이 결과는 해당 순서와 일치한다. 실제 WP-CLI 배포본의 출력은 시험하지 않았다. PHP CLI에서 `WP_CLI` 상수와 훅을 모사해 표준 오류의 한 줄 출력 및 무출력 조건을 별도로 확인했다.

[단위 검사](../tests/test_wire_probe.py)는 PHP CLI를 사용한다. [매장 재현 코드](../optional/wire_probe.py)는 고정된 WordPress·WooCommerce 압축 파일과 PHP·MariaDB가 있는 연구 환경에서만 돌린다. `--plugin`은 저장소 루트 또는 `artifacts/`의 배포 ZIP을 사용한다. 인수를 생략하면 단일 PHP 파일을 직접 배치한다. 재현 코드는 임시 매장을 새로 만들고 그 안의 가상 상품을 변경한 뒤 폐기한다. 기존 매장 주소나 DB를 받지 않는다.

```sh
python3 -B -m unittest discover -s tests -p 'test_wire_probe.py'
python3 -B -m optional.wire_probe --plugin
python3 -B -m optional.wire_probe
```
