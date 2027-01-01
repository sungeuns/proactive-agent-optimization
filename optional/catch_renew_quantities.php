<?php
/** Local CLI-only fixture. Never expose this in an installed store. */
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
if (PHP_SAPI!=='cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || WP_DEBUG
    || get_current_user_id() || wp_get_environment_type()!=='local'
    || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);

function qu_need($condition) {
    if (!$condition) throw new RuntimeException('Unexpected quantity fixture');
}
function qu_product() {
    $product=wc_get_product(wc_get_product_id_by_sku('QTY-1'));
    qu_need($product && $product->is_type('simple') && $product->get_sku()==='QTY-1'
        && $product->get_status()==='publish' && $product->get_price()==='30000'
        && $product->managing_stock());
    return $product;
}
function qu_edit($in) {
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    qu_need(current_user_can('manage_woocommerce'));
    qu_need(in_array($in['count'],[0,1,2,3,4],true)
        && in_array($in['mode'],['no','notify','yes','single'],true)
        && in_array($in['format'],['','no_amount'],true));
    $flag=$in['mode'];
    if (!$in['index']) {
        foreach (['manage_stock'=>'yes','notify_low_stock_amount'=>'2','notify_no_stock_amount'=>'0',
            'hold_stock_minutes'=>'60','notify_low_stock'=>'no','notify_no_stock'=>'no',
            'hide_out_of_stock_items'=>'no','currency'=>'KRW','price_num_decimals'=>'0',
            'coming_soon'=>'no','price_thousand_sep'=>','] as $key=>$v) {
            update_option('woocommerce_'.$key,$v);
        }
        $p=new WC_Product_Simple();
        $p->set_name('QTY-1');
        $p->set_sku('QTY-1');
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price('30000');
        $p->set_manage_stock(true);
    } else $p=qu_product();
    update_option('woocommerce_stock_format',$in['format']);
    $p->set_sold_individually($flag==='single');
    $p->set_backorders($flag==='single'?'no':$flag);
    $p->set_stock_quantity($in['count']);
    $p->save();
    return $p->get_sku();
}
function qu_truth($p) {
    global $wpdb;
    return [
        'stock'=>$p->get_stock_quantity('edit'),'mode'=>$p->get_backorders('edit'),
        'single'=>$p->is_sold_individually(),'format'=>get_option('woocommerce_stock_format'),
        'status'=>$p->get_stock_status('edit'),'low'=>wc_get_low_stock_amount($p),
        'held'=>wc_get_held_stock_quantity($p),
        'reserved'=>(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock"),
        'orders'=>count(wc_get_orders(['limit'=>1,'return'=>'ids'])),
        'meta'=>(int)get_post_meta($p->get_id(),'_stock',true),
        'backorder'=>array_map(static fn($q)=>$p->is_on_backorder($q),range(1,4)),
    ];
}
function qu_public() {
    global $product,$post;
    $product=qu_product();
    $pid=$product->get_id();
    $post=get_post($pid);
    ob_start();
    woocommerce_simple_add_to_cart();
    $html=ob_get_clean();
    $builder=new WC_Structured_Data();
    $builder->generate_product_data($product);
    $schema=$builder->get_structured_data(['product']);
    $res=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$pid));
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    qu_need($res->get_status()===200 && !get_current_user_id() && $doc['sku']==='QTY-1'
        && $schema['sku']==='QTY-1');
    $api=array_intersect_key($doc,array_flip(['sku','is_in_stock','is_purchasable','is_on_backorder',
        'sold_individually','low_stock_remaining','stock_availability','add_to_cart']));
    return ['before'=>qu_truth($product),'html'=>$html,'offers'=>$schema['offers'],
        'api'=>$api,'api_price'=>$doc['prices']['price'],'api_status'=>$res->get_status()];
}
function qu_call($p,$qty,$nonce=null) {
    $request=$qty ? new WP_REST_Request('POST','/wc/store/v1/cart/add-item') :
        new WP_REST_Request('GET','/wc/store/v1/cart');
    if ($qty) {
        qu_need(is_string($nonce) && $nonce!=='');
        $request->set_header('Nonce',$nonce);
        $request->set_header('Content-Type','application/json');
        $request->set_body(wp_json_encode(['id'=>$p->get_id(),'quantity'=>$qty]));
    }
    $response=rest_do_request($request);
    $doc=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
    $code=$response->get_status();
    qu_need(!get_current_user_id() && WC()->customer->get_id()===0);
    if ($code>=400) {
        $name=$doc['code']??'';
        qu_need(is_string($name) && preg_match('/^[A-Za-z0-9_-]{1,150}$/D',$name));
        return [null,['status'=>$code,'error'=>$name]];
    }
    $headers=$response->get_headers();
    qu_need(!empty($headers['Cart-Token']) && !empty($headers['Nonce'])
        && is_array($doc['items']) && count($doc['items'])<=1);
    $item=$doc['items'][0]??null;
    $info=['status'=>$code,'errors'=>count($doc['errors']),'count'=>$doc['items_count'],
        'lines'=>count($doc['items']),'items_total'=>$doc['totals']['total_items'],
        'currency'=>$doc['totals']['currency_code']];
    if ($item) {
        qu_need($item['id']===$p->get_id() && $item['sku']==='QTY-1');
        $info+=['sku'=>$item['sku'],'quantity'=>$item['quantity'],
            'price'=>$item['prices']['price'],'line'=>$item['totals']['line_total'],
            'limits'=>$item['quantity_limits'],'allow'=>$item['backorders_allowed'],
            'badge'=>$item['show_backorder_badge'],'wait'=>$p->is_on_backorder($item['quantity'])];
    }
    return [$headers['Nonce'],$info];
}
function qu_cart($in) {
    $p=qu_product();
    $q=$in['q'];
    qu_need(in_array($q,[1,2,3],true) && in_array($in['prior'],[0,1],true));
    try {
        [$nonce,$empty]=qu_call($p,0);
        qu_need($empty['lines']===0 && $empty['status']===200);
        $seed=null;
        if ($in['prior']) {
            [$nonce,$seed]=qu_call($p,1,$nonce);
            qu_need($seed['status']===201 && $seed['quantity']===1);
        }
        [, $result]=qu_call($p,$q,$nonce);
        return ['q'=>$q,'prior'=>$in['prior'],'empty'=>$empty,'seed'=>$seed,'result'=>$result];
    } finally {
        if (WC()->session) WC()->session->destroy_session();
    }
}
$op=$input['op'];
$answer=match($op) {
    'edit'=>['sku'=>qu_edit($input)],
    'public'=>qu_public(),
    'cart'=>qu_cart($input),
    'after'=>qu_truth(qu_product()),
};
ow_reply($answer);
