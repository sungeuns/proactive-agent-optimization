<?php
/** Temporary, single-use guest cart for the isolated PHP CLI lab only. */
if (PHP_SAPI !== 'cli-server' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || ($_SERVER['REMOTE_ADDR'] ?? '') !== '127.0.0.1'
    || ($_SERVER['REQUEST_URI'] ?? '') !== '/wp-json/wc/store/v1/lab-quote'
    || ($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST' || !getenv('OW_LAB_KEY')
    || !hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')
    || get_current_user_id() !== 0) {
    http_response_code(404);
    exit;
}

function native_check($ok): void {
    if (!$ok) throw new RuntimeException('Hold');
}

function native_now(): int {
    return (int)floor(microtime(true)*1000);
}

function native_input(): array {
    foreach (['HTTP_COOKIE','HTTP_AUTHORIZATION','HTTP_CART_TOKEN','HTTP_NONCE','HTTP_X_WP_NONCE'] as $header) {
        native_check(!isset($_SERVER[$header]));
    }
    native_check(($_SERVER['CONTENT_TYPE'] ?? '') === 'application/json' &&
        ($_SERVER['CONTENT_LENGTH'] ?? 0) <= 256);
    $raw = file_get_contents('php://input');
    $q = json_decode($raw, true, 4, JSON_THROW_ON_ERROR);
    native_check(is_array($q) && array_is_list($q) && count($q) === 7 && wp_json_encode($q) === $raw);
    native_check($q[0] === 'q1' && is_string($q[1]) && preg_match('/^WX-10[1-8]$/D', $q[1]));
    native_check(array_slice($q, 2, 3) === ['KR','63122',1]);
    native_check(is_string($q[5]) && preg_match('/^[0-9a-f]{24}$/D', $q[5]));
    native_check(is_int($q[6]) && $q[6] > 0);
    return $q;
}

function native_amounts(string $sku): array {
    $id = wc_get_product_id_by_sku($sku);
    native_check(is_int($id) && $id > 0);
    $nonce = null;
    $dispatch = static function(string $path, ?array $data = null) use (&$nonce): array {
        $req = new WP_REST_Request(is_null($data) ? 'GET' : 'POST', '/wc/store/v1/'.$path);
        if (!is_null($data)) {
            $req->set_header('Nonce', $nonce);
            $req->set_header('Content-Type', 'application/json');
            $req->set_body(wp_json_encode($data));
        }
        $res = rest_do_request($req);
        native_check($res->get_status() === ($path === 'cart/add-item' ? 201 : 200));
        $headers = $res->get_headers();
        $nonce = $headers['Nonce'] ?? null;
        native_check(is_string($nonce) && $nonce !== '' && !empty($headers['Cart-Token']));
        $doc = json_decode(wp_json_encode($res->get_data()), true, 64, JSON_THROW_ON_ERROR);
        native_check($doc['errors'] === [] && $doc['coupons'] === []);
        return $doc;
    };
    $empty = $dispatch('cart');
    native_check($empty['items'] === [] && $empty['items_count'] === 0);
    native_check(WC()->customer->get_id() === 0 && WC()->session);
    $addr = ['country'=>'KR','postcode'=>'63122','state'=>'','city'=>''];
    $state = $dispatch('cart/update-customer', ['billing_address'=>$addr, 'shipping_address'=>$addr]);
    native_check($state['items'] === [] && $state['items_count'] === 0);
    $cart = $dispatch('cart/add-item', ['id'=>$id, 'quantity'=>1]);
    foreach ([$state, $cart] as $doc) {
        native_check($doc['shipping_address']['country'] === 'KR' &&
            $doc['shipping_address']['postcode'] === '63122');
    }
    native_check(count($cart['items']) === 1 && $cart['items_count'] === 1);
    $item = $cart['items'][0];
    native_check($item['id'] === $id && $item['sku'] === $sku && $item['quantity'] === 1);
    native_check($item['backorders_allowed'] === false && $item['show_backorder_badge'] === false);
    $limits = $item['quantity_limits'];
    native_check(is_int($limits['minimum']) && is_int($limits['maximum']) &&
        $limits['minimum'] <= 1 && $limits['maximum'] >= 1);
    native_check($cart['needs_shipping'] === true && $cart['has_calculated_shipping'] === true);
    native_check(count($cart['shipping_rates']) === 1);
    $rates = array_values(array_filter($cart['shipping_rates'][0]['shipping_rates'],
        static fn($r) => $r['selected'] === true));
    $t = $cart['totals'];
    native_check(count($rates) === 1 && $rates[0]['price'] === $t['total_shipping']);
    native_check($t['currency_code'] === 'KRW' && $t['currency_minor_unit'] === 0);
    foreach (['total_tax', 'total_fees', 'total_discount'] as $field) native_check($t[$field] === '0');
    native_check($t['total_items'] === $item['totals']['line_total'] &&
        $t['total_items'] === $item['prices']['price']);
    $amounts = [];
    foreach (['total_items','total_shipping','total_price'] as $field) {
        native_check(is_string($t[$field]) && preg_match('/^(0|[1-9][0-9]{0,10})$/D', $t[$field]));
        $amounts[] = (int)$t[$field];
    }
    native_check($amounts[0] > 0 && $amounts[0] + $amounts[1] === $amounts[2]);
    return $amounts;
}

header_register_callback(static function() {
    foreach (['Set-Cookie','Cart-Token','Nonce','Cart-Hash','X-WP-Nonce'] as $name) header_remove($name);
    header('Cache-Control: private, no-store');
    header('Content-Type: application/json');
});
$status = 400;
$result = ['q1', 'hold'];
try {
    $q = native_input();
    $status = 408;
    $left = $q[6] - native_now();
    native_check($left > 0 && $left <= 10000);
    $status = 502;
    try {
        $amounts = native_amounts($q[1]);
    } finally {
        if (WC()->session) WC()->session->destroy_session();
    }
    $stamp = native_now();
    $status = 408;
    native_check($stamp < $q[6]);
    $result = ['q1', $q[1], 'KRW', ...$amounts, true, $stamp, $q[5]];
    $status = 200;
} catch (Throwable $error) {
    // Keep the bounded hold payload. No exception, address or token crosses the boundary.
}
http_response_code($status);
echo wp_json_encode($result);
exit;
