# 할인 적용 직후, 매장은 언제 비서를 깨울 수 있을까

2026년 12월 30일 UTC · [첫 조회 시점 실험 계획](catch-renew-phase-plan.ko.md) · [비서 화면 검산](../docs/renew-evidence.ko.html)

**첫 매장에서는 이미 쓰는 상품 변경 웹훅과 시험용 장바구니 하나로 시작하세요.** 같은 상품의 가격을 한 번 낮춘 뒤, 배송 포함 가격이 실제로 바뀐 시각과 비서가 변경을 알게 된 시각을 따로 기록합니다. 웹훅이 늦는다면 매장 내부에서 가격 적용을 확인한 직후 공통 신호를 내는 방법을 시험합니다.

[격리 매장 코드](../optional/catch_renew_dispatch.php)는 시작일을 실험 기준보다 15초 앞에 두고 할인가를 미리 저장합니다. 이번 [시점 비교](catch-renew-phase-plan.ko.md)는 기준 시각에서 160ms 뒤 같은 변경을 공개하는 조건입니다. 실제 예약 작업과 인터넷을 거친 웹훅이 160ms 안에 끝났다는 근거로 쓸 수 없습니다.

## 판매자가 선택할 경로

| 매장에 있는 자료 | 바로 할 수 있는 일 | 놓칠 수 있는 변화 |
|---|---|---|
| [Google 상품 파일의 할인 기간](https://support.google.com/merchants/answer/6324460?hl=en) | 시간대까지 명시하고 비서가 확인할 후보 시각을 정합니다. | 관리자가 저장한 일정과 실제 적용 사이의 지연, 연기, 취소가 있습니다. [격리 매장 5곳](woo-start-fields.ko.md)에서는 예약·연기 20건의 시작 시각이 공개 HTML·JSON-LD·Store API에 한 번도 나타나지 않았습니다. |
| [WooCommerce 상품 변경 웹훅](https://woocommerce.com/document/webhooks/) | 기존 수신 서버에서 상품과 옵션을 확인하고 승인된 품목만 다시 읽습니다. 저장 때 보내는 연결 확인 요청은 제외합니다. | 같은 상품을 연달아 바꾸면 중간 정상가가 사라질 수 있습니다. [기존 임시 매장 실험](catch-renew-hook.ko.md)에서 두 저장을 모아 전송했을 때 26건이 16건으로 줄었고, 현재 가격만으로 재할인 10건을 모두 놓쳤습니다. |
| 매장 내부의 상품별 작업과 가격 변경 기록 | 상품 변경 후보를 모아 저장 요청이 끝난 뒤 별도 요청에서 공개 가격·재고를 대조합니다. [기존 Pulse](../woocommerce/offerwatch-pulse/offerwatch-pulse.php)는 로컬 시험에서 재조회할 대상을 표시합니다. | Pulse에는 독립 타이머가 없습니다. 배송비·쿠폰·추가비가 달라져도 상품이 그대로일 수 있습니다. [별도 비용 실험](bell-hooks.ko.md)에서 총액 변경 21회 중 상품 저장만으로 감지한 것은 2회였습니다. |

## 예약과 전송 사이의 두 대기열

[WordPress의 기본 WP-Cron](https://developer.wordpress.org/plugins/cron/)은 페이지 요청 때 기한을 확인합니다. [Action Scheduler](https://actionscheduler.org/)는 기본적으로 매분 실행을 시도합니다. 실행 예정일은 작업을 가져갈 수 있는 가장 이른 시각입니다. 실제 매장에서 [WooCommerce → 상태 → 예약 작업](https://woocommerce.com/document/understanding-the-woocommerce-system-status-report/scheduled-actions/)을 열고 상품별 할인 적용과 웹훅 발송의 실행 기록을 따로 확인하세요.

아래 동작은 [실험 환경](../optional/woo/bootstrap.php)의 WordPress 7.2와 WooCommerce 11.4.1에 해당합니다. 위 운영 문서는 확인일 기준이며 다른 버전과 확장 기능에서는 해당 코드를 확인해야 합니다.

- [할인 적용 코드](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-product-functions.php)에서 상품별 `wc_product_start_scheduled_sale`은 시각과 가격을 다시 확인하고 조건에 따라 즉시 종료합니다. 이미 이 경로에서 처리한 상품은 일일 보완 작업의 `wc_after_products_starting_sales`에 잡히지 않을 수 있습니다. 적용 함수는 상품 저장 뒤에도 `_price`와 가격 조회표를 갱신합니다. 저장 훅만 보고 할인 확정을 선언하기에는 이릅니다.
- [상품 갱신 처리](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)는 한 요청 안에서 같은 인수의 반복 처리를 거릅니다. [기본 비동기 발송](https://github.com/woocommerce/woocommerce/blob/11.4.1/plugins/woocommerce/includes/wc-webhook-functions.php)은 같은 웹훅과 상품 인수로 가까운 대기 작업이 있으면 추가 예약을 건너뜁니다. 실제 전송 때 본문을 만듭니다. 발송 번호로 행사 횟수를 세면 중간 변화를 복원할 수 없습니다.

**예약 분기만 직접 검사했습니다.** 고정된 배포본의 PHP 함수에 [예약 조회 반환값](https://actionscheduler.org/api/)만 모의로 넣었습니다. 아래 숫자는 실제 발송이나 지연 측정치가 아닙니다.

| 같은 웹훅·상품에 대해 반환된 상태 | 없음 | 실행 중 | 60초 지난 대기 | 60초 뒤 대기 | 660초 뒤 대기 |
|---|---:|---:|---:|---:|---:|
| 새 예약 함수 호출 | 1 | 1 | 0 | 0 | 1 |

따라서 일괄적으로 10분마다 한 번만 전달된다고 가정하면 틀립니다. 수신 측에서는 같은 변경을 두 번 받은 경우와 서로 다른 변경이 한 번에 합쳐진 경우를 모두 점검하세요.

## 첫 매장 한 곳에서 측정할 값

1. **매장**은 공개가 허용된 한 옵션을 고르고 수량·배송 구역·쿠폰을 고정합니다. 할인 전 마지막 정상가 확인과 할인 후 첫 확정가 확인 시각을 모두 남깁니다. 실제 전환은 두 관측 사이에 있습니다. [공개 상품](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/)과 [시험 세션의 장바구니](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/cart/)에서 총액, 배송비와 재고를 확인합니다. 이 관찰용 조회는 별도 비용으로 셉니다.
2. **연동 담당자**는 매장 안에서 변경 순번을 부여하고 상품 묶음·순번·관찰 시각·다시 읽을 기한만 공통 게시합니다. 게시와 수신 시각을 각각 남깁니다. 같은 순번은 한 번만 소비하고 비어 있는 순번은 재조회합니다. 과거 정상가를 입증할 기록이 없으면 재할인 여부는 미확인입니다. 원본 웹훅과 고객 정보는 공개하지 않습니다.
3. **비서**는 관심과 동의를 기기에서 판단하고 표시 직전에 해당 조건의 총액을 검산합니다. 적용 확인, 공통 게시, 비서 수신, 첫 확인 요청, 화면 표시와 소거까지 분리해 기록합니다. 정확한 적용 시각을 모르면 앞의 관측 구간을 사용해 지연 범위를 보고합니다. 이미 마감된 건도 분모에 남깁니다.

<details>
<summary>프로젝트 루트에서 예약 분기 5건 재현</summary>

[격리 설치 경로](../optional/woo/runtime.py)에 고정 패키지와 PHP 8.5가 있는 Linux 환경에서 실행합니다. 예약과 전송을 외부로 보내지 않습니다. 출력은 차례대로 1, 1, 0, 0, 1입니다.

```sh
W=artifacts/woo
LD_LIBRARY_PATH="$W/runtime/usr/lib/x86_64-linux-gnu" "$W/runtime/usr/bin/php8.5" -n <<'PHP'
<?php
namespace Automattic\WooCommerce\Internal\Utilities {
    class ActionSchedulerUtil {
        static function schedule_single(...$args) { $GLOBALS['count']++; }
    }
}
namespace {
    define('ABSPATH', __DIR__);
    define('MINUTE_IN_SECONDS', 60);
    function add_action(...$args) {}
    function apply_filters($key, $default, ...$args) { return $default; }
    function as_next_scheduled_action(...$args) { return $GLOBALS['next']; }
    require 'artifacts/woo/wordpress/wp-content/plugins/woocommerce/includes/wc-webhook-functions.php';
    $hook = new class { function get_id() { return 1; } };
    foreach ([false, true, time()-60, time()+60, time()+660] as $next) {
        $count = 0;
        $wc_queued_webhooks = [];
        wc_webhook_process_delivery($hook, 2);
        wc_webhook_execute_queue();
        echo $count, PHP_EOL;
    }
}
PHP
```

</details>
