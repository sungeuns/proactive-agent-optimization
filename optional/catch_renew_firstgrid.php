<?php
// Disposable, network-isolated WooCommerce guest sessions.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON ||
    $role!=='grid' || get_current_user_id() || getcwd()!==getenv('OW_LAB')) exit(1);

function first_ok($v){
    if (!$v) throw new RuntimeException('Invalid grid observation at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function grid_rows($ids){
    $rows=[];
    foreach ($ids as $id) {
        $p=wc_get_product($id);
        first_ok($p && $p->is_on_sale() && $p->get_status()==='publish');
        $rows[]=['id'=>$id,'sku'=>$p->get_sku(),'name'=>$p->get_name(),'price'=>(int)$p->get_price(),
            'stock'=>$p->is_in_stock(),'start'=>$p->get_date_on_sale_from()->getTimestamp(),
            'stop'=>$p->get_date_on_sale_to()->getTimestamp()];
    }
    return $rows;
}

$action=$input['action'];
if ($action==='seed'){
    first_ok(!wp_count_posts('product')->publish);
    foreach(['currency'=>'KRW','price_num_decimals'=>'0','price_thousand_sep'=>',','coming_soon'=>'no',
        'enable_coupons'=>'no','ship_to_countries'=>'disabled','calc_taxes'=>'no','hide_out_of_stock_items'=>'no'] as $name=>$v)update_option('woocommerce_'.$name,$v);
    $ids=[];
    foreach(range(1,24) as $n){
        $p=new WC_Product_Simple();
        $p->set_sku(sprintf("OW-%02d",$n));
        $p->set_name("여행 가방 ".ceil($n/3)."호");
        $p->set_status('publish');
        $p->set_regular_price('125000');
        $p->set_price('125000');
        $p->set_stock_status('instock');
        $p->set_tax_status('none');
        $p->set_virtual(true);
        $ids[]=$p->save();
    }
    first_ok(add_option('ow_grid_ids',$ids));
    ow_reply($ids);
}
$ids=get_option('ow_grid_ids');
first_ok(count($ids)===24);
if ($action==='base'){
    foreach ($ids as $id) {
        $p=wc_get_product($id);
        $p->set_stock_status('instock');
        $p->set_sale_price('118000');
        $p->set_date_on_sale_from($input['start']);
        $p->set_date_on_sale_to($input['stop']);
        $p->set_price('118000');
        first_ok($p->save()===$id);
    }
    ow_reply(grid_rows($ids));
}
$id=$input['id'];
first_ok(in_array($id,$ids,true));
if ($action==='save'){
    $p=wc_get_product($id);
    if ($input['lower']) {
        $p->set_stock_status($input['available']?'instock':'outofstock');
        $amt=($input['restore']??false)?'118000':'105000';
        $p->set_sale_price($amt);
        $p->set_price($amt);
        first_ok($p->save()===$id);
    }
    ow_reply(['at'=>(int)(microtime(true)*1000),'rows'=>grid_rows($ids)]);
}
if ($action==='api'){
    $args=['orderby'=>'id','order'=>'asc','per_page'=>24,'include'=>$ids,
        '_fields'=>'id,sku,name,prices.price,prices.currency_code,prices.currency_minor_unit,is_in_stock,is_purchasable'];
    $server=rest_get_server();
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params($args);
    $res=apply_filters('rest_post_dispatch',rest_do_request($req),$server,$req);
    first_ok($res->get_status()===200 && (int)$res->get_headers()['X-WP-Total']===24);
    $data=apply_filters('rest_pre_echo_response',$server->response_to_data($res,false),$server,$req);
    ow_reply(['body'=>wp_json_encode($data,JSON_THROW_ON_ERROR)]);
}
if ($action==='close'){
    wc_scheduled_sales();
    $prices=array_map(static fn($i)=>(int)wc_get_product($i)->get_price(),$ids);
    ow_reply(['prices'=>$prices,'orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids'])),
         'holds'=>(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}"),
         'customers'=>count(get_users(['role'=>'customer','fields'=>'ids']))]);
}
if ($action==='quote'){
    $fee=$input['fee'];
    first_ok(in_array($fee,[0,5000,5001],true));
    if ($fee) add_action('woocommerce_cart_calculate_fees',static function($cart) use($fee){
        if(!$cart->is_empty())$cart->add_fee('처리 비용',$fee,false);
    });
    $now=(int)(microtime(true)*1000);
    $path='/wc/store/v1/cart';
    $empty=rest_do_request(new WP_REST_Request('GET',$path));
    first_ok($empty->get_status()===200 && $empty->get_data()['items']===[]);
    $req=new WP_REST_Request('POST',$path.'/add-item');
    $req->set_header('Nonce',$empty->get_headers()['Nonce']);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['id'=>$id,'quantity'=>1]));
    $res=rest_do_request($req);
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $status=$res->get_status();
    first_ok(!get_current_user_id() && WC()->customer->get_id()===0);
    if ($status===400) {
        $result=['error'=>$doc['code']];
    } else {
        $t=$doc['totals'];
        first_ok($status===201 && count($doc['items'])===1 && $doc['items'][0]['quantity']===1
            && $doc['items'][0]['sku']===wc_get_product($id)->get_sku() && $doc['items'][0]['id']===$id
            && !$doc['needs_shipping'] && !$doc['coupons'] && !$doc['errors']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && (int)$t['total_tax']===0);
        $result=['items'=>(int)$t['total_items'],'fee'=>(int)$t['total_fees'],'total'=>(int)$t['total_price']];
    }
    WC()->session->destroy_session();
    ow_reply(['begin'=>$now,'id'=>$id,'sku'=>wc_get_product($id)->get_sku(),'status'=>$status,'result'=>$result,'end'=>(int)(microtime(true)*1000)]);
}

exit(1);
