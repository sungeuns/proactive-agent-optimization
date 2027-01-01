# 쿠폰을 다시 살펴볼 시각은 누가 알고 있을까

2026년 12월 28일 한국 시각 · [실험 계획](lantern-rescue-plan.ko.md) · [실시간 신호의 한계](lantern-flare.ko.md)

**첫 대상은 기존 쿠폰의 할인 대상 개수를 예약 파일로 바꾸는 WooCommerce 매장이다.** 판매자가 이미 승인한 예약에서 다음 확인 시각 하나를 얻고, 에이전트는 허용된 정기 확인 한 번을 그 시각으로 옮긴다. 개수 변경을 그때그때 결정하는 매장은 [실제 저장 신호](lantern-flare-adoption.ko.md)와 실패 시 재전송부터 시험한다. 미래 시각을 새로 입력하는 일을 모든 매장에 요구할 근거는 아직 없다.

## 매장 한 곳에서 시작하는 방법

1. **예약 파일과 작업 시각을 짝짓는다.** [Import Export Suite의 쿠폰 안내](https://woocommerce.com/document/import-and-export-of-woocommerce-coupons/)에 따르면 쿠폰 ID로 기존 행만 갱신하고 가져오기를 예약할 수 있다. 파일의 `limit_usage_to_x_items`는 한 번에 할인받는 상품 개수다. `usage_limit`은 쿠폰의 전체 사용 횟수다. [기본 쿠폰 API](https://developer.woocommerce.com/docs/apis/rest-api/v3/coupons/)의 현재 한도와 만료일만으로 다음 한도 변경 시각을 알 수 없다. 가져오기 예약 시각은 별도 작업 설정에서 얻는다.
2. **공개해도 되는 변화만 고른다.** 예를 들어 기존 상품별 쿠폰으로 두 개까지 할인하다가 세 개까지 늘리기로 한 경우다. 예약한 파일이 바뀔 수 있으면 승인한 버전과 다시 대조한다. 누락·빈칸 처리, 열 매핑과 대상 상품을 확인할 수 없으면 시각을 생략한다. 고객 이메일, 쿠폰 목록, 작업 실행 URL은 매장 안에 둔다. 공개를 허용한 행사에만 시간대를 명시한 재확인 시각을 덧붙인다.
3. **적용 결과는 별도로 확인한다.** 가져오기 도중 대상 행 처리가 늦거나 실패할 수 있다. 저장 훅이 실제로 호출되는지 확인하고, 원본 한도와 대조 카트가 바뀐 시각을 기록한다. 재전송 직전에도 승인과 현재 상태를 확인한다. 에이전트는 중복 신호를 합치고 동의가 살아 있을 때만 상품·수량·쿠폰·배송 포함 합계를 다시 확인한다.

이는 [유료 확장](https://woocommerce.com/products/import-export-suite-for-woocommerce/)을 이미 쓰는 매장에 대한 제안이다. 예약 정보의 자동 추출, 이 확장의 저장 훅과 실제 가져오기 지연은 검증하지 않았다.

## 첫 조회가 할인 작업 자체를 깨우는 경우

오후 8시로 가져오기를 예약했는데 8시 첫 방문자가 에이전트일 수 있다. [기본 WP-Cron](https://developer.wordpress.org/plugins/cron/)은 방문에 의존한다. [WordPress의 등록 코드](https://developer.wordpress.org/reference/functions/wp_cron/)는 기본 경로에서 요청을 종료할 때 실행할 작업을 검사한다. 에이전트가 이전 한도를 읽고 나간 뒤에야 예약 처리가 시작될 수 있다.

로컬 WordPress 7.2의 실제 훅과 예약 함수를 실행했다. 작업 목록·잠금·HTTP 함수를 대체했고 본문 읽기 위치를 직접 표시했다. 관측값은 **내부 작업 실행 요청을 시도한 순서**다. 할인 적용이나 네트워크 소요 시간을 재지 않았다.

| 모의한 조건 | 본문 읽기 전 요청 | 읽은 뒤 종료 훅의 요청 |
|---|---:|---:|
| 5초 뒤 예정 | 0 | 0 |
| 5초 경과, 잠금 없음 | 0 | 1 |
| 5초 경과, 10초 전 잠금 유지 | 0 | 0 |
| 5초 경과, 65초 전 잠금 유지 | 0 | 1 |
| 5초 경과, 방문 시 실행 꺼짐 | 0 | 0 |

같은 매장에서 조회 시각이 다른 두 방식을 비교하면 한쪽이 다른 쪽의 할인을 열어 줄 수 있다. 첫 비교에서는 [별도 시스템 예약](https://developer.wordpress.org/plugins/cron/hooking-wp-cron-into-the-system-task-scheduler/)으로 매장 작업과 에이전트 방문을 분리한다. 방문에 의존하는 매장에서는 실험군별 복제 매장에 같은 배경 방문을 재생한다. 대조 카트 조회도 방문에 포함한다.

## 기존 서비스와 겹치는 부분

- [Google Universal Cart](https://blog.google/products-and-platforms/products/shopping/black-friday-cyber-monday-shopping-tips-2026/)는 가격 하락과 재입고를 알리고 판매자 프로모션 코드도 보여 준다. [Adobe Commerce](https://experienceleague.adobe.com/en/docs/commerce-admin/marketing/communications/email-reminders/email-reminder-rules)는 장바구니나 관심 목록에 따라 쿠폰을 포함한 이메일을 보낼 수 있다. [Adobe의 12월 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)는 개인 에이전트에 대한 동의 기반 판촉도 다룬다. 이들 자료에서는 **같은 총 조회 한도에서 두 종류 상품 세 개의 배송 포함 예산을 충족한 짧은 기회를 몇 건 더 알렸는지** 확인할 수 없었다.
- [Personal Agent Protocol 로드맵](https://personalagentprotocol.org/docs/introduction)은 푸시를 아직 명세에 착수하지 않은 항목으로 분류한다. [공개 제안 22번](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22)은 요청한 가격 감시를 예로 들지만 3절은 판촉 제안을 기존 주문·예약 변경으로 제한한다. 신규 쿠폰 전달을 표준 지원 기능으로 가정할 수 없다. [1.0 명세](https://personalagentprotocol.org/docs/1.0/spec)의 429 응답 대기 시간은 재확인 희망 시각보다 우선한다.
- 첫 실증은 항상 실행되는 동의 기반 에이전트에서 진행한다. [Chrome 확장 예약](https://developer.chrome.com/docs/extensions/reference/api/alarms)은 잠든 기기를 깨우지 않고 실행이 늦어질 수 있다. [ChatGPT 예약 작업](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt)은 일회성 확인을 지원하지만 공개된 이벤트 목록에서 WooCommerce 쿠폰 변경을 직접 받는 기능은 확인하지 못했다. 두 환경에서 초 단위 할인 도달을 약속하기 어렵다.

## 시각 공개를 중단할 근거

실제 행사에서 발송 없이 먼저 비교한다. 직전 행사만으로 정한 가장 유리한 고정 점검 시각에 재전송을 더한 방식을 기준으로 삼는다. 같은 재전송과 조회 예산에서 **권장 시각 덕분에 잡은 기회에서 점검을 옮겨 놓친 기회를 뺀다.** 예고가 없는 행사와 신호가 제때 온 행사도 전체 분모에 포함한다. 예고 시각이 맞아도 이미 신호로 잡았다면 추가 이득은 0건이다.

다음 행사에서도 순증이 없거나, 매장별 준비 시간과 조회 집중 비용이 이득보다 크면 시각 공개를 확대하지 않는다. 반대로 순증이 있으면 참여 고객의 기기에서 마감 전 정확한 첫 표시와 철회 뒤 조회 여부를 확인하고, 담당자가 다음 행사를 직접 다시 연결하는지 측정한다.

<details>
<summary>예약 함수 다섯 조건 재현</summary>

연구 환경의 WordPress 7.2 배포본과 PHP 8.5.4를 사용했다. 외부 요청은 없다.

```sh
for case in future due busy old disabled; do
  CASE="$case" LD_LIBRARY_PATH="$PWD/artifacts/woo/runtime/usr/lib/x86_64-linux-gnu" \
    artifacts/woo/runtime/usr/bin/php8.5 -n <<'PHP'
<?php
require 'artifacts/woo/wordpress/wp-includes/plugin.php';
require 'artifacts/woo/wordpress/wp-includes/cron.php';
const MINUTE_IN_SECONDS=60, HOUR_IN_SECONDS=3600, DAY_IN_SECONDS=86400,
      WEEK_IN_SECONDS=604800, WP_CRON_LOCK_TIMEOUT=60;
define('DISABLE_WP_CRON', getenv('CASE') === 'disabled');
$_SERVER['REQUEST_URI'] = '/watch/';
function get_option($key) {
    $at = time() + (getenv('CASE') === 'future' ? 5 : -5);
    return [$at => ['change_limit' => []], 'version' => 2];
}
function get_transient($k) {
    return time() - match(getenv('CASE')) { 'busy' => 10, 'old' => 65, default => time() };
}
function set_transient(...$args) {}
function __($v) { return $v; }
function site_url($s) { return $s; }
function add_query_arg($k,$v,$s) { return $s; }
function wp_remote_post($url, $args) {
    echo ' ', current_action(), ' ', $url, ' blocking=', (int)$args['blocking'];
    return [];
}
function is_wp_error($r) { return false; }
add_action('init', 'wp_cron');
do_action('init');
echo getenv('CASE'), ' read';
do_action('shutdown');
echo PHP_EOL;
PHP
done
```

</details>
