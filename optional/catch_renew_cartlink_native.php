<?php
// CLI-only store changes. The separate loopback HTTP server uses the stock Store API.
if (PHP_SAPI!=='cli'||$role!=='cartlink'||!defined('ABSPATH')||WP_HOME!=='http://offerwatch.invalid'
    ||!DISABLE_WP_CRON||!WP_HTTP_BLOCK_EXTERNAL||get_current_user_id()
    || getcwd()!==getenv('OW_LAB')||ABSPATH!==getcwd().'/wordpress/'
    || DB_HOST!=='localhost:'.getcwd().'/store.sock'||is_file(ABSPATH.'wp-config.php')
    || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function cl_need($ok) {
    if (!$ok) throw new RuntimeException('Unexpected synthetic store state');
}
function cl_shipping($cost,$min) {
    [$flat,$free]=get_option('cl_methods');
    update_option("woocommerce_flat_rate_{$flat}_settings",['cost'=>(string)$cost,'tax_status'=>'none','type'=>'order']);
    update_option("woocommerce_free_shipping_{$free}_settings",['requires'=>'min_amount','min_amount'=>(string)$min,'ignore_discounts'=>'no']);
    WC_Cache_Helper::get_transient_version('shipping',true);
}
function cl_snapshot() {
    global $wpdb;
    // Pin the synthetic session even when a later unauthenticated request creates another.
    $target=(int)file_get_contents(getcwd().'/lab-target');
    $raw=$wpdb->get_var($wpdb->prepare("SELECT session_value FROM {$wpdb->prefix}woocommerce_sessions WHERE session_id=%d",$target));
    $s=maybe_unserialize($raw);
    cl_need(is_array($s));
    $items=maybe_unserialize($s['cart']??[]);
    $coupons=maybe_unserialize($s['applied_coupons']??[]);
    $totals=maybe_unserialize($s['cart_totals']??[]);
    return [count($items),array_sum(array_column($items,'quantity')),count($coupons),
        isset($totals['total'])?(int)$totals['total']:null];
}

$op=$input['action'];
if ($op==='setup') {
    cl_need(!get_option('cl_methods')&&!WC_Shipping_Zones::get_zones()&&!wp_count_posts('product')->publish);
    foreach (['default_country'=>'KR','currency'=>'KRW','price_num_decimals'=>'0','calc_taxes'=>'no',
        'enable_shipping_calc'=>'yes','allowed_countries'=>'all','ship_to_countries'=>'all',
        'default_customer_address'=>'base','coming_soon'=>'no','enable_coupons'=>'yes','manage_stock'=>'yes',
        'shipping_hide_rates_when_free'=>'no','tax_based_on'=>'shipping','prices_include_tax'=>'no',
        'tax_display_cart'=>'excl','tax_display_shop'=>'excl'] as $k=>$v) update_option("woocommerce_$k",$v);
    $zone=new WC_Shipping_Zone();
    $zone->set_zone_name('Private');
    $zone->add_location('KR','country');
    $zone->save();
    $m=[$zone->add_shipping_method('flat_rate'),$zone->add_shipping_method('free_shipping')];
    cl_need($m[0] && $m[1] && add_option('cl_methods',$m));
    cl_shipping(5000,130000);
    $coupon=new WC_Coupon();
    $coupon->set_code('sim3000');
    $coupon->set_discount_type('fixed_cart');
    $coupon->set_amount(3000);
    cl_need($coupon->save());
    $p=new WC_Product_Simple();
    $p->set_sku('CL-01');
    $p->set_name('CartLink');
    $p->set_status('publish');
    $p->set_regular_price('120000');
    $p->set_tax_status('none');
    $p->set_price('120000');
    $p->set_manage_stock(true);
    $p->set_stock_quantity(7);
    cl_need($p->save());
    ow_reply([$p->get_id(),$m]);
}
if ($op==='pin') {
    $target=(int)$wpdb->get_var("SELECT MAX(session_id) FROM {$wpdb->prefix}woocommerce_sessions");
    $path=getcwd().'/lab-target';
    cl_need($target>0 && (!is_file($path) || $target>(int)file_get_contents($path)));
    cl_need(file_put_contents($path,(string)$target));
    ow_reply(cl_snapshot());
}
if ($op==='session') ow_reply(cl_snapshot());
$p=wc_get_product($input['id']);
cl_need($p && $p->get_sku()==='CL-01');
if ($op==='terms') {
    $p->set_status($input['status']);
    $p->set_sale_price($input['sale']===null?'':(string)$input['sale']);
    $p->set_date_on_sale_from($input['sale']===null?null:$input['start']);
    $p->set_date_on_sale_to($input['sale']===null?null:$input['end']);
    $p->set_stock_quantity($input['stock']);
    $p->set_backorders($input['backorders']?'yes':'no');
    $p->set_virtual($input['virtual']);
    $p->set_tax_status($input['vat']?'taxable':'none');
    cl_need($p->save());
    cl_shipping($input['shipping'],$input['threshold']);
    ow_reply([$p->get_id()]);
}
if ($op==='tax') {
    update_option('woocommerce_calc_taxes','yes');
    $tid=WC_Tax::_insert_tax_rate(['tax_rate_country'=>'KR','tax_rate_state'=>'','tax_rate'=>'10',
        'tax_rate_name'=>'Trial','tax_rate_priority'=>1,'tax_rate_compound'=>0,'tax_rate_shipping'=>0,
        'tax_rate_order'=>0,'tax_rate_class'=>'']);
    cl_need($tid);
    ow_reply([true]);
}
if ($op==='invalidate'||$op==='restore') {
    $coupon=new WC_Coupon('sim3000');
    $coupon->set_date_expires(time()+($op==='restore'?86400:-86400));
    cl_need($coupon->save());
    ow_reply([true]);
}
cl_need($op==='observe');
ow_reply(['time'=>time(),'unit'=>(int)$p->get_price(),'stored'=>(int)$p->get_price('edit'),
    'published'=>$p->get_status()==='publish','onSale'=>$p->is_on_sale(),
    'quantity'=>$p->get_stock_quantity(),'stock'=>$p->is_in_stock(),'canBuy'=>$p->is_purchasable(),
    'backorder'=>$p->is_on_backorder(1),'session'=>cl_snapshot()]);
