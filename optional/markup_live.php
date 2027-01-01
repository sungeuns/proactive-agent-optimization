<?php
// Restricted to the one synthetic SKU and the disposable CLI-only Woo lab.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

$live_log=getenv('OW_LAB').'/live-adds';
$quote_log=getenv('OW_LAB').'/live-quotes';
if ($role==='lead_woo') {
    // Count one byte per actual WooCommerce insertion, independently of the
    // outer command count. All data disappears with this private instance.
    if ($input['op']==='cart') {
        add_action('woocommerce_add_to_cart',static function($key,$id,$qty) use ($live_log) {
            if ($id!==11 || $qty!=1 || get_current_user_id() ||
                file_put_contents($live_log,'.',FILE_APPEND|LOCK_EX)!==1) exit(1);
        },10,3);
    }
    return;
}
if ($role==='markup_live' && $input['op']==='stop') {
    $statuses=array_merge(array_keys(wc_get_order_statuses()),['wc-checkout-draft']);
    $orders=count(wc_get_orders(['return'=>'ids','limit'=>-1,'status'=>$statuses]));
    $counts=['orders'=>$orders,'cartCount'=>is_file($live_log)?filesize($live_log):0];
    if (is_file($quote_log)) $counts['quoteCount']=filesize($quote_log);
    ow_reply($counts);
}
if ($role==='markup_live' && $input['op']==='theme') {
    $slug=$input['theme'] ?? null;
    if (!in_array($slug,['twentytwentythree','twentytwentyfour','twentytwentyfive'],true) ||
        get_stylesheet()!=='ipsum' || !wp_get_theme($slug)->exists()) exit(1);
    switch_theme($slug);
    if (get_stylesheet()!==$slug || get_template()!==$slug) exit(1);
    ow_reply(['theme'=>wp_get_theme()->get_stylesheet()]);
}

require_once __DIR__.'/woo/terms_signal.php';
$live_fee=getenv('OW_LAB').'/lead-fee.flag';
if ($role==='markup_live' && $input['op']==='quote') {
    // The read request carries no fixture amounts. A single physical item
    // below this zone's free-shipping threshold always gets the flat rate.
    $product=wc_get_product(11);
    if ($input!==['op'=>'quote'] || is_file($live_fee) ||
        get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0 ||
        !$product || $product->get_sku()!=='LEAD-B' || !$product->is_type('simple') ||
        $product->get_status()!=='publish' || !$product->is_in_stock() ||
        !$product->is_purchasable() || !$product->is_on_sale() ||
        !$product->needs_shipping() || $product->get_tax_status()!=='none' ||
        $product->get_regular_price()!=='111000') exit(1);
    $zones=array_values(WC_Shipping_Zones::get_shipping_zones());
    if (count($zones)!==1) exit(1);
    $locations=array_values($zones[0]->get_zone_locations());
    if (count($locations)!==1 || $locations[0]->type!=='country' || $locations[0]->code!=='KR') exit(1);
    $methods=[];
    foreach ($zones[0]->get_shipping_methods(true) as $method) {
        $methods[$method->id]=$method->get_instance_id();
    }
    $terms=ow_terms_signal();
    $unit=$product->get_price();
    if ($methods!==get_option('ow_methods') || $terms['minimum']!==100000 ||
        !in_array($terms['fee'],[2500,4000],true) || !preg_match('/^[1-9][0-9]{0,4}$/D',$unit) ||
        file_put_contents($quote_log,'.',FILE_APPEND|LOCK_EX)!==1) exit(1);
    ow_reply(['sku'=>$product->get_sku(),'unit'=>(int)$unit,'shipping'=>$terms['fee']]);
}
if ($role==='markup_live' && $input['op']==='set') {
    require_once __DIR__.'/woo/fixture.php';
    $manager=get_user_by('login','lead-manager');
    if (!$manager || !is_int($input['unit']) || $input['unit']<1 || $input['unit']>=100000 ||
        !in_array($input['shipping'],[2500,4000],true) || !in_array($input['fee'],[0,2200],true)) exit(1);
    wp_set_current_user($manager->ID);
    if (!current_user_can('edit_products') || !current_user_can('manage_woocommerce')) exit(1);
    $product=wc_get_product(11);
    if (!$product || $product->get_sku()!=='LEAD-B' || !$product->is_type('simple') ||
        !$product->is_in_stock() || (int)$product->get_regular_price()!==111000) exit(1);
    $product->set_sale_price((string)$input['unit']);
    if ($product->save()!==11) exit(1);
    ow_terms(['cost'=>$input['shipping'],'threshold'=>100000]);
    if ($input['fee']) {
        if (file_put_contents($live_fee,'trial')!==5) exit(1);
    } elseif (is_file($live_fee) && !unlink($live_fee)) exit(1);
    clearstatcache(true,$live_fee);
    wp_set_current_user(0);
} elseif ($role!=='counter_woo' || $input['id']!==11) exit(1);

// Before rendering, check the live public settings. No guest cart is opened.
$live_terms=ow_terms_signal();
$live_unit=(int)wc_get_product(11)->get_price();
$live_state=['unit'=>$live_unit,'shipping'=>$live_terms['fee'],'fee'=>is_file($live_fee)?2200:0];
if ($live_terms['minimum']!==100000 || $live_unit>=100000) exit(1);
if ($role==='markup_live') ow_reply($live_state);
if ($live_state!==$input['state']) exit(1);
require __DIR__.'/counter_woo.php';
exit(1);
