<?php
// Disposable CLI store only. The visible account is a synthetic shop manager.
if (PHP_SAPI!=='cli' || $role!=='mismatch_woo' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
function mm_api(string $route,?array $body=null,bool $guest=false): array {
    $req=new WP_REST_Request($body===null?'GET':'PUT',$route);
    if ($body!==null) {
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($body));
    }
    $res=rest_do_request($req);
    if ($res->get_status()!==200 || $guest && get_current_user_id()) {
        throw new RuntimeException('Fixture could not read or update '.$route.' status '.$res->get_status());
    }
    return json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
}
$methods=get_option('ow_methods');
$path='/wc/v3/shipping/zones/1/methods';
$op=$input['op'];
if ($op==='snapshot') {
    $guest_status=rest_do_request(new WP_REST_Request('GET',$path))->get_status();
    $products=[];
    foreach ([11,13] as $id) {
        $wp=mm_api('/wp/v2/product/'.$id,null,true);
        $p=mm_api('/wc/store/v1/products/'.$id,null,true);
        if ($wp['id']!==$id || $p['id']!==$id || $p['sku']!=='LEAD-'.chr($id+55)) exit(1);
        $products[$id]=['modified'=>$wp['modified'],'modified_gmt'=>$wp['modified_gmt'],
            'store_sha256'=>hash('sha256',wp_json_encode($p)),
            'store_time_keys'=>array_values(preg_grep('/modified|updated/i',array_keys($p))),
            'unit'=>(int)$p['prices']['price']];
    }
}
$m=get_user_by('login','lead-manager');
if (!$m) exit(1);
wp_set_current_user($m->ID);
if (!current_user_can('edit_products') || !current_user_can('manage_woocommerce')) exit(1);
if ($op==='snapshot') {
    foreach ([11,13] as $id) {
        $p=mm_api('/wc/v3/products/'.$id);
        if ($p['id']!==$id || (int)$p['price']!==$products[$id]['unit']) exit(1);
        $products[$id]+=['date_modified'=>$p['date_modified'],'date_modified_gmt'=>$p['date_modified_gmt'],
            'wc_unix'=>wc_get_product($id)->get_date_modified()->getTimestamp()];
    }
    $rows=mm_api($path);
    $by=array_column($rows,null,'method_id');
    $flat=$by['flat_rate'];
    $free=$by['free_shipping'];
    $terms=['cost'=>(int)$flat['settings']['cost']['value'],
        'minimum'=>(int)$free['settings']['min_amount']['value'],
        'enabled'=>$free['enabled'],'flat_enabled'=>$flat['enabled']];
    ow_reply(['at_ms'=>(int)(microtime(true)*1000),'products'=>$products,'terms'=>$terms,'guest_methods_status'=>$guest_status,
        'methods_sha256'=>hash('sha256',wp_json_encode($rows)),
        'methods_fields'=>array_keys($flat),'shipping_cache'=>get_transient('shipping-transient-version')]);
}
$events=[];
add_action('updated_option',static function($key) use (&$events,$methods) {
    foreach ($methods as $type=>$id) {
        if ($key==='woocommerce_'.$type.'_'.$id.'_settings') $events[]='updated_option:'.$type;
    }
});
add_action('woocommerce_shipping_zone_method_status_toggled',static function() use (&$events) {
    $events[]='status_toggled';
});
add_action('woocommerce_update_product',static function($id) use (&$events) {
    if ($id===11 || $id===13) $events[]='update_product:'.$id;
});
[$route,$data]=match($op) {
    'sale','instant_restore'=>['/wc/v3/products/11',['sale_price'=>'97500']],
    'instant_drop'=>['/wc/v3/products/11',['sale_price'=>'95000']],
    'end'=>['/wc/v3/products/11',['sale_price'=>'']],
    'description'=>['/wc/v3/products/13',['description'=>'Synthetic wording change only.']],
    'cheaper','same','again'=>[$path.'/'.$methods['flat_rate'],['settings'=>['cost'=>'2500']]],
    'dearer'=>[$path.'/'.$methods['flat_rate'],['settings'=>['cost'=>'4000']]],
    'title'=>[$path.'/'.$methods['flat_rate'],['settings'=>['title'=>'Local test service']]],
    'minimum','raise_minimum'=>[$path.'/'.$methods['free_shipping'],['settings'=>['min_amount'=>$op==='minimum'?'97500':'100000']]],
    'disable','enable'=>[$path.'/'.$methods['free_shipping'],['enabled'=>$op==='enable']],
    default=>throw new RuntimeException('Unknown local step'),
};
if ($op==='instant_drop') {
    while (microtime(true)-time()>0.04) usleep(10000);
}
$before=(int)(microtime(true)*1000);
mm_api($route,$data);
ow_reply(['started_ms'=>$before,'completed_ms'=>(int)(microtime(true)*1000),'events'=>$events]);
