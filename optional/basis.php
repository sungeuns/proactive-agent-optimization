<?php
// Only injected into local throwaway WooCommerce CLI stores.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($role,$input) || $role!=='basis_terms'
    || !function_exists('gauge_rules') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type()!=='local' || get_current_user_id() || $_COOKIE) exit(1);
offerwatch_patch_guard();
offerwatch_meter_store();
require_once dirname(__DIR__).'/tools/switch.php';
gauge_check(array_keys($input)===['scene','swap'] && is_bool($input['swap']));
$start=hrtime(true);
$ids=array_slice(sparse_ids(),0,48,true);
$catalog=offerwatch_switch_read(array_values($ids));
gauge_check($catalog['zones']===['default'=>[301,301,20000],63122=>[301,301,20000]]);
$scene=$input['scene'];
$swap=$input['swap'];
$items=$html=[];
foreach ($catalog['items'] as $i=>[$sku,$unit,$regular,$member]) {
    gauge_check($sku===sprintf('X%02d',$i) && $unit===(string)(9700+$i)
        && $regular==='11000' && $member===($i%2===(int)$swap));
    $html[]=wc_get_product($ids[$sku])->get_price_html();
    // Test provider annotations only. No cart totals or per-user limits.
    // Inputs are frozen within this round for one guest product in region 63122.
    $shipping=match ($scene) {
        'class' => $member,
        'single' => $i===($swap?24:23),
        'patch' => $i%5===2,
        'routeDrop' => $i%4===3,
        'plus','minus','zone','across','blend','pack','added','route' => false,
        default => null,
    };
    $packing=match ($scene) {
        'pack' => $i%3===1,
        'added' => $i%4===1,
        'route' => $i%4===3,
        'plus','minus','zone','across','blend','class','single','patch','routeDrop' => false,
        default => null,
    };
    $items[]=[$sku,(int)$unit,$shipping===null?null:($shipping?'S1':'S0'),
        $packing===null?null:($packing?'F1':'F0')];
}
$elapsed=hrtime(true)-$start;
gauge_check(count($items)===48 && !did_action('woocommerce_add_to_cart'));
ow_reply(compact('items','html','elapsed'));
