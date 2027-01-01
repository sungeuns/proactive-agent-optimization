<?php
// Offline CLI. Real WP hook/request classes, Select and Sprint. Fake only the
// merchant, price evidence, clock, shipping rates and REST callback bodies.
namespace OfferWatch\NextSale {
    function evidence($product) { return ['product' => $product->get_id()]; }
}
namespace OfferWatch\Settle {
    function microtime($as_float) { return 1700000000.0; }
}
namespace {
    if (PHP_SAPI !== 'cli' || defined('ABSPATH') ||
        !preg_match('~^/tmp/ow-settle-hook-[a-zA-Z0-9_-]+$~D', getcwd())) exit(1);
    define('ABSPATH', getcwd() . '/');
    foreach (['plugin', 'class-wp-http-response', 'class-wp-rest-request',
        'class-wp-rest-response', 'class-wp-error'] as $file) {
        require ABSPATH . $file . '.php';
    }
    $case = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
    $user = $case['user'] ?? 0;
    $log = [];
    $merchant_fee = $case['fee'] ?? 0;
    $pending = [];
    $where = 'before';
    if (!isset($case['off'])) define('OFFERWATCH_SETTLE', $case['mode'] ?? 'guard');
    define('OFFERWATCH_PACKING', $case['ids'] ?? [11, 12]);
    function absint($value) { return abs((int) $value); }
    function wp_get_environment_type() { return $GLOBALS['case']['env'] ?? 'local'; }
    function is_multisite() { return $GLOBALS['case']['multi'] ?? false; }
    function get_current_user_id() { return $GLOBALS['user']; }
    class WC_Product {
        function __construct(private int $id) {}
        function get_id() { return $this->id; }
    }
    function wc_get_product($id) { return new WC_Product($id); }
    class WC_Shipping_Rate {
        function get_id() { return 'flat_rate:1'; }
        function get_cost() { return '2500'; }
    }
    $dir = __DIR__ . '/../../woocommerce';
    // Deliberately register these in reverse order to check hook priorities.
    require $dir . '/offerwatch-settle/offerwatch-settle.php';
    if (empty($case['no_select'])) require $dir . '/offerwatch-select/offerwatch-select.php';
    require $dir . '/offerwatch-sprint/offerwatch-sprint.php';
    // Alter an otherwise successful Select response immediately before Settle.
    if (isset($case['tamper']) || isset($case['interleaved'])) {
        add_filter('rest_request_before_callbacks', static function($pre) use ($case, &$log, &$merchant_fee, &$pending) {
            $change = static function($res) use ($case, &$change, &$log, &$merchant_fee, &$pending) {
                remove_filter('rest_request_after_callbacks', $change, PHP_INT_MAX);
                // Simulate an edit that starts after panel creation and completes
                // before the final snapshot. No DB or checkout in this fixture.
                if (isset($case['interleaved'])) {
                    $pending = [11 => 1700000000100];
                    $log[] = ['start', 11];
                    $merchant_fee = $case['interleaved'];
                    $pending = [];
                    $log[] = ['committed', 11, $merchant_fee];
                    return $res;
                }
                $headers = $res->get_headers();
                $data = $res->get_data();
                $edit = $case['tamper'];
                if ('offers' === $edit) {
                    $data['extensions']->{'offerwatch-packing'}['offers'] = ['bad'=>true];
                    $res->set_data($data);
                } elseif ('duplicate' === $edit) {
                    $headers['x-offerwatch-rates'] = $headers['X-OfferWatch-Rates'];
                } else {
                    $headers[$edit] = str_repeat('e', 32);
                }
                $res->set_headers($headers);
                return $res;
            };
            add_filter('rest_request_after_callbacks', $change, PHP_INT_MAX);
            return $pre;
        }, 35);
    }
    add_filter('offerwatch_packing_krw', static function($fee, $p) use (&$log, &$merchant_fee) {
        $log[] = ['fee', $p->get_id()];
        return 11 === $p->get_id() ? $merchant_fee : 0;
    }, 10, 2);
    if (empty($case['no_provider'])) {
        add_filter('offerwatch_settle_snapshot', static function($base, $ids) use (&$log, &$where, $case, &$pending) {
            $log[] = [$where, $ids, $base];
            $value = array_key_exists($where, $case) ? $case[$where] : $pending;
            if ('throw' === $value) throw new RuntimeException('fixture');
            if (is_array($value) && empty($case['unversioned'])) {
                $changed = 'after' === $where && isset($case['interleaved']) && empty($case['freeze']);
                $value += ['_rev' => $changed ? 2 : 1];
            }
            return $value;
        }, 10, 2);
    }
    $list = !empty($case['list']);
    $nonce = str_repeat('d', 32);
    $request = new WP_REST_Request($case['method'] ?? 'GET',
        $case['route'] ?? ('/wc/store/v1/' . ($list ? 'products' : 'cart')));
    $request->set_query_params($case['query'] ?? []);
    if (!$list) {
        $request->set_header('Cart-Token', 'fixture');
        $request->set_header('X-OfferWatch-Packing', $nonce);
        $request->set_header('X-OfferWatch-Check', $case['check'] ?? $nonce);
    }
    $rows = [
        ['id'=>12, 'price_html'=>'B', 'extensions'=>['kept'=>true]],
        ['id'=>11, 'price_html'=>'A', 'extensions'=>(object)[]],
    ];
    $rate = ['rate_id'=>'flat_rate:1', 'price'=>'2500', 'selected'=>true,
        'currency_code'=>'KRW', 'currency_minor_unit'=>0];
    $cart = ['errors'=>[], 'items'=>[], 'totals'=>['total_price'=>'100000'],
        'extensions'=>$case['extensions'] ?? ['kept'=>true],
        'shipping_rates'=>[['shipping_rates'=>[$rate]]]];
    $body = $case['body'] ?? ($list ? $rows : $cart);
    apply_filters('rest_request_before_callbacks', $case['preempt'] ?? null, [], $request);
    $where = 'after';
    if (isset($case['late_user'])) $user = $case['late_user'];
    $after = static fn($res, $req) => apply_filters('rest_request_after_callbacks', $res, [], $req);
    $nested = null;
    if (!empty($case['nested'])) $nested = $after(new WP_REST_Response($body), clone $request)->get_data();
    if (!$list && empty($case['no_rates'])) {
        $package = apply_filters('woocommerce_cart_shipping_packages', [[]])[0];
        apply_filters('woocommerce_package_rates', [new WC_Shipping_Rate()], $package);
    }
    $response = !empty($case['error']) ? new WP_Error() :
        new WP_REST_Response($body, $case['status'] ?? 200);
    $out = $after($response, $request);
    echo json_encode([
        'body' => $out instanceof WP_REST_Response ? $out->get_data() : null,
        'headers' => $out instanceof WP_REST_Response ? $out->get_headers() : [],
        'log' => $log, 'nested' => $nested,
        'remaining' => has_filter('rest_request_after_callbacks')
    ], JSON_THROW_ON_ERROR);
}
