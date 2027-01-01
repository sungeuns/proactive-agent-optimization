<?php
// A private CLI-only fixture. The actual CSV exporter is not loaded or modified here.
$root = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')
    || !$root || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $root)
    || realpath($root) !== $root || (fileperms($root) & 0777) !== 0700
    || getcwd() !== $root.'/wordpress' || ABSPATH !== $root.'/wordpress/'
    || DB_HOST !== "localhost:$root/store.sock" || WP_HOME !== 'http://offerwatch.invalid'
    || wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || get_current_user_id() || !did_action('wp_loaded') || !defined('OFFERWATCH_CHANGES')
    || OFFERWATCH_CHANGES['until'] <= time() || $_COOKIE || $_POST || $_GET
    || WC()->session->has_session() || !WC()->cart->is_empty()
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0) exit(2);
add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
function ow_source_check($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected private WooCommerce fixture state');
}
function ow_source_now(): int {
    return (int)floor(microtime(true) * 1000);
}
function ow_source_manager(): void {
    $manager = get_user_by('login','lead-manager');
    ow_source_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    ow_source_check(current_user_can('manage_woocommerce'));
}
function ow_source_run(array $args): array {
    $items = OFFERWATCH_CHANGES['items'];
    ow_source_check(array_values($items) === ['SKU0000','SKU0001']);
    $ids = array_flip($items);
    foreach ($items as $id=>$sku) {
        ow_source_check($id !== 10 && $id === wc_get_product_id_by_sku($sku));
    }
    if ($args === ['products']) {
        $products = [];
        foreach ($items as $id=>$sku) {
            $res = rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
            ow_source_check($res->get_status() === 200 && !get_current_user_id());
            $row = json_decode(wp_json_encode($res->get_data()), true, 64, JSON_THROW_ON_ERROR);
            $prices = $row['prices'];
            ow_source_check($row['sku'] === $sku && $row['id'] === $id && $row['is_in_stock']
                && $prices['currency_code'] === 'KRW' && $prices['currency_minor_unit'] === 0);
            $products[$sku] = [
                'id'=>$id, 'sku'=>$row['sku'], 'currency'=>$prices['currency_code'],
                'minor'=>$prices['currency_minor_unit'],'stock'=>$row['is_in_stock'],
                'price'=>$prices['price'],'regular'=>$prices['regular_price'],
                'html'=>wc_get_product($id)->get_price_html(),
            ];
        }
        return ['at'=>ow_source_now(),'products'=>$products];
    }
    ow_source_check(count($args) === 3 && $args[0] === 'set'
        && in_array($args[1],['keep','regular','95000','96000','97000','98000','106000','116000'],true)
        && in_array($args[2],['4000','6000','free'],true));
    ow_source_manager();
    $methods = get_option('ow_methods');
    ow_source_check($methods['flat_rate'] > 0 && $methods['free_shipping'] > 0);
    $free = $args[2] === 'free';
    update_option('woocommerce_shipping_hide_rates_when_free','yes');
    update_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings',[
        'title'=>'Fixed','cost'=>$free?'4000':$args[2],'tax_status'=>'none','type'=>'order'
    ]);
    update_option('woocommerce_free_shipping_'.$methods['free_shipping'].'_settings',[
        'title'=>'Minimum','requires'=>'min_amount','min_amount'=>$free?'90000':'1000000000','ignore_discounts'=>'no'
    ]);
    WC_Cache_Helper::get_transient_version('shipping', true);
    $start = time();
    foreach ($items as $id=>$sku) {
        if ($args[1] === 'keep') break;
        $p = wc_get_product($id);
        ow_source_check($p instanceof WC_Product_Simple && $p->get_sku() === $sku);
        $sale = $sku === 'SKU0000' && $args[1] !== 'regular';
        $p->set_regular_price('120000');
        $p->set_date_on_sale_from($sale ? $start : null);
        $p->set_date_on_sale_to($sale ? $start+90 : null);
        $p->set_sale_price($sale ? $args[1] : '');
        $p->set_price($sale ? $args[1] : '120000');
        ow_source_check($p->save() === $id);
    }
    $at = ow_source_now();
    $p = wc_get_product($ids['SKU0000']);
    return ['at'=>$at,'unit'=>(int)$p->get_price(),
        'start'=>(int)$p->get_date_on_sale_from()?->getTimestamp()*1000,
        'until'=>(int)$p->get_date_on_sale_to()?->getTimestamp()*1000,
        'fee'=>$free?0:(int)$args[2], 'product_save'=>$args[1] !== 'keep'];
}
ob_start();
try {
    $result = ow_source_run($args);
    ow_source_check(ob_get_contents() === '');
    ob_end_clean();
    echo json_encode($result,JSON_THROW_ON_ERROR), "\n";
} catch(Throwable $e) {
    ob_end_clean();
    fwrite(STDERR,'Local fixture stopped at line '.$e->getLine()."\n");
    exit(2);
}
