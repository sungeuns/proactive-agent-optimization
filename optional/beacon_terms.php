<?php
// Required only by a private experiment router after WordPress bootstrap.
if (PHP_SAPI!=='cli-server' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' || is_multisite() ||
    WP_HOME!=='http://offerwatch.invalid' || ABSPATH!==getenv('OW_LAB').'/wordpress/' ||
    DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' ||
    $_SERVER['REQUEST_METHOD']!=='GET' || $_SERVER['REQUEST_URI']!=='/wp-json/offerwatch-lab/v1/terms/11' ||
    !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'')) exit(1);
function ow_terms_check($ok,$code) {
    if (!$ok) {
        http_response_code(503);
        echo json_encode(['unsupported'=>$code]);
        exit;
    }
}
header('Content-Type: application/json');
header('Cache-Control: no-store');
ow_terms_check(!WC()->cart && !WC()->session && !WC()->customer && !get_current_user_id(),1);
$p=wc_get_product(11);
ow_terms_check($p && $p->is_type('simple') && $p->get_sku()==='LEAD-B' &&
    $p->get_status()==='publish' && !$p->is_virtual() && $p->get_tax_status()==='none' &&
    !$p->get_shipping_class_id() && get_woocommerce_currency()==='KRW' &&
    get_option('woocommerce_shipping_hide_rates_when_free')==='yes',2);
// Only the fixture's country-wide KR zone covers the fixed 04524 case.
$zone=new WC_Shipping_Zone(1);
$where=$zone->get_zone_locations();
ow_terms_check(count($where)===1 && $where[0]->type==='country' && $where[0]->code==='KR',3);
$ids=get_option('ow_methods');
$methods=$zone->get_shipping_methods(true);
ow_terms_check(count($methods)===2 && isset($methods[$ids['flat_rate']],$methods[$ids['free_shipping']]),4);
$flat=get_option('woocommerce_flat_rate_'.$ids['flat_rate'].'_settings');
$free=get_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings');
ow_terms_check($flat['tax_status']==='none' && $free['requires']==='min_amount',5);
foreach ([$p->get_price(),$flat['cost'],$free['min_amount']] as $price) {
    ow_terms_check(preg_match('/^[0-9]{1,10}$/D',(string)$price),6);
}
$unit=(int)$p->get_price();
$values=['unit'=>$unit,'shipping'=>$unit>=(int)$free['min_amount']?0:(int)$flat['cost'],
    'stock'=>$p->is_in_stock(),'sale'=>$p->is_on_sale(),
    'start'=>$p->get_date_on_sale_from()?->getTimestamp(),
    'end'=>$p->get_date_on_sale_to()?->getTimestamp()];
ow_terms_check(!WC()->cart && !WC()->session && !WC()->customer && !get_current_user_id(),7);
echo json_encode($values,JSON_THROW_ON_ERROR);
