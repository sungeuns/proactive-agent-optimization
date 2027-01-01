<?php
// This role is only reachable through the private, one-use CLI bootstrap.
if (PHP_SAPI!=='cli' || $role!=='scarcity' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

if ($input['op']==='setup') {
    require_once __DIR__.'/../parcel_woo.php';
    $id=parcel_install()['id'];
    if ($id!==10) exit(1);
    parcel_zone(1,'',['methods'=>[2500],'class_extra'=>false]);
    foreach (['manage_stock'=>'yes','notify_low_stock_amount'=>'2','notify_no_stock_amount'=>'0',
        'hold_stock_minutes'=>'60','notify_low_stock'=>'no','notify_no_stock'=>'no'] as $k=>$v) {
        update_option('woocommerce_'.$k,$v);
    }
    $p=wc_get_product($id);
    $p->set_sku('LAST-LAMP');
    $p->set_regular_price('125000');
    $p->set_sale_price('97500');
    $p->set_date_on_sale_from(time()-60);
    $p->set_date_on_sale_to(time()+7200);
    $p->set_manage_stock(true);
    $p->set_stock_quantity(1);
    $p->set_backorders('no');
    $p->save();
    ow_reply(['product'=>$id]);
}
if (in_array($input['op'],['set','inventory'],true)) {
    $p=wc_get_product(10);
    if (!$p || !$p->is_type('simple') || $p->get_sku()!=='LAST-LAMP' || !$p->managing_stock() ||
        $p->backorders_allowed() || !$p->is_on_sale() || $p->get_price()!=='97500') exit(1);
    if ($input['op']==='set') {
        if (!in_array($input['stock'],[0,1,2,3],true) || !is_bool($input['hidden'])) exit(1);
        update_option('woocommerce_stock_format',$input['hidden']?'no_amount':'');
        $p->set_stock_quantity($input['stock']);
        $p->save();
        ow_reply(['saved'=>$p->get_id()]);
    }
    global $wpdb;
    ow_reply(['units'=>$p->get_stock_quantity('edit'),'stored'=>(int)get_post_meta(10,'_stock',true),
        'status'=>$p->get_stock_status('edit'),'held'=>wc_get_held_stock_quantity($p),
        'reservations'=>(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock"),
        'orders'=>count(wc_get_orders(['limit'=>1,'return'=>'ids'])),
        'low'=>wc_get_low_stock_amount($p),'format'=>get_option('woocommerce_stock_format'),
        'hold'=>(int)get_option('woocommerce_hold_stock_minutes'),'at'=>time()]);
}
if ($input['op']!=='rest') exit(1);
$path=$input['path'];
if (!in_array($path,['products','cart','cart/update-customer','cart/add-item'],true)) exit(1);
$req=new WP_REST_Request($_SERVER['REQUEST_METHOD'],'/wc/store/v1/'.$path);
if ($path==='products') {
    $req->set_query_params(['include'=>'10','per_page'=>1,'_fields'=>'id,sku,prices,on_sale,is_purchasable,is_in_stock,is_on_backorder,low_stock_remaining']);
}
if (isset($input['key'])) $req->set_header('Cart-Token',$input['key']);
$body='';
if ($_SERVER['REQUEST_METHOD']==='POST') {
    if (!isset($input['key'])) exit(1);
    $address=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
    $body=wp_json_encode($path==='cart/add-item'?['id'=>10,'quantity'=>1]:
        ['shipping_address'=>$address,'billing_address'=>$address]);
    $req->set_header('Content-Type','application/json');
    $req->set_body($body);
}
$res=rest_do_request($req);
if ($path==='products') $res=rest_filter_response_fields($res,rest_get_server(),$req);
$raw=wp_json_encode(rest_get_server()->response_to_data($res,false));
if (get_current_user_id() || !$raw) exit(1);
// Only this local process and the harness exchange the temporary session handle.
ow_reply(['status'=>$res->get_status(),'request'=>strlen($body),'bytes'=>strlen($raw),
          'raw'=>$raw,'key'=>$res->get_headers()['Cart-Token']??null]);
