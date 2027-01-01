<?php
// Loaded by the isolated headroom fixture after its installation guard.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local' || WC_VERSION!=='11.4.1'
    || !preg_match('~^/tmp/ow-wc-[a-z0-9_]+$~D',getenv('OW_LAB'))) exit(1);
$started=hr_time();
[$unit,$one,$two,$held]=$input['terms'];
hr_need(is_int($unit) && $unit>0 && $unit<120000 && is_bool($held));
foreach ([$one,$two] as $v) hr_need(is_int($v) && $v>=0 && $v<=20000);
$flat=get_option('ow_methods')['flat_rate'];
$second=get_option('ow_second_flat');
if (!$second) {
    $zone=WC_Shipping_Zones::get_zone_by('instance_id',$flat);
    hr_need($zone instanceof WC_Shipping_Zone);
    $zone->add_location('63122','postcode');
    $zone->save();
    $other=new WC_Shipping_Zone();
    $other->set_zone_name('Second lab destination');
    $other->add_location('KR','country');
    $other->add_location('04524','postcode');
    $other->save();
    $second=$other->add_shipping_method('flat_rate');
    hr_need((int)$second>0);
    update_option('ow_second_flat',$second,false);
}
ow_terms(['cost'=>$one,'threshold'=>250000]);
update_option('woocommerce_flat_rate_'.$second.'_settings',[
    'title'=>'Standard','cost'=>(string)$two,'tax_status'=>'none','type'=>'order',
]);
WC_Cache_Helper::get_transient_version('shipping',true);
$p=hr_item(0);
$p->set_sale_price((string)$unit);
$p->set_price((string)$unit);
$p->save();
hr_hold($held?1:0);
$product=hr_item(0);
hr_need($product->is_on_sale() && $product->get_price()===(string)$unit);
$fees=[];
foreach ([$flat,$second] as $m) $fees[]=(int)get_option('woocommerce_flat_rate_'.$m.'_settings')['cost'];
$qty=(int)wc_get_held_stock_quantity($product);
hr_need($qty===(int)$held && $product->get_stock_quantity()===1);
ow_reply([$started,hr_time(),$product->get_sku(),(int)$product->get_price(),$fees,$qty===0,
    $product->get_date_on_sale_to()->getTimestamp()*1000,hr_orders()]);
