<?php
// Instrument an offline teaching fixture. No order, payment or reservation writes.
(static function () {
    $dir = getenv('OW_LAB');
    if (!$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D', $dir)
        || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") return;
    $now = static fn() => (int)floor(microtime(true)*1000);
    $record = static function ($file,$row) use ($dir) {
        $log = json_encode($row,JSON_THROW_ON_ERROR);
        if (file_put_contents("$dir/$file.json",$log)!==strlen($log)) throw new RuntimeException('Missing audit');
    };
    $audit = static function () {
        global $wpdb;
        $query = static function ($sql) use ($wpdb) {
            $n = $wpdb->get_var($sql);
            if (!is_numeric($n) || $wpdb->last_error) throw new RuntimeException('Missing counts');
            return (int)$n;
        };
        $a = ['limit'=>-1,'return'=>'ids'];
        $hasTable=$query("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='{$wpdb->prefix}wc_orders'");
        return [
            'orders'=>count(wc_get_orders($a)),
            'drafts'=>count(wc_get_orders($a + ['status'=>['wc-checkout-draft']])),
            'hpos_active'=>\Automattic\WooCommerce\Utilities\OrderUtil::custom_orders_table_usage_is_enabled(),
            'hpos'=>$hasTable ? $query("SELECT COUNT(*) FROM {$wpdb->prefix}wc_orders") : null,
            'legacy'=>$query("SELECT COUNT(*) FROM $wpdb->posts WHERE post_type IN ('shop_order','shop_order_placehold','shop_order_refund')"),
            'reserved'=>$query("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock"),
        ];
    };

    if (PHP_SAPI==='cli') {
        if (getcwd()!==$dir || ($GLOBALS['role'] ?? null)!=='versions' || !isset($GLOBALS['input']['desk'])) return;
        add_action('wp_loaded',static function () use ($audit,$now,$record) {
            $start=$now();
            $change=$GLOBALS['input']['desk'];
            $ids=get_option('ow_window')['ids'] ?? [];
            if (get_current_user_id() || count($ids)!==442 || !in_array($change,['base','one','none','rise','fall','read'],true)) throw new RuntimeException('Unexpected control');
            $stock=[];
            foreach ([51,52] as $n) {
                $id=$ids[$n-1];
                $p=wc_get_product($id);
                if (!$p || $p->get_sku()!=="TEA-$n" || !$p->is_type('simple') || $p->is_on_sale()) throw new RuntimeException('Changed item');
                if ($change!=='read') {
                    $units=$n===52?1:match ($change) {'one'=>1,'none'=>0,default=>2};
                    $price=$n===52?104300:match ($change) {'rise'=>104201,'fall'=>104199,default=>104200};
                    $p->set_manage_stock(true);
                    $p->set_stock_quantity($units);
                    $p->set_backorders('no');
                    $p->set_stock_status($units?'instock':'outofstock');
                    $p->set_regular_price((string)$price);
                    $p->set_price((string)$price);
                    if ($p->save()!==$id) throw new RuntimeException('Readback');
                    $p=wc_get_product($id);
                }
                if (!$p->managing_stock() || $p->backorders_allowed() || $p->get_stock_quantity()!==(int)get_post_meta($id,'_stock',true)) throw new RuntimeException('Untracked stock');
                $stock[]=[$id,$p->get_sku(),(int)$p->get_price(),$p->get_stock_quantity(),$p->is_in_stock(),wc_get_held_stock_quantity($p)];
            }
            $counts=$audit();
            $finish=$now();
            $record('desk',compact('start','finish','change','stock','counts'));
        },40);
        return;
    }
    if (PHP_SAPI !== 'cli-server' || ($_SERVER['REMOTE_ADDR'] ?? '')!=='127.0.0.1'
        || !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB'] ?? '')
        || empty($_SERVER['HTTP_CART_TOKEN']) || !empty($_COOKIE) || isset($_SERVER['HTTP_AUTHORIZATION'])
        || ($_SERVER['REQUEST_METHOD'] ?? null)!=='GET'
        || !in_array($_SERVER['REQUEST_URI'],['/wp-json/wc/store/v1/checkout','/wp-json/wc/store/v1/cart'],true)) return;
    $ref=$_SERVER['HTTP_X_OW_DESK'] ?? '';
    $calculated=false;
    if ($_SERVER['REQUEST_URI']==='/wp-json/wc/store/v1/checkout'
        && preg_match('/^R[0-9]{5}$/D',$ref)) {
        add_action('woocommerce_cart_loaded_from_session',static function ($cart) use (&$calculated) {
            $source=get_option('ow_blend_grant')['identity'] ?? null;
            if (!$source || get_current_user_id() || !$cart || !WC()->session || $calculated
                || WC()->session->get('order_awaiting_payment')
                || WC()->session->get('store_api_draft_order')
                || $cart->get_applied_coupons()!==[strtolower($source['code'])]) return;
            $calculated=true;
            $cart->calculate_totals();
        },100);
    }
    add_filter('rest_request_after_callbacks',static function ($res,$handler,$req) use ($now,$record,$audit,&$calculated,$ref) {
        $route=$req->get_route();
        if (!in_array($route,['/wc/store/v1/cart','/wc/store/v1/checkout'],true) || $req->get_method()!=='GET') return $res;
        $stamp=$now();
        $calculations=did_action('woocommerce_after_calculate_totals');
        if ($calculated && $calculations && $route==='/wc/store/v1/checkout'
            && $res instanceof WP_REST_Response && $res->get_status()===200) {
            $data=$res->get_data();
            if (($data['order_id']??null)===0 && ($data['status']??null)==='checkout-draft') {
                $data['extensions']=(array)($data['extensions']??[]);
                $data['extensions']['ow_desk']=['mode'=>'guest-total-v1','request'=>$ref,'stamp'=>$stamp];
                $res->set_data($data);
                $res->header('Cache-Control','private, no-store, max-age=0');
            }
        }
        $counts=$audit();
        $record('desk-read',compact('route','stamp','calculations','counts'));
        return $res;
    },700,3);
})();
