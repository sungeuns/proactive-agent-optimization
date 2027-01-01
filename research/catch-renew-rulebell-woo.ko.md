# RuleBell · 매장에서 실제 적용한 주문 규칙과 비서의 판단 맞추기

퀸과 싱글을 두 개씩 장바구니에 담으려 한다. 각 옵션 상한이 2개로 보여도 두 옵션 합계가 3개로 제한돼 있으면 원하는 조합을 담을 수 없다. 이 실험에서는 [로컬 판매자 정책](../tools/offerwatch_renew_rulebell_policy.php)의 같은 수량 판정 함수를 Store API와 [WP-CLI 추출기](../tools/offerwatch_renew_rulebell_woo.php)가 사용한다. 비서에는 두 단가와 가능한 조합을 전달한다.

## 판매자와 비서가 주고받는 값

`11`은 OW-Q 한 개와 OW-S 한 개, `21`은 OW-Q 두 개와 OW-S 한 개다. SKU 순서는 OW-Q, OW-S로 고정한다. 각 수량은 1~2개다. 아래는 두 옵션 모두 충분한 별도 재고가 있을 때의 예다.

| 로컬 정책 | Store API 옵션별 상한 | 추가 조건 | 가능한 조합 |
| --- | --- | --- | --- |
| two | 2, 2 | 없음 | 11, 12, 21, 22 |
| q1 | 1, 2 | 없음 | 11, 12 |
| s1 | 2, 1 | 없음 | 11, 21 |
| sum3 | 2, 2 | 합계 최대 3개 | 11, 12, 21 |
| unknown | 2, 2 | 다른 카트 콜백이 퀸을 한 개로 제한 | 미상 |

`sum3`의 한 예시는 다음과 같다.

```json
{"skus":["OW-Q","OW-S"],"units":[96000,97000],"allowed":["11","12","21"]}
```

- 숫자 상한은 Store API가 계산한 상한을 낮추는 데만 사용한다. 원래 상품 폼의 수량 입력 필터는 바꾸지 않는다.
- 재고와 모든 유효 선점을 따로 확인한다. 두 옵션이 같은 재고를 쓰면 요청의 합계를 공통 잔량과 비교한다. 독립 재고이거나 한쪽만 부모 재고를 쓰면 각각 비교한다.
- 정확히 가능한 조합이 없으면 `allowed: []`와 두 단가를 보낸다. 판정할 수 없으면 `allowed: null`과 `units: [null,null]`을 보낸다. 이때 비서는 알림을 보류하고 필요하면 장바구니에서 따로 확인한다.
- 재고 관리 번호, 보유량, 선점 원본, 주문, 고객, 정책 이름, 배송지, 예산은 응답에서 제외한다. 연속 관측으로 일부 제약을 추정할 가능성은 남는다. [비서의 계산](../tools/offerwatch_renew_twinbell_choices.py)은 요청 수량, 배송비와 예산을 로컬에서 적용한다.

## 로컬 실행 조건

외부 HTTP를 막은 WordPress `local` 환경에서 CLI로만 정책을 활성화할 수 있다. 이 도구는 설치형 플러그인이나 일반 WooCommerce 확장 지원을 제공하지 않는다. [매장 실험](../optional/catch_renew_rulebell_store.php)은 매번 상품 자료·판매자·카트 각각의 격리 프로세스에 같은 정책을 먼저 설정한다.

폐기용 로컬 복제 매장에 두 옵션을 준비했다면, 신뢰하는 판매자만 제어하는 디렉터리에 두 RuleBell PHP 파일과 [TwinBell 원본 조회 코드](../tools/offerwatch_renew_twinbell_woo.php)를 함께 둔다. 배포본에서는 마지막 파일의 이름이 `twinbell.php`다. 아래 코드는 같은 디렉터리의 실험용 `merchant.php` 예시다. 실제 매장에 설치하거나 공개 웹 경로에 두지 않는다.

```php
<?php
WP_CLI::add_hook('after_wp_load', static function () {
    require_once __DIR__ . '/offerwatch_renew_rulebell_policy.php';
    rulebell_policy('q1');
});
```

```sh
wp --require=/absolute/path/merchant.php eval-file /absolute/path/offerwatch_renew_rulebell_woo.php read OW-Q OW-S
```

정책은 위 호출의 로컬 프로세스에만 적용된다. 다른 카트 서버가 같은 정책을 사용한다는 증거는 이 호출만으로 얻을 수 없다. 사전 정책 없이 추출기만 실행하면 미상을 반환한다. 이미 초기화된 CLI에서는 `rulebell_lookup('OW-Q','OW-S')` 또는 새로 읽은 두 옵션으로 `rulebell_read($q,$s)`를 사용할 수 있다.

## 확인 방식과 한계

- Store API에서 옵션 상한, 항목 추가, 수량 변경, 최종 카트 오류를 담당하는 네 훅을 확인한다. 허용된 콜백의 우선순위와 인수 수도 일치해야 한다. 다른 수량·카트 필터가 검사 대상 훅에 같이 있으면 보류한다. 읽는 동안 판매자 필터를 해제하지 않는다. 음성 대조군인 `unknown`의 추가 제약은 측정용 별도 콜백이며 신뢰 목록에 넣지 않았다.
- [TwinBell](catch-renew-twinbell-woo.ko.md)의 공개 여부, 옵션 속성, 단가, 관리 방식, 원본 조회 검사에 같은 정책이 두 번의 조사 동안 유지되는지 확인하는 절차를 더했다. 비로그인 새 카트, 과세 꺼짐, 정수 원화 단가 1~30,000,000원과 표준 재고 저장소를 가정한다.
- 추출기는 주문이나 카트를 만들지 않는다. 읽기 중 WordPress 쿼리 필터에서 기본 조회문 외 SQL을 차단한다. 부팅·별도 연결·외부 캐시의 부작용을 모두 통제하지는 못한다. 알지 못하는 경로에서 동작하는 확장, 다른 프로세스의 정책 불일치, 확인 직후 선점 경쟁은 남는다. 실제 사용자 안내 전에는 선택한 수량과 배송을 포함한 최신 조건을 확인해야 한다.

## 독립 검증

[검증 코드](../tests/test_catch_renew_rulebell_woo.py)의 첫 명령은 PHP 모의 검사다. 두 번째는 저장소의 로컬 WooCommerce 패키지와 임시 MariaDB 소켓을 사용해 폐기용 매장을 만들고, 격리 여부를 확인한 뒤에만 상품과 비회원 카트를 만든다. 외부 매장 연결이나 결제는 없다.

```sh
python3 -B -S -m unittest tests.test_catch_renew_rulebell_woo.Offline
RULEBELL_WOO_LIVE=1 python3 -B -S -m unittest tests.test_catch_renew_rulebell_woo.LocalShop
```

**격리 매장**에서 WordPress 7.2, WooCommerce 11.4.1, PHP 8.5를 사용했다. 퀸은 96,000원에 5개, 싱글은 97,000원에 6개로 설정했다. 정책 없이 실행하면 미상, 미리 q1을 활성화하면 11·12만 반환했다. 한 프로세스에서 two → q1 → s1 → sum3 → unknown → two 순으로 바꿔 각 결과를 확인했다. 추가 필터 9개를 하나씩 우선순위 0에 넣으면 전부 미상으로 보류하고 해당 필터를 유지했다. 마지막 필수 콜백 한 개를 제거해도 보류했다.

같은 매장에서 Store API의 CartController를 호출했다. sum3에서 퀸 2개와 싱글 1개를 담은 뒤 싱글을 하나 더 추가하거나 기존 항목을 2개로 바꾸면 모두 `400 / rulebell_quantity`로 거절되고 카트는 2·1을 유지했다. two로 바꾸면 2·2로 변경됐다. 그 상태에서 수량을 건드리지 않고 sum3 → unknown → two로 바꾸자 최종 카트 검사가 차례로 `rulebell_quantity`, `rulebell_foreign`, 오류 없음으로 달라졌다.

**모의 검사**는 독립 재고 잔량 25가지와 공유 잔량 5가지를 위 여섯 차례 정책에 적용했다. 원본·배포 파일 배치별로 조합표 180건을 생성하고 결과가 같은지 확인했다. 네 수량 요청씩 720번 기존 비서 함수와 대조했고 추가·누락·우선순위·인수 수 변경 24건을 모두 거부했다. 이는 같은 규칙을 다른 잔량에서 반복 시험한 결과다. 사용자 효과나 시장 채택률은 측정하지 않았다. 알림 및 장바구니 본 실험은 [별도 사전 계획](catch-renew-rulebell-plan.ko.md)에 정리했다.
