# 무료 배송을 켤 때와 끌 때 웹훅 본문이 같았다

2026년 12월 26일 · [이전 배송 설정 실험](relay-hooks.ko.md) · [불시 할인](surprise.ko.md) · [판매자 실습](../docs/compare.ko.html)

**첫 도입 후보는 상품가를 유지한 채 무료 배송을 켜거나 기준을 바꾸는 매장이다.** WooCommerce 임시 매장에서 같은 상품의 결제액이 한도 안으로 새로 들어온 세 번 중 두 번은 배송 방법을 켰을 때, 한 번은 무료 배송 기준을 고쳤을 때였다. 상품 갱신 웹훅은 세 번 모두 조용했다. 이 세 번은 한 요청을 반복해 알리라는 뜻이 아니다. 판매자가 어떤 변화를 감지할 수 있는지 확인한 사례다.

## 설정만 읽으면 놓치는 경우

상품가 10만 원, 쿠폰 1만 원, 무료 배송 최소 주문액 10만 원, 기본 배송비 1만 5천 원, 한도 10만 원으로 고정했다. [최소액 판정](https://woocommerce.com/document/free-shipping/)을 쿠폰 적용 전으로 두고 무료 배송을 켜면 9만 원, 그 외에는 10만 5천 원이다. 무료 배송이 가능하면 일반 요금은 숨겼다.

[설정 저장](https://developer.wordpress.org/reference/hooks/update_option_option/)은 무료 배송 인스턴스 옵션의 변경 횟수다. [상태 전환](https://woocommerce.github.io/code-reference/hooks/hooks.html)은 `woocommerce_shipping_zone_method_status_toggled` 호출 횟수다. 웹훅은 WooCommerce가 해당 Action을 발송 대상으로 선별한 건수다. 매 단계에서 별도 Store API 장바구니로 최종 결제액을 확인했다.

| 단계 | 판매자 작업 | 설정 저장 | 상태 전환 | 상태 웹훅 | 결제액 |
|---|---|---:|---:|---:|---:|
| 0 | 켜짐, 쿠폰 적용 후 판정 | 0 | 0 | 0 | 105,000원 |
| 1 | 배송 방법 이름만 변경 | 1 | 0 | 0 | 105,000원 |
| 2 | 적용 전으로 변경 | 1 | 0 | 0 | **90,000원** |
| 3 | 같은 설정 재저장 | 0 | 0 | 0 | 90,000원 |
| 4 | 끔 | 0 | 1 | 1 | 105,000원 |
| 5 | 다시 끔 | 0 | 0 | 0 | 105,000원 |
| 6 | 켬 | 0 | 1 | 1 | **90,000원** |
| 7 | 한 PHP 요청에서 껐다가 켬 | 0 | 2 | 1 | 90,000원 |
| 8 | 적용 후로 변경 | 1 | 0 | 0 | 105,000원 |
| 9 | 끔 | 0 | 1 | 1 | 105,000원 |
| 10 | 꺼진 채 적용 전으로 변경 | 1 | 0 | 0 | 105,000원 |
| 11 | 켬 | 0 | 1 | 1 | **90,000원** |
| 12 | 상품 설명만 편집 | 0 | 0 | 0 | 90,000원 |

- **4번과 6번의 본문은 똑같았다.** `{"action":"woocommerce_shipping_zone_method_status_toggled","arg":1}`에서 1은 인스턴스 번호다. 켜짐과 꺼짐을 구분할 수 없다. [WooCommerce 11.4.1 코드](https://raw.githubusercontent.com/woocommerce/woocommerce/11.4.1/plugins/woocommerce/includes/class-wc-webhook.php)는 Action의 첫 인자를 담는다. 7번처럼 같은 요청에서 같은 인자가 반복되면 웹훅 후보가 하나만 남았다. 본문이 같다는 이유로 다음 요청까지 버리면 실제 재활성화를 놓칠 수 있다.
- **2번과 10번의 설정 변경은 같아도 결과가 달랐다.** 판매자는 [배송 방법의 `enabled`와 `settings`](https://developer.woocommerce.com/docs/apis/rest-api/v3/shipping-zone-methods/)를 함께 확인해야 한다. 이전 [설정 판독기](../optional/woo/terms_signal.php)는 두 방법이 계속 켜진 실험에만 맞는다. 해당 지역, 방법의 교체·삭제, 요금 우선순위, 쿠폰 변경도 별도로 확인한다.
- **설정 저장을 받으려면 연동 작업이 필요하다.** 기본 [웹훅 주제 검사](https://woocommerce.github.io/code-reference/files/woocommerce-includes-wc-webhook-functions.html)는 `action.update_option_woocommerce_free_shipping_1_settings`를 거절했다. 상태 전환은 [Action 주제](https://woocommerce.com/document/webhooks/) 후보가 된다. 이름 변경 등 불필요한 신호는 매장 내부에서 거르고, 공개를 허용한 변경 사실과 순번만 공유한다. 개별 주소·쿠폰·한도는 신호에 싣지 않는다.

WordPress 7.2, WooCommerce 11.4.1 임시 매장 두 개에서 13단계씩 관찰했다. 첫 회는 배송 REST 컨트롤러의 `update_fields`, 둘째는 `update_item`을 직접 호출했다. 두 결과가 일치했다. 무료 배송 기준은 [설치한 배송 방법의 설정 저장 경로](../optional/woo/relay_hooks.php)를 사용했다. 상품 웹훅은 12번에서 한 번만 발송 후보가 됐다. 총 견적 26건, 주문 0건이다. 외부 전송을 분리한 웹훅 객체로 후보와 본문을 관찰했다. 운영 매장의 인증·대기열·전송 지연·기기 표시는 측정하지 않았다.

## Shopify에서 같은 문제를 찾는 순서

[Shop 구매자 알림](https://help.shop.app/en/shop/shopping/discover/save-products-and-follow-stores)은 저장한 상품의 가격 인하와 재입고 등을 안내한다. 이 설명만으로 배송비만 변할 때의 동작을 확정할 수 없다. 아래는 판매자 앱에서 시험할 절차이며 Shopify 실측은 없다.

1. 판매자가 승인한 [배송 프로필 변경](https://shopify.dev/docs/api/admin-graphql/latest/enums/WebhookSubscriptionTopic) `profiles/update`를 받고 해당 지역의 [배송 방법](https://shopify.dev/docs/api/admin-graphql/latest/objects/DeliveryMethodDefinition)에서 `active`, `methodConditions`, `rateProvider`를 대조한다. 배송 프로필 구독에는 `read_shipping` 또는 `read_assigned_shipping` 권한이 필요하다.
2. [무료 배송 자동 할인](https://shopify.dev/docs/api/admin-graphql/latest/objects/DiscountAutomaticFreeShipping)은 별도 사례로 둔다. 승인된 할인 읽기 권한으로 `discounts/update`와 시작·종료를 확인한다. 미리 저장한 할인 시각이 되었을 때 새 웹훅이 온다고 가정하지 않는다.
3. [장바구니 배송 선택지](https://shopify.dev/docs/api/storefront/latest/objects/CartDeliveryOption)의 `estimatedCost`는 추정액이다. 같은 상품 옵션과 지역에서 승인된 최신 결제액을 독립적으로 확인한다. 판매자 앱이 받은 변경 시각과 구매자 알림이 뜬 시각을 따로 남긴다.

## 두 번째 행사 전에 정할 판정 기준

- [ ] 첫 행사에서 기존 가격 알림과 판매자의 현행 배송 알림을 모두 대조군에 포함한다. 상품가 고정, 기준만 변경, 켜기·끄기, 비활성 상태 변경, 중복, 지연, 철회, 다른 지역을 각각 시험한다.
- [ ] 두 번째 행사 전에 조회 시각과 한도를 고정한다. 같은 감시마다 개인 견적을 양쪽에서 최대 두 번 허용한다. 공개 신호 수, 설정 재조회, 개인 견적, 판매자 투입 시간을 분리한다.
- [ ] 최종 견적이 한도에 들고 동의가 유효한 동안 정확한 알림이 한 번만 뜬 건을 센다. 미확인은 따로 두고 새로 잡은 건과 잃은 건을 쌍으로 공개한다.
- [ ] 기존 경로보다 회복한 건이 잃은 건 이하이거나, 만료·철회 후 알림이 발생하면 확대를 보류한다. 운영자가 도움 없이 다음 행사에 다시 썼는지도 별도로 기록한다.

<details>
<summary>두 번째 설치의 13단계 재현과 검산</summary>

프로젝트 최상위에서 [로컬 실험 환경](../optional/woo/runtime.py)의 배포본과 임시 DB 소켓을 사용할 수 있을 때 실행한다. 운영 매장과 연결하지 않는다.

~~~sh
/usr/bin/python3 -B - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from optional.woo import runtime

route = r"""if ($role === 'check') {
    require_once __DIR__.'/relay_hooks.php';
    $i = get_option('ow_methods')['free_shipping'];
    $method = WC_Shipping_Zones::get_shipping_method($i);
    $key = 'update_option_'.$method->get_instance_option_key();
    $status = 'woocommerce_shipping_zone_method_status_toggled';
    $counts = [0, 0];
    add_action($key, static function () use (&$counts) { ++$counts[0]; }, 10, 0);
    add_action($status, static function () use (&$counts) { ++$counts[1]; }, 10, 0);
    if (!remove_action('woocommerce_webhook_process_delivery', 'wc_webhook_process_delivery', 10)
        || has_action('woocommerce_webhook_process_delivery')) throw new Exception('delivery');
    $payload = [];
    add_action('woocommerce_webhook_process_delivery', static function($w, $arg) use (&$payload) {
        $payload[] = $w->get_topic() === 'product.updated' ? 'product' : $w->build_payload($arg);
    }, 10, 2);
    foreach (['product.updated', 'action.'.$status] as $topic) {
        $w = new WC_Webhook();
        $w->set_topic($topic);
        $w->set_api_version('wp_api_v3');
        $w->set_status('active');
        if ($w->get_id() || $w->get_delivery_url() || !wc_is_webhook_valid_topic($topic)) throw new Exception('hook');
        foreach ($w->get_hooks() as $h) add_action($h, [$w, 'process']);
    }
    foreach ($input['ops'] as $op) {
        if (is_bool($op)) {
            $request = new WP_REST_Request('PUT');
            $request['zone_id'] = WC_Shipping_Zones::get_zone_by('instance_id',$i)->get_id();
            $request['instance_id'] = $i;
            $request['enabled'] = $op;
            $r = (new WC_REST_Shipping_Zone_Methods_Controller())->update_item($request);
            if (is_wp_error($r)) throw new Exception('toggle');
        } else {
            relay_edit($op, (int)wc_get_product_id_by_sku('UTC'));
        }
    }
    if (!empty($GLOBALS['wc_queued_webhooks']) || did_action('woocommerce_webhook_delivery')
        || as_has_scheduled_action('woocommerce_deliver_webhook_async')) throw new Exception('queued');
    ow_reply([wc_is_webhook_valid_topic('action.'.$key), $counts, $payload]);
}
"""
with TemporaryDirectory() as tmp:
    template = (runtime.HERE/'bootstrap.php').read_text()
    marker = "if ($role==='discovery') {"
    assert template.count(marker) == 1
    lab = Path(tmp)
    (lab/'bootstrap.php').write_text(template.replace(marker,route+marker).replace('__DIR__',repr(str(runtime.HERE))))
    runtime.HERE = lab
    with runtime.store() as ask:
        print(ask('versions'))
        sku = ask('seed', items=[{'sku':'UTC','price':100000}], before_coupon=False)['ids']['UTC']
        ops = [[], ['caption'], ['before'], ['before'], [False], [False], [True],
               [False,True], ['after'], [False], ['before'], [True], ['description']]
        for step, actions in enumerate(ops):
            valid, counts, events = ask('check',ops=actions)
            q = ask('rest',id=sku,coupon='save10')
            print(step, actions, counts, events, q['total'])
            assert valid is False
            assert counts == [int(step in (1,2,8,10)), 2 if step==7 else int(step in (4,6,9,11))]
            expected = [{'action':'woocommerce_shipping_zone_method_status_toggled','arg':1}]
            assert events == (expected if counts[1] else ['product'] if step==12 else [])
            assert q['total'] == (90000 if step in (2,3,6,7,11,12) else 105000)
        assert ask('orders') == {'count':0}
PY
~~~

</details>
