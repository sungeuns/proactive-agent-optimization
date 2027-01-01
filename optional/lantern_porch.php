<?php
// Only the ephemeral loopback fixture. Never submits an order or a checkout request.
(static function () {
    $dir=getenv('OW_LAB');
    if (!$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_\-]+$~D',$dir) ||
        !defined('ABSPATH') || ABSPATH!=="$dir/wordpress/" || !defined('WP_HTTP_BLOCK_EXTERNAL') ||
        !WP_HTTP_BLOCK_EXTERNAL || WP_ENVIRONMENT_TYPE!=='local' ||
        WP_HOME!=='http://offerwatch.invalid' || DB_HOST!=="localhost:$dir/store.sock") return;
    if (PHP_SAPI==='cli') {
        if (getcwd()!==$dir || ($GLOBALS['role']??null)!=='versions' || ($GLOBALS['input']['porch']??null)!=='prepare') return;
        add_action('wp_loaded',static function() use($dir) {
            if (wc_get_page_id('checkout')<=0) WC_Install::create_pages();
            $p=get_post(wc_get_page_id('checkout'));
            if (!$p || !has_block('woocommerce/checkout',$p)) throw new RuntimeException('Checkout block missing');
            update_option('woocommerce_cod_settings',['enabled'=>'yes','title'=>'Cash on delivery','enable_for_methods'=>[],'enable_for_virtual'=>'yes']);
            file_put_contents("$dir/porch-page", (string)$p->ID);
        },55);
        return;
    }
    if (PHP_SAPI!=='cli-server' || ($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1' ||
        !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'') ||
        $_SERVER['REQUEST_METHOD']!=='GET' || isset($_SERVER['HTTP_AUTHORIZATION'])) return;
    if ($_SERVER['REQUEST_URI']==='/wp-json/wc/store/v1/cart' && !isset($_SERVER['HTTP_CART_TOKEN']) &&
        ($_SERVER['HTTP_X_OW_PORCH']??'')==='start' && empty($_COOKIE)) {
        add_filter('rest_request_after_callbacks',static function($res){
            if (get_current_user_id() || !WC()->session instanceof WC_Session_Handler) throw new RuntimeException('No cookie session');
            WC()->session->set_customer_session_cookie(true);
            header('X-OW-Link: '.\Automattic\WooCommerce\StoreApi\Utilities\CartTokenUtils::get_cart_link_token(WC()->session->get_customer_id()));
            return $res;
        },70);
        return;
    }
    if (!defined('OW_PORCH') || !OW_PORCH) return;
    $now=static fn()=>(int)floor(microtime(true)*1000);
    $calls=[];
    $tap=static function($res,$handler,$req) use(&$calls,$now) {
        $route=$req->get_route();
        if (in_array($route,['/wc/store/v1/cart','/wc/store/v1/checkout'],true)) {
            if ($req->get_method()!=='GET') throw new RuntimeException('Read-only page');
            $data=$res instanceof WP_REST_Response?json_decode(wp_json_encode($res->get_data()),true,512,JSON_THROW_ON_ERROR):[];
            $cart=$data['__experimentalCart']??$data;
            $lines=[];
            foreach (($cart['items']??[]) as $row) {
                $lines[]=[$row['sku'],$row['quantity'],$row['totals']['line_total']];
            }
            sort($lines);
            $calls[]=[
                'route'=>$route,'hook'=>current_filter(),'at'=>$now(),
                'count'=>did_action('woocommerce_after_calculate_totals'),
                'total'=>$cart['totals']['total_price']??null,
                'shipping'=>$cart['totals']['total_shipping']??null,
                'address'=>($cart['shipping_address']['postcode']??'')==='04524',
                'lines'=>$lines,'errors'=>array_column($cart['errors']??[],'code'),
                'order'=>$data['order_id']??null
            ];
        }
        return $res;
    };
    add_filter('woocommerce_hydration_request_after_callbacks',$tap,700,3);
    add_filter('rest_request_after_callbacks',$tap,700,3);
    add_action('wp_footer',static function() use($dir,&$calls,$now) {
        $expected=\Automattic\WooCommerce\StoreApi\Utilities\CartTokenUtils::get_cart_link_customer_id($_SERVER['HTTP_X_OW_REF']);
        $s=WC()->session;
        $match=$expected && $s->get_customer_id()===$expected;
        $clone=$expected && $s->get('previous_customer_id')===$expected;
        $result=['same'=>$match,'copy'=>$clone,'checkout'=>is_checkout(),'calls'=>$calls,
            'calculations'=>did_action('woocommerce_after_calculate_totals'),'at'=>$now(),
            'theme'=>get_template(),'items'=>$s->get('cart')?count($s->get('cart')):0];
        if (!file_put_contents("$dir/porch-report",json_encode($result,JSON_THROW_ON_ERROR))) throw new RuntimeException('Audit failed');
    },PHP_INT_MAX);
})();
