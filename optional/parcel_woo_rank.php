<?php
// Synthetic catalog only. Each GET or cart mutation is an independent PHP request.
if (PHP_SAPI!=='cli' || $role!=='parcel_rank' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();

function rank_zone(int $order, string $postal=''): WC_Shipping_Zone {
    $z=new WC_Shipping_Zone();
    $z->set_zone_name('Test '.$order);
    $z->set_zone_order($order);
    $z->add_location('KR','country');
    if ($postal!=='') $z->add_location($postal,'postcode');
    $z->save();
    return $z;
}
if ($input['op']==='seed') {
    require_once __DIR__.'/parcel_woo.php';
    $first=parcel_install()['id'];
    $user=wp_insert_user(['user_login'=>'rank-shop','role'=>'shop_manager','user_pass'=>wp_generate_password(32)]);
    if (is_wp_error($user)) exit(1);
    $classes=[];
    foreach (['boxed','slim'] as $name) {
        $term=wp_insert_term($name,'product_shipping_class');
        if (is_wp_error($term)) exit(1);
        $classes[]=(int)$term['term_id'];
    }
    $ids=[];
    $start=time()-60;
    foreach (['A','B','C'] as $n=>$letter) {
        $p=$n===0?wc_get_product($first):new WC_Product_Simple();
        $p->set_sku('RANK-'.$letter);
        $p->set_name('Lamp '.$letter);
        $p->set_shipping_class_id($classes[$n]??0);
        $p->set_regular_price('125000');
        $p->set_sale_price('97500');
        $p->set_date_on_sale_from($start);
        $p->set_date_on_sale_to($start+7200);
        $p->set_status('publish');
        $p->set_tax_status('none');
        $ids[]=$p->save();
    }
    $z=rank_zone(10);
    $zone=$z->get_id();
    $flat=$z->add_shipping_method('flat_rate');
    $free=$z->add_shipping_method('free_shipping');
    $cfg=compact('ids','classes','zone','flat','free');
    update_option('rank_fixture',$cfg);
    ow_reply($cfg);
}
$cfg=get_option('rank_fixture');
if (!$cfg) exit(1);
if ($input['op']==='change') {
    $spec=$input['spec'];
    $a=$cfg['classes'][0];
    $b=$cfg['classes'][1];
    $flat=['title'=>'Flat','tax_status'=>'none','class_costs'=>'','cost'=>(string)$spec['base'],'type'=>$spec['type'],
        'class_cost_'.$a=>(string)$spec['a'],'class_cost_'.$b=>(string)$spec['b'],'no_class_cost'=>(string)$spec['c']];
    $free=['title'=>'Free','requires'=>$spec['requires'],'min_amount'=>(string)$spec['minimum'],'ignore_discounts'=>'no'];
    $delta=[];
    foreach (['flat'=>'flat_rate','free'=>'free_shipping'] as $key=>$name) {
        if (update_option('woocommerce_'.$name.'_'.$cfg[$key].'_settings',$$key)) $delta[]=$key;
    }
    if (update_option('woocommerce_shipping_hide_rates_when_free',$spec['hide']?'yes':'no')) $delta[]='hide';
    foreach ($cfg['ids'] as $i=>$id) {
        $p=wc_get_product($id);
        $p->set_sale_price((string)$spec['price']);
        $p->set_shipping_class_id(($spec['swap']?[$b,$a,0]:[$a,$b,0])[$i]);
        if ($p->get_changes()) $delta[]=$p->save();
    }
    if ($spec['postal'] && !get_option('rank_special')) {
        $z=rank_zone(1,'99999');
        $k=$z->add_shipping_method('flat_rate');
        update_option('woocommerce_flat_rate_'.$k.'_settings',['title'=>'Island','tax_status'=>'none','cost'=>'7000','type'=>'class']);
        update_option('rank_special',$z->get_id());
        $delta[]='zone';
    }
    WC_Cache_Helper::get_transient_version('shipping',true);
    ow_reply(compact('delta'));
}
// Independent one-process merchant read. This is test code, not a new public endpoint.
if ($input['op']==='local') {
    $mark=hrtime(true);
    $user=get_user_by('login','rank-shop');
    wp_set_current_user($user->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    $products=[];
    $keys=['cost','tax_status','no_class_cost','type','min_amount','ignore_discounts','requires'];
    foreach ($cfg['ids'] as $id) {
        $p=wc_get_product($id);
        $class=$p->get_shipping_class_id();
        if ($class) $keys[]='class_cost_'.$class;
        $products[]=['id'=>$p->get_id(),'sku'=>$p->get_sku(),'shipping_class'=>$p->get_shipping_class(),
          'shipping_class_id'=>$class,'price'=>$p->get_price(),'virtual'=>$p->is_virtual(),
          'tax_status'=>$p->get_tax_status()];
    }
    $zones=[];
    $locations=[];
    $methods=[];
    $hide=['value'=>get_option('woocommerce_shipping_hide_rates_when_free')];
    foreach (WC_Shipping_Zones::get_zones() as $z) $zones[]=['id'=>(int)$z['zone_id'],'order'=>(int)$z['zone_order']];
    if (count($zones)===1) {
        $zone=new WC_Shipping_Zone($zones[0]['id']);
        foreach ($zone->get_zone_locations() as $l) $locations[]=['code'=>$l->code,'type'=>$l->type];
        foreach ($zone->get_shipping_methods(true) as $method) {
            $settings=[];
            foreach (get_option($method->get_instance_option_key()) as $k=>$v) {
                if (in_array($k,$keys,true)) $settings[$k]=['value'=>$v];
            }
            $methods[]=['method_id'=>$method->id,'enabled'=>true,'settings'=>$settings];
        }
    }
    $raw=wp_json_encode(compact('products','zones','locations','methods','hide'));
    ow_reply(['body'=>$raw,'bytes'=>strlen($raw),'server_us'=>intdiv(hrtime(true)-$mark,1000)]);
}
if ($input['op']==='cart') {
    $route=$input['route'];
    $token=$input['token'];
    if (!in_array($route,['cart','cart/update-customer','cart/add-item'],true)) exit(1);
    $req=new WP_REST_Request($route==='cart'?'GET':'POST','/wc/store/v1/'.$route);
    if ($route!=='cart') {
        if (!is_string($token) || !$token) exit(1);
        $req->set_header('Cart-Token',$token);
        $req->set_header('Content-Type','application/json');
        $req->set_body(wp_json_encode($input['body']));
    }
    $mark=hrtime(true);
    $res=rest_do_request($req);
    $raw=wp_json_encode(rest_get_server()->response_to_data($res,false));
    $elapsed=intdiv(hrtime(true)-$mark,1000);
    if (get_current_user_id() || !in_array($res->get_status(),[200,201],true)) exit(1);
    ow_reply(['status'=>$res->get_status(),'token'=>$res->get_headers()['Cart-Token']??null,
        'body'=>$raw,'bytes'=>strlen($raw),'server_us'=>$elapsed]);
}
if ($input['op']!=='get') exit(1);
if ($input['manager']) {
    $user=get_user_by('login','rank-shop');
    wp_set_current_user($user->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
}
$mark=hrtime(true);
remove_action('parse_request','rest_api_loaded');
$GLOBALS['wp']->parse_request();
$route=untrailingslashit($GLOBALS['wp']->query_vars['rest_route']??'');
if (!preg_match('~^/wc/(?:store/v1/products|v3/(?:products|shipping/zones(?:/[0-9]+/(?:locations|methods))?|settings/shipping/woocommerce_shipping_hide_rates_when_free))$~D',$route)) exit(1);
define('REST_REQUEST',true);
$code=0;
add_filter('rest_pre_serve_request',static function($done,$res) use (&$code) {
    $code=$res->get_status();return $done;
},PHP_INT_MAX,2);
ob_start();
rest_get_server()->serve_request($route);
$raw=ob_get_clean();
$elapsed=intdiv(hrtime(true)-$mark,1000);
ow_reply(['status'=>$code,'bytes'=>strlen($raw),'body'=>$raw,'server_us'=>$elapsed]);
