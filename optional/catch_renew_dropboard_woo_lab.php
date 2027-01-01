<?php
// Synthetic edits, public confirmations and fresh guest carts never run in the exporter.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
require_once '/lab/tools/offerwatch_renew_dropboard_woo.php';
function db_ok($ok) {
    if (!$ok) throw new RuntimeException('Unexpected lab state at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS, 1)[0]['line']);
}
function db_time(){ return (int)floor(microtime(true)*1000); }
db_ok(!get_current_user_id() && !WP_DEBUG && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON);
$op = $input['op'];
if ($op === 'setup') {
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'30','currency'=>'KRW','price_num_decimals'=>'0',
        'default_country'=>'KR','allowed_countries'=>'all','ship_to_countries'=>'disabled',
        'enable_coupons'=>'no','hide_out_of_stock_items'=>'no','calc_taxes'=>'no',
        'default_customer_address'=>'base','coming_soon'=>'no'] as $k=>$v)update_option('woocommerce_'.$k,$v);
    $ids=[];
    foreach ([...OfferWatchDropBoard::SKUS,'OW-Z'] as $sku) {
        $p=new WC_Product_Simple();
        $p->set_name('Demo '.$sku);
        $p->set_sku($sku);
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $p->set_tax_status('none');
        $p->set_virtual(true);
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $ids[$sku]=$p->save();
        db_ok($ids[$sku]);
    }
    ow_reply($ids);
}
if ($op === 'edit') {
    $signals=[];
    OfferWatchDropBoard::observe(static function() use (&$signals){$signals[]=db_time();});
    $p=wc_get_product(wc_get_product_id_by_sku($input['sku']));
    $price=$input['price'];
    if ($price !== null) {
        $p->set_regular_price((string)$price);
        $p->set_price((string)$price);
    } else {
        $p->set_stock_quantity($input['qty']);
        $p->set_stock_status($input['qty']?'instock':'outofstock');
    }
    $changes=array_keys($p->get_changes());
    $begin=db_time();
    db_ok($p->save());
    ow_reply(compact('signals','begin','changes')+['end'=>db_time()]);
}
if ($op === 'list') {
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_param('per_page',100);
    $res=rest_do_request($req);
    db_ok($res->get_status()===200);
    $items=[];
    foreach(json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR) as $row) {
        $sku=$row['sku'];
        $p=wc_get_product($row['id']);
        db_ok($row['prices']['currency_code']==='KRW' && $row['prices']['currency_minor_unit']===0);
        $items[$sku]=[$row['id'],$row['prices']['price'],$row['is_in_stock'],$row['is_purchasable'],$p->get_price_html()];
    }
    ow_reply(['at'=>db_time(),'items'=>$items]);
}
if ($op === 'cart') {
    $sku=$input['sku'];
    $id=wc_get_product_id_by_sku($sku);
    $begin=db_time();
    $path='/wc/store/v1/cart';
    $empty=rest_do_request(new WP_REST_Request('GET',$path));
    db_ok($empty->get_status()===200 && $empty->get_data()['items']===[] && !$empty->get_data()['items_count']);
    $req=new WP_REST_Request('POST',$path.'/add-item');
    $req->set_header('Nonce',$empty->get_headers()['Nonce']);
    $req->set_header('Content-Type','application/json');
    $req->set_body(wp_json_encode(['id'=>$id,'quantity'=>1]));
    $res=rest_do_request($req);
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $status=$res->get_status();
    db_ok(!get_current_user_id() && WC()->customer->get_id()===0);
    if ($status===400) {
        $result=['error'=>$doc['code']];
    } else {
        $t=$doc['totals'];
        db_ok($status===201 && count($doc['items'])===1 && $doc['items'][0]['quantity']===1
            && $doc['items'][0]['sku']===$sku && $doc['items'][0]['id']===$id
            && !$doc['needs_shipping'] && !$doc['coupons'] && !$doc['errors']
            && $t['currency_code']==='KRW' && $t['currency_minor_unit']===0);
        $result=array_intersect_key($t,array_flip(['total_price','total_shipping','total_items','total_fees','total_tax']));
    }
    WC()->session->destroy_session();
    ow_reply(compact('begin','status','result')+['end'=>db_time()]);
}
if ($op === 'guard') {
    if ($input['bad']==='fee')add_action('woocommerce_cart_calculate_fees',static function(){});
    if ($input['bad']==='currency')add_filter('woocommerce_currency',static fn()=>'USD');
    if ($input['bad']==='tax')add_filter('pre_option_woocommerce_calc_taxes',static fn()=>'yes');
    if ($input['bad']==='shipping')add_filter('pre_option_woocommerce_ship_to_countries',static fn()=>'all');
    if ($input['bad']==='hidden') {
        $p=wc_get_product(wc_get_product_id_by_sku('OW-H'));
        $p->set_catalog_visibility('hidden');
        $p->save();
    }
    try {ow_reply([OfferWatchDropBoard::read('2026-01-01')]);}
    catch (RuntimeException $e){ow_reply([]);}
}
if ($op === 'close') {
    global $wpdb;
    ow_reply([count(wc_get_orders(['limit'=>-1,'return'=>'ids'])),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}"),
        count(get_users(['role'=>'customer','fields'=>'ids']))]);
}
exit(1);
