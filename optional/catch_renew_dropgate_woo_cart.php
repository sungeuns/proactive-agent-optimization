<?php
// Dedicated CLI worker for a single virtual SKU. Never accepts request data or customer IDs.
require_once __DIR__.'/gate.php';
function ow_warm_need($condition) {
    if (!$condition) throw new RuntimeException('Unexpected guest cart at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}
function ow_warm_now(){return (int)floor(microtime(true)*1000);}
ow_warm_need($role==='loopquote' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG &&
    !get_current_user_id() && !wp_using_ext_object_cache() && wp_get_environment_type()==='local' &&
    WC_VERSION==='11.4.1' && get_option('active_plugins')===['woocommerce/woocommerce.php'] &&
    !wc_shipping_enabled() && !wc_tax_enabled() && !wc_coupons_enabled() && !$_COOKIE);
if (!WC()->cart) wc_load_cart();
$id=wc_get_product_id_by_sku('OW-D');
ow_warm_need($id===10);
function ow_warm_quote(int $id): array {
    $begin=ow_warm_now();
    $marker=gate_marker();
    ow_warm_need(!$_COOKIE && !get_current_user_id() && !ob_get_length());
    wc_clear_notices();
    wp_cache_flush();
    $path='/wc/store/v1/cart';
    $empty=rest_do_request(new WP_REST_Request('GET',$path));
    $cart=json_decode(wp_json_encode($empty->get_data()),true,64,JSON_THROW_ON_ERROR);
    ow_warm_need($empty->get_status()===200 && $cart['items']===[] && $cart['items_count']===0 &&
        !$cart['coupons'] && !$cart['errors'] && $cart['totals']['total_price']==='0');
    $guest=WC()->session->get_customer_id();
    ow_warm_need(is_string($guest) && $guest!=='' && WC()->customer->get_id()===0);
    $request=new WP_REST_Request('POST',$path.'/add-item');
    $request->set_header('Nonce',$empty->get_headers()['Nonce']);
    $request->set_header('Content-Type','application/json');
    $request->set_body(wp_json_encode(['id'=>$id,'quantity'=>1]));
    $res=rest_do_request($request);
    $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    $status=$res->get_status();
    $amount=null;
    if ($status===400) {
        ow_warm_need($doc['code']==='woocommerce_rest_product_out_of_stock');
    } else {
        ow_warm_need($res->get_status()===201 && !get_current_user_id() && WC()->customer->get_id()===0 &&
            count($doc['items'])===1 && $doc['items'][0]['quantity']===1 && $doc['items'][0]['sku']==='OW-D' &&
            $doc['items'][0]['id']===$id && !$doc['needs_shipping'] && !$doc['coupons'] && !$doc['errors']);
        $t=$doc['totals'];
        ow_warm_need($t['currency_code']==='KRW' && $t['currency_minor_unit']===0 && $t['total_tax']==='0'
            && (int)$t['total_fees']>=0 && (int)$t['total_fees']<=25000 && $t['total_shipping']===null && (int)$t['total_items']+(int)$t['total_fees']===(int)$t['total_price']
            && $doc['items'][0]['totals']['line_total']===$t['total_items']
            && preg_match('/^[1-9][0-9]{0,8}$/D',$t['total_price']));
        $amount=(int)$t['total_price'];
    }
    WC()->session->destroy_session();
    $_COOKIE=[];
    header_remove();
    ow_warm_need($guest!==WC()->session->get_customer_id() && WC()->cart->is_empty());
    wc_clear_notices();
    $version=gate_version($marker);
    return compact('begin','amount','status','version')+['end'=>ow_warm_now()];
}
while (($command=fgets(STDIN))!==false) {
    ow_warm_need($command==="cart\n");
    $quote=ow_warm_quote($id);
    fwrite(STDOUT,json_encode($quote,JSON_THROW_ON_ERROR)."\n");
    fflush(STDOUT);
}
exit(0);
