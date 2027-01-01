<?php
/**
 * One fresh local WooCommerce guest per batch. The lab child loads the Route
 * receipt helpers and the publisher checks the shop revision before and after.
 * Only public synthetic postcodes belong here. Never emit partial receipts.
 */
function ow_sprint_carts(array $samples): array {
    ow_route_cart_check(array_is_list($samples) && count($samples) >= 1 && count($samples) <= 12);
    foreach ($samples as $sample) {
        ow_route_cart_check(is_string($sample) && preg_match('/^[0-9]{5}$/D', $sample));
    }
    ow_route_cart_check(count(array_unique($samples, SORT_STRING)) === count($samples)
        && PHP_SAPI === 'cli' && defined('ABSPATH') && wp_get_environment_type() === 'local'
        && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !get_current_user_id()
        && !$_COOKIE && !$_POST && !$_GET && !WC()->session->has_session()
        && WC()->customer->get_id() === 0 && WC()->cart->is_empty());
    foreach (['HTTP_AUTHORIZATION', 'REDIRECT_HTTP_AUTHORIZATION', 'PHP_AUTH_USER', 'HTTP_COOKIE',
        'HTTP_CART_TOKEN', 'HTTP_NONCE', 'HTTP_X_WP_NONCE'] as $key) {
        ow_route_cart_check(!isset($_SERVER[$key]));
    }
    add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
    add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
    $plugins = get_option('active_plugins');
    sort($plugins, SORT_STRING);
    ow_route_cart_check($plugins === ['offerwatch-tag/offerwatch-tag.php', 'woocommerce/woocommerce.php']
        && !wp_get_mu_plugins() && !wp_using_ext_object_cache() && !is_multisite()
        && get_option('woocommerce_coming_soon') !== 'yes' && !OfferWatch\Tag\custom_rates()
        && !has_filter('woocommerce_shipping_package_hash_ignored_fields')
        && get_woocommerce_currency() === 'KRW' && wc_get_price_decimals() === 0 && wc_shipping_enabled()
        && isset(WC()->countries->get_shipping_countries()['KR'], WC()->countries->get_allowed_countries()['KR']));
    $id = 10;
    $sku = 'LOC01';
    $scope = OfferWatch\Tag\tap_scope($id);
    ow_route_cart_check($scope && $scope[0] === $id && $scope[1] === $sku
        && true === (OFFERWATCH_TAG['route'] ?? false));
    $series = $scope[2];
    $unit = ow_route_cart_product($id, $sku);
    $hook = 'internal_woocommerce_cart_item_added_from_user_request';
    ow_route_cart_check(!did_action($hook));
    $nonce = null;
    $sizes = [];
    $request = static function (string $suffix, string $sample, array $payload = []) use (&$nonce, &$sizes) {
        $r = new WP_REST_Request($payload ? 'POST' : 'GET', '/wc/store/v1/cart' . $suffix);
        if ($payload) {
            $r->set_header('Nonce', $nonce);
            $r->set_header('Content-Type', 'application/json');
            $r->set_body(wp_json_encode($payload));
        }
        $res = rest_do_request($r);
        ow_route_cart_check($res->get_status() === ($suffix === '/add-item' ? 201 : 200));
        $nonce = $res->get_headers()['Nonce'] ?? null;
        ow_route_cart_check(is_string($nonce) && $nonce !== '');
        $raw = wp_json_encode($res->get_data());
        $sizes[] = strlen($raw);
        $body = json_decode($raw, true, 64, JSON_THROW_ON_ERROR);
        ow_route_cart_check($body['errors'] === [] && $body['coupons'] === [] && $body['fees'] === []
            && !get_current_user_id() && WC()->customer->get_id() === 0);
        if ($payload) {
            ow_route_cart_address($body['shipping_address'], $sample);
            ow_route_cart_address($body['billing_address'], $sample);
        }
        return $body;
    };

    $rows = [];
    $itemKey = null;
    $previousQueries = 0;
    $end = 0;
    try {
        foreach ($samples as $i => $sample) {
            $at = ow_route_cart_ms();
            ow_route_cart_check($end <= $at && $at < $scope[3] * 1000);
            $sizes = [];
            if ($i === 0) {
                $empty = $request('', $sample);
                ow_route_cart_check($empty['items_count'] === 0 && $empty['items'] === []);
            }
            $addr = ['country'=>'KR', 'postcode'=>$sample, 'city'=>'', 'state'=>''];
            $body = $request('/update-customer', $sample, ['shipping_address'=>$addr, 'billing_address'=>$addr]);
            if ($i === 0) {
                ow_route_cart_check($body['items_count'] === 0 && $body['items'] === [] && !did_action($hook));
                $body = $request('/add-item', $sample, ['id'=>$id, 'quantity'=>1]);
            }
            // Each address update returns the recalculated cart. Check the selected
            // zone and method instance even when adjacent regions charge the same.
            [$zone, $cart] = ow_route_cart_receipt($body, $id, $sku, $sample, $unit);
            $itemKey ??= $body['items'][0]['key'];
            ow_route_cart_check($itemKey === $body['items'][0]['key'] && did_action($hook) === 1
                && OfferWatch\Tag\tap_scope($id) === $scope);
            $adds = $i === 0 ? 1 : 0;
            $current = get_num_queries();
            $queries = $current - $previousQueries;
            $previousQueries = $current;
            $end = ow_route_cart_ms();
            ow_route_cart_check($queries >= 0 && $at <= $end && $end < $scope[3] * 1000);
            $rows[] = compact('cart', 'at', 'end', 'queries', 'sizes', 'adds', 'series', 'zone', 'sample');
        }
    } finally {
        if (!get_current_user_id() && WC()->customer->get_id() === 0) WC()->session->destroy_session();
    }
    ow_route_cart_check(!get_current_user_id() && WC()->customer->get_id() === 0
        && did_action($hook) === 1 && OfferWatch\Tag\tap_scope($id) === $scope);
    // Account for boot once, and cleanup only on the final step.
    $extra = get_num_queries() - $previousQueries;
    $done = ow_route_cart_ms();
    ow_route_cart_check($extra >= 0 && $end <= $done && $done < $scope[3] * 1000);
    $last = count($rows) - 1;
    $rows[$last]['queries'] += $extra;
    $rows[$last]['end'] = $done;
    return $rows;
}
