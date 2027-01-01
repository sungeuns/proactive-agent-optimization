<?php
// Disposable shop only. No order, payment, checkout, stock or reservation API.
(static function () {
    $dir = getenv('OW_LAB');
    if (!$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir)
        || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") return;

    $option = 'ow_pledge_consent';
    $now = static fn() => (int)floor(microtime(true)*1000);
    if (PHP_SAPI === 'cli') {
        if (getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions'
            || !isset($GLOBALS['input']['pledge'])) return;
        add_action('wp_loaded', static function () use ($option,$now,$dir) {
            $start = $now();
            $input = $GLOBALS['input']['pledge'];
            $identity = get_option('ow_blend_grant')['identity'] ?? null;
            if (!is_array($identity) || !is_array($input) || count($input)!==2
                || ($input['code'] ?? null)!==$identity['code'] || !is_bool($input['allow'] ?? null)
                || $identity['end']*1000 <= $start || get_current_user_id()) throw new RuntimeException('Bad decision');
            $allow = $input['allow'];
            if ($allow) update_option($option, $identity, false);
            else delete_option($option);
            if (get_option($option,false)!==($allow ? $identity : false)) throw new RuntimeException('Bad readback');
            $code = $identity['code'];
            $finish = $now();
            $log = json_encode(compact('start','finish','code','allow'), JSON_THROW_ON_ERROR);
            if (file_put_contents("$dir/pledge.json",$log)!==strlen($log)) throw new RuntimeException('Missing decision');
        },40);
        return;
    }
    if (PHP_SAPI !== 'cli-server' || ($_SERVER['REMOTE_ADDR'] ?? '')!=='127.0.0.1'
        || !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB'] ?? '')
        || empty($_SERVER['HTTP_CART_TOKEN']) || !empty($_COOKIE) || isset($_SERVER['HTTP_AUTHORIZATION'])) return;

    $session = 'ow_pledge_v1';
    $eligible = static function ($coupon) use ($option) {
        $id = get_option($option,false);
        if (!$id || $id !== (get_option('ow_blend_grant')['identity'] ?? null)
            || !WC()->session || !WC()->cart || !WC()->customer || get_current_user_id()
            || !$coupon || $coupon->get_id() !== $id['cid'] || $coupon->get_code() !== strtolower($id['code'])
            || $coupon->get_discount_type()!=='fixed_product' || (string)$coupon->get_amount()!=='5000'
            || $coupon->get_date_expires()?->getTimestamp() !== $id['end']
            || $id['end'] <= time() || $coupon->get_minimum_amount() || $coupon->get_maximum_amount()
            || $coupon->get_product_ids() !== array_column($id['items'],0)
            || $coupon->get_status()!=='publish' || !$coupon->get_individual_use()
            || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0
            || WC()->customer->get_shipping_country()!=='KR' || WC()->customer->get_shipping_postcode()!=='04524'
            || WC()->cart->get_applied_coupons() !== [strtolower($id['code'])]) return false;
        $lines = [];
        foreach (WC()->cart->get_cart_contents() as $line) {
            $p = $line['data'] ?? null;
            if (!$p || !$p->is_type('simple') || !$p->is_in_stock() || $p->is_on_sale()
                || $p->get_tax_status()!=='none' || $p->get_shipping_class_id()
                || isset($lines[$p->get_id()]) || !is_numeric($line['quantity'])) return false;
            $lines[$p->get_id()] = [$p->get_sku(),(string)$p->get_price(),(string)$line['quantity']];
        }
        ksort($lines);
        return $lines === [$id['items'][0][0]=>['TEA-51','104200','2'],$id['items'][1][0]=>['TEA-52','104300','1']];
    };

    // Grant only on the original coupon application. A GET never extends it.
    add_filter('rest_request_after_callbacks', static function ($res,$handler,$request) use ($now,$session,$eligible) {
        if ($request->get_route()!=='/wc/store/v1/cart/apply-coupon' || $request->get_method()!=='POST'
            || !($res instanceof WP_REST_Response) || $res->get_status()!==200
            || !WC()->session || WC()->session->get($session)!==null) return $res;
        $ref = $request->get_param('ow_pledge');
        if (!is_string($ref) || !preg_match('/^P[0-9]{5}$/D',$ref)) return $res;
        $cart = $res->get_data();
        $totals = (array)($cart['totals'] ?? []);
        $id = get_option('ow_blend_grant')['identity'] ?? null;
        if (!$id || ($totals['total_price'] ?? null)!=='297700'
            || ($totals['total_shipping'] ?? null)!=='0'
            || ($totals['total_discount'] ?? null)!=='15000'
            || !empty($cart['errors']) || !empty($cart['fees'])) return $res;
        $coupon = new WC_Coupon($id['cid']);
        if (!$eligible($coupon) || $coupon->get_limit_usage_to_x_items('edit')) return $res;
        $issued = $now();
        $until = min($id['end']*1000, $issued+5000);
        if ($until-$issued<600) return $res;
        $slip = ['policy'=>'cart-cap-v1','request'=>$ref,'code'=>$id['code'],'issued'=>$issued,'until'=>$until,
            'basket'=>[['TEA-51',2],['TEA-52',1]],'currency'=>'KRW','country'=>'KR','price'=>297700];
        WC()->session->set($session,$slip);
        $cart['extensions'] = (array)($cart['extensions'] ?? []);
        $cart['extensions']['ow_pledge'] = $slip;
        $res->set_data($cart);
        return $res;
    },50,3);

    // Only the cap changes. WooCommerce still validates the coupon and recalculates both lines.
    add_filter('woocommerce_coupon_get_limit_usage_to_x_items', static function ($limit,$coupon) use ($now,$session,$eligible) {
        if ($limit!==2 || !WC()->session) return $limit;
        $slip = WC()->session->get($session);
        if (!is_array($slip) || $slip['code']!==strtoupper($coupon->get_code())
            || $slip['issued']>$now() || $now()>=$slip['until'] || !$eligible($coupon)) return $limit;
        return 0;
    },20,2);
})();
