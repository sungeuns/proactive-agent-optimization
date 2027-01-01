<?php
// Never installed in a store. A manager edits the synthetic product, independently of the reader.
if (PHP_SAPI !== 'cli' || !getenv('OW_LAB') || getcwd()!==getenv('OW_LAB') ||
    !preg_match('~^/tmp/ow-wc-[\w-]+$~D', getcwd()) || !is_file('wordpress/wp-config.php')) exit(1);
$_SERVER['REQUEST_METHOD']='GET';
$_SERVER['HTTP_HOST']=$_SERVER['SERVER_NAME']='offerwatch.invalid';
$_SERVER['REMOTE_ADDR']='127.0.0.1';
$_SERVER['REQUEST_URI']='/';
$_SERVER['SERVER_PORT']='80';
$_SERVER['SCRIPT_NAME']=$_SERVER['PHP_SELF']='/index.php';
ob_start();
require 'wordpress/wp-load.php';
function ow_reply(array $data): never {
    if (trim(ob_get_clean())!=='') throw new RuntimeException('Unexpected output');
    echo json_encode($data,JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR),"\n";
    exit(0);
}
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (wp_get_environment_type()!=='local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
$input=json_decode(stream_get_contents(STDIN),true,8,JSON_THROW_ON_ERROR);
// One private manager command. Use normal zone CRUD methods and existing product edits.
if (!is_array($input) || count($input)!==5) exit(1);
$user=get_user_by('login','lead-manager');
if (!$user || !user_can($user,'manage_woocommerce')) exit(1);
wp_set_current_user($user->ID);
$unit=array_shift($input);
if (!is_int($unit) || $unit<90000 || $unit>109999) exit(1);
$p=wc_get_product(10);
if ($p->get_sku()!=='LOC01') exit(1);
if ((int)$p->get_price()!==$unit) {
    $p->set_sale_price((string)$unit);
    $p->save();
}
$ids=get_option('ow_route_ids', []);
if (!$ids) {
    $ids=[WC_Shipping_Zones::get_zone_by('instance_id', get_option('ow_methods')['flat_rate'])->get_id()];
    foreach (['Prefix','Range','Exact'] as $name) {
        $zone=new WC_Shipping_Zone();
        $zone->set_zone_name($name);
        $zone->add_location('KR','country');
        $zone->save();
        foreach (['free_shipping','flat_rate'] as $kind) {
            if (!$zone->add_shipping_method($kind)) exit(1);
        }
        $ids[]=$zone->get_id();
    }
    update_option('ow_route_ids',$ids);
}
foreach ($input as $i=>$settings) {
    [$order,$patterns,$amount,$limit]=$settings;
    $zone=new WC_Shipping_Zone($ids[$i]);
    $loc=[['code'=>'KR','type'=>'country']];
    foreach ($patterns as $code) $loc[]=['code'=>$code,'type'=>'postcode'];
    $now=[];
    foreach ($zone->get_zone_locations() as $place) $now[]=['code'=>$place->code,'type'=>$place->type];
    if ($now!==$loc || $zone->get_zone_order()!==$order) {
        $zone->set_locations($loc);
        $zone->set_zone_order($order);
        $zone->save();
    }
    foreach ($zone->get_shipping_methods(true) as $method) {
        $v=$method->id==='flat_rate' ?
            ['title'=>'Fixed','cost'=>(string)$amount,'tax_status'=>'none','type'=>'order'] :
            ['title'=>'Minimum','requires'=>'min_amount','min_amount'=>(string)$limit,'ignore_discounts'=>'no'];
        update_option($method->get_instance_option_key(),$v);
    }
}
WC_Cache_Helper::get_transient_version('shipping',true);
ow_reply(['ids'=>$ids,'zone_saves'=>did_action('woocommerce_after_shipping_zone_object_save'),
    'product_saves'=>did_action('woocommerce_update_product'),'done'=>round(microtime(true)*1000)]);
