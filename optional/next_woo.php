<?php
// Only synthetic simple item 11 in a one-use private store.
if (PHP_SAPI !== 'cli' || $role !== 'next_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php'] ||
    !function_exists('OfferWatch\\Window\\window')) exit(1);
require_once __DIR__.'/woo/store_return.php';
offerwatch_patch_guard();
function nx_ms(): int { return (int)floor(microtime(true)*1000); }
function nx_rest(string $path): array {
    $res = rest_do_request(new WP_REST_Request('GET', $path));
    if ($res->get_status()!==200) exit(1);
    $row = json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    if ($row['id']!==11 || $row['sku']!=='LEAD-B') exit(1);
    return $row;
}
$p = wc_get_product(11);
if (!$p || $p->get_sku() !== 'LEAD-B' || !$p->is_type('simple') || $p->get_regular_price()!=='111000') exit(1);
if ($input['op']==='public') {
    $r=nx_rest('/wc/store/v1/products/11');
    if (get_current_user_id() || !$r['is_purchasable'] || !$r['is_in_stock']) exit(1);
    ow_reply(['at'=>nx_ms(),'active'=>$r['on_sale'],'unit'=>(int)$r['prices']['price'],
        'sale_price'=>(int)$r['prices']['sale_price'],'sha256'=>hash('sha256',wp_json_encode($r)),
        'timing_fields'=>array_values(preg_grep('/(date|start|until|valid|time)/i',array_keys($r)))]);
}
$m=get_user_by('login','lead-manager');
if (!$m || !user_can($m,'manage_woocommerce')) exit(1);
wp_set_current_user($m->ID);
function nx_admin(): array {
    $a=nx_rest('/wc/v3/products/11');
    $p=wc_get_product(11);
    foreach (['from','to'] as $side) {
        $iso=$a['date_on_sale_'.$side.'_gmt'];
        $dates[]=$iso ? strtotime($iso.' UTC') : null;
    }
    return ['at'=>nx_ms(),'sale'=>(int)$a['sale_price'],'unit'=>(int)$a['price'],'stored'=>(int)$p->get_price('edit'),
        'from'=>$dates[0],'to'=>$dates[1],'instance'=>$p->get_meta('_offerwatch_window_instance',true,'edit') ?: null];
}
if ($input['op']==='admin') ow_reply(nx_admin());
if ($input['op']!=='put') exit(1);
$params=[];
foreach ($input['fields'] as $field=>$v) {
    if ($field==='sale') {
        if (!in_array($v,[97500,99000,0],true)) exit(1);
        $params['sale_price']=$v ? (string)$v : '';
    } else {
        if (!in_array($field,['from','to'],true)) exit(1);
        if (is_int($v) && abs($v-time())<=3600) $v=gmdate('Y-m-d\TH:i:s',$v);
        elseif (!in_array($v,['',null],true)) exit(1);
        $params['date_on_sale_'.$field.'_gmt']=$v;
    }
}
$events=[];
add_action('woocommerce_update_product',static function($id) use (&$events) {
    if ($id===11) $events[]=nx_ms();
});
$began=nx_ms();
$result=sr_write($p,$params);
$saved=nx_ms();
if ($result['status']!==200 || !$result['can_edit']) exit(1);
ow_reply(compact('began','saved','events'));
