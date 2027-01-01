<?php
// CLI-only controls in the disposable lab. No writes through the public endpoint.
if (PHP_SAPI !== 'cli' || $role !== 'cartlink' || !defined('ABSPATH')
    || WP_HOME !== 'http://offerwatch.invalid' || !DISABLE_WP_CRON || !WP_HTTP_BLOCK_EXTERNAL
    || get_current_user_id() || getcwd() !== getenv('OW_LAB') || ABSPATH !== getcwd().'/wordpress/'
    || DB_HOST !== 'localhost:'.getcwd().'/store.sock' || is_file(ABSPATH.'wp-config.php')
    || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);

function wl_require($ok) {
    if (!$ok) throw new RuntimeException('Unexpected synthetic store state');
}
function wl_shipping($cost) {
    $flat = get_option('wl_flat');
    wl_require($flat && is_int($cost) && $cost >= 0);
    update_option("woocommerce_flat_rate_{$flat}_settings",
        ['cost'=>(string)$cost, 'tax_status'=>'none', 'type'=>'order']);
    WC_Cache_Helper::get_transient_version('shipping', true);
}

$op = $input['action'];
$file = getcwd().'/lab-ids';
if ($op === 'setup') {
    wl_require(!file_exists($file) && !get_option('wl_flat') && !WC_Shipping_Zones::get_zones()
        && !wp_count_posts('product')->publish);
    foreach (['default_country'=>'KR', 'currency'=>'KRW', 'price_num_decimals'=>'0', 'calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes', 'allowed_countries'=>'all', 'ship_to_countries'=>'all',
        'default_customer_address'=>'base', 'coming_soon'=>'no', 'enable_coupons'=>'no', 'manage_stock'=>'yes',
        'prices_include_tax'=>'no', 'tax_display_cart'=>'excl', 'tax_display_shop'=>'excl'] as $k=>$v)
        update_option("woocommerce_$k", $v);
    $zone = new WC_Shipping_Zone();
    $zone->set_zone_name('Domestic');
    $zone->add_location('KR', 'country');
    $zone->save();
    $flat = $zone->add_shipping_method('flat_rate');
    wl_require($flat && add_option('wl_flat', $flat));
    wl_shipping(5000);
    $ids = [];
    for ($i = 1; $i <= __LAB_COUNT__; ++$i) {
        $p = new WC_Product_Simple();
        $p->set_sku(sprintf('CL-%02d', $i));
        $p->set_name("Watchlist $i");
        $p->set_status('publish');
        $p->set_catalog_visibility('visible');
        $p->set_regular_price('120000');
        $p->set_tax_status('none');
        $p->set_price('120000');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(7);
        wl_require($p->save());
        $ids[] = $p->get_id();
    }
    wl_require(file_put_contents($file, json_encode($ids)));
    ow_reply([$ids[0], $ids]);
}
$ids = json_decode(file_get_contents($file), true, 2, JSON_THROW_ON_ERROR);
if ($op === 'tick' || $op === 'prices') {
    if ($op === 'tick') wc_scheduled_sales();
    ow_reply(array_map(static fn($id)=>(int)get_post_meta($id, '_price', true), $ids));
}
if ($op === 'terms') {
    if (isset($input['shipping'])) wl_shipping($input['shipping']);
    $selected = $input['ids'] ?? [$input['id'] ?? $ids[0]];
    wl_require($selected && !array_diff($selected, $ids));
    foreach ($selected as $id) {
        $p = wc_get_product($id);
        wl_require($p && in_array($id, $ids, true));
        if (isset($input['status'])) $p->set_status($input['status']);
        if (isset($input['stock'])) $p->set_stock_quantity($input['stock']);
        if (isset($input['virtual'])) $p->set_virtual($input['virtual']);
        if (array_key_exists('sale', $input)) {
            $p->set_sale_price((string)$input['sale']);
            if ($input['sale'] === null) {
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
            }
        }
        if (array_key_exists('start', $input)) $p->set_date_on_sale_from($input['start']);
        if (array_key_exists('end', $input)) $p->set_date_on_sale_to($input['end']);
        wl_require($p->save());
    }
    ow_reply($selected);
}
if ($op === 'coupon') {
    update_option('woocommerce_enable_coupons', 'yes');
    $c = new WC_Coupon();
    $c->set_code('sim3000');
    $c->set_discount_type('fixed_cart');
    $c->set_amount(3000);
    wl_require($c->save());
    ow_reply([true]);
}
if ($op === 'invalidate') {
    $c = new WC_Coupon('sim3000');
    $c->set_date_expires(time()-86400);
    wl_require($c->save());
    update_option('woocommerce_enable_coupons', 'no');
    ow_reply([true]);
}
if ($op === 'metrics') {
    ow_reply(array_map('json_decode', file(getcwd().'/metrics', FILE_IGNORE_NEW_LINES)));
}
wl_require($op === 'sessions');
$rows = $wpdb->get_results("SELECT * FROM {$wpdb->prefix}woocommerce_sessions ORDER BY session_id", ARRAY_A);
$stats = [];
foreach ($rows as $r) {
    $s = maybe_unserialize($r['session_value']);
    $items = maybe_unserialize($s['cart'] ?? []);
    $coupons = maybe_unserialize($s['applied_coupons'] ?? []);
    $totals = maybe_unserialize($s['cart_totals'] ?? []);
    $stats[] = [count($items), array_sum(array_column($items, 'quantity')), count($coupons),
        isset($totals['total']) ? (int)$totals['total'] : null];
}
// Keep contents and comparison digest ephemeral inside the isolated process.
ow_reply(['shape'=>$stats, 'digest'=>hash('sha256', serialize($rows))]);
