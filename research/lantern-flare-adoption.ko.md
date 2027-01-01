# 쿠폰 한도가 바뀐 순간을 에이전트가 놓치지 않으려면

2026년 12월 28일 한국 시각 · WooCommerce 11.4.1 코드와 대기열 분기 검사 · 매장 시범 운영 제안

**기존 쿠폰의 할인 개수를 바꾸면 고객 정보를 보내지 않고도 에이전트를 깨울 수 있다.** 먼저 매장이 관리하는 수신처에서 쿠폰 번호로 최신 설정을 읽는다. 외부에는 판매자가 공개를 승인한 행사 식별자와 변경 순번만 제공한다. 개인 에이전트는 관심 조건과 동의 상태를 기기에서 대조한 뒤 자기 장바구니에서 현재 금액을 확인한다.

## 매장이 선택할 경로

| 방법 | 받을 수 있는 정보와 주의점 |
|---|---|
| 관리 화면에서 [웹훅의 Action 선택](https://woocommerce.com/document/webhooks/) | 동작 이름으로 `woocommerce_update_coupon`을 넣는다. [저장 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/data-stores/class-wc-coupon-data-store-cpt.php)의 첫 인자가 쿠폰 번호라서 [기본 Action 본문](https://developer.woocommerce.com/docs/apis/rest-api/v3/webhooks/)에는 동작 이름과 번호만 담긴다. 같은 매장의 비공개 쿠폰도 이 동작을 일으키므로 수신처는 매장 내부에 둔다. |
| 매장 내부 플러그인 | `woocommerce_coupon_updated_props`의 두 번째 인자에서 이번 저장으로 바뀐 속성을 검사한다. 개당 할인 대상 수는 `limit_usage_to_x_items`다. 이 훅의 첫 인자는 쿠폰 객체이므로 외부 Action 웹훅으로 그대로 연결하지 않는다. |
| 기본 `coupon.updated` | [웹훅 구현](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)이 전송 시점에 REST 응답을 만든다. [쿠폰 응답](https://developer.woocommerce.com/docs/apis/rest-api/v3/coupons/)에는 사용 허용 이메일이나 사용한 고객 ID·비회원 이메일이 들어갈 수 있다. 개인 에이전트에 원문을 전달하지 않는다. |

기존 쿠폰의 개수 제한을 풀었다가 다시 두 개로 줄이면, 두 Action 본문은 같다. 수신처는 원문이 같아도 현재 상태를 다시 읽고 승인된 조건이 실제로 달라질 때만 순번을 올린다. 새 쿠폰, 폐기, [사용 횟수 증감](perk-native.ko.md), [배송 조건과 시계에 따른 만료](relay-hooks.ko.md)는 별도 확인 대상이다.

## 왜 바뀐 횟수와 알림 횟수가 다를까

같은 요청에서 같은 인자는 한 번만 처리된다. 요청이 달라도 [비동기 예약 함수](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/wc-webhook-functions.php)는 같은 웹훅과 인자의 대기 작업이 있으면 추가 예약을 생략할 수 있다. 아래는 제공된 11.4.1 배포본의 함수를 실행한 결과다. 시계와 스케줄러 응답을 고정해 분기만 측정했다. 실제 대기 시간이나 발송 성공률을 잰 실험은 아니다.

| 스케줄러가 반환한 기존 작업 상태 | 새 예약 호출 |
|---|---:|
| 없음 또는 실행 중 | 각각 1회 |
| 1초 전부터 대기, 지금 예정, 599초 뒤 예정 | 각각 0회 |
| 600초 또는 601초 뒤 예정 | 각각 1회 |

10분은 추가 예약을 판단하는 경계다. 첫 작업은 현재 시각으로 예약된다. 한도 변경과 복원이 이미 대기 중인 한 작업에 합쳐지면 그 사이의 할인은 복원 뒤의 조회로 되찾을 수 없다. [앞선 상품 대기열 실험](nativequeue.ko.md)에서도 전송 후보 41건 중 8건이 합쳐졌다. 이 수치를 쿠폰 누락률로 적용할 수 없다.

[11.4 기본 전송 규칙](https://woocommerce.com/document/webhooks/)에서는 정규 전송의 첫 응답이 HTTP 200~302이면 성공으로 집계한다. 7회 연속 실패하면 웹훅을 비활성화한다. 이 횟수는 서로 다른 전송의 실패도 포함한다. 한 변경을 일곱 번 다시 보낸다고 기대하면 안 된다. 수신처는 서명을 검증하고 기록을 보존한 뒤 직접 204로 응답한다. 전송 성공과 개인 기기 표시는 따로 센다.

## 한 매장에서 먼저 비교할 것

1. 공개를 허용한 기존 쿠폰 하나와 상품 두 개로 시작한다. 정기 조회만, 신호 수신만, 신호 수신과 느린 정기 조회 병행을 같은 변경 시각과 카트 조건에서 비교한다. 정기 조회 시작 위치를 달리하고 행사 길이를 조회 간격보다 짧게도 길게도 둔다. 기기 재시작, 마지막 신호 유실, 한도 복원, 동의 철회도 넣는다.
2. 시험 매장의 별도 기록으로 실제 구매 조건이 맞았던 구간을 정한다. 수신한 신호 수와 무관하게 모든 유효 구간을 분모에 넣고, 해당 구간이 끝나기 전에 정확한 알림을 처음 표시한 비율을 잰다. 누락, 만료 후 표시, 중복과 철회 뒤 조회도 센다. 한 번의 변경마다 저장·예약·수신·재조회·표시 시각을 구분한다.
3. 유효 표시 한 건당 매장 조회, 중계 발행, 기기별 전달, 복구 조회를 모두 합친다. [100대 재생](lantern-turn-signal.ko.md)에서 보듯 기기 전체로 전달하면 비용이 커진다. 유효 알림을 덜 보여 주며 얻은 절감은 따로 보고한다.

[Shopify 할인 변경 주제](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic)는 `read_discounts` 권한이 필요하다. [전달 필드](https://shopify.dev/docs/apps/build/webhooks/delivery-structure)를 번호만 남기도록 줄이면 짧은 시간에 본문이 같은 후속 변경이 합쳐질 수 있다. 해당 주제에서 지원하는 변경 시각 등의 필드를 확인하고 [순서 뒤바뀜과 누락에 대비해 주기적으로 대조](https://shopify.dev/docs/apps/build/webhooks)한다.

[Adobe 발표](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools)와 [AEM 릴리스 노트](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)에서는 에이전트 방문과 과업, 판매자가 제어하는 할인 제공을 확인했다. 사용자가 자리를 비운 동안 열린 짧은 할인까지 분모에 넣은 **기한 내 유효 알림률과 한 건당 비용**의 비교 결과는 두 자료에서 확인하지 못했다. 두 지표를 함께 검증하는 것이 차별화 가설이다.

<details>
<summary>예약 경계 일곱 가지 재현</summary>

연구 환경의 WooCommerce 11.4.1 ZIP과 PHP 8.5.4를 사용한다. 아래 코드는 배포본에서 해당 함수와 네임스페이스 참조만 읽는다. 실제 웹훅을 등록하거나 전송하지 않는다.

```sh
{
cat <<'PHP'
<?php
namespace Probe;
class Queue {
    static $n;
    static function schedule_single(...$args) { ++self::$n; }
}
class_alias(Queue::class, 'Automattic\WooCommerce\Internal\Utilities\ActionSchedulerUtil');
const MINUTE_IN_SECONDS = 60;
function time() { return 2000000000; }
function apply_filters($k, $v) { return $v; }
function as_next_scheduled_action(...$args) { return $GLOBALS['pending']; }
$hook = new class { function get_id() { return 1; } };
$wc_queued_webhooks = [['webhook'=>$hook, 'arg'=>42]];
PHP
unzip -p artifacts/woo/woocommerce.zip woocommerce/includes/wc-webhook-functions.php | sed -n '11,61p'
cat <<'PHP'
foreach ([false,true,-1,0,599,600,601] as $v) {
    $pending = is_bool($v) ? $v : time()+$v;
    Queue::$n = 0;
    wc_webhook_execute_queue();
    echo json_encode([$v,Queue::$n]), "\n";
}
PHP
} | LD_LIBRARY_PATH="$PWD/artifacts/woo/runtime/usr/lib/x86_64-linux-gnu" artifacts/woo/runtime/usr/bin/php8.5 -n
```

</details>
