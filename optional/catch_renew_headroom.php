<?php
// A private disposable Woo fixture. Never submit checkout or take any payment.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local' || WC_VERSION!=='11.4.1'
    || !preg_match('~^/tmp/ow-wc-[a-z0-9_]+$~D',getenv('OW_LAB'))) exit(1);
function hr_need($b,$why='state') {if(!$b) throw new RuntimeException('headroom-'.$why);}
function hr_time(){return (int)floor(microtime(true)*1000);}
function hr_item($n){
    $sku='WX-'.(101+$n);
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    hr_need($p && $p->get_sku()===$sku && $p->is_type('simple') && $p->get_status()==='publish');
    return $p;
}
function hr_orders(){
    global $wpdb;
    $count=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$count(array_keys(wc_get_order_statuses())), $count(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock")];
}
function hr_reset(){
    $id=get_option('hr_fixture_order',0);
    if($id){
        $o=wc_get_order($id);
        hr_need($o && $o->has_status('checkout-draft') && $o->get_created_via()==='ow-lab' && !$o->get_customer_id(),'unrelated');
        wc_release_stock_for_order($o);
        $o->delete(true);
        delete_option('hr_fixture_order');
    }
    hr_need(hr_orders()===[0,0,0],'count');
}
function hr_hold($mask){
    hr_reset();
    hr_need(is_int($mask)&&$mask>=0&&$mask<=65535);
    if(!$mask)return;
    $o=new WC_Order();
    $o->set_created_via('ow-lab');
    $o->set_status('checkout-draft');
    $o->set_currency('KRW');
    $o->save();
    hr_need($o->has_status('checkout-draft'),'draft');
    update_option('hr_fixture_order',$o->get_id(),false);
    for($i=0;$i<16;$i++)if($mask&(1<<$i))hr_need($o->add_product(hr_item($i),1)>0,'line');
    $o->save();
    (new Automattic\WooCommerce\Checkout\Helpers\ReserveStock())->reserve_stock_for_order($o,10);
}
function hr_read(){
    global $post,$product;
    $rows=[];
    for($n=0;$n<16;$n++){
        $product=hr_item($n);
        $id=$product->get_id();
        $post=get_post($id);
        $p=$product;
        ob_start();
        woocommerce_template_single_price();
        $price=ob_get_clean();
        $stock=wc_get_stock_html($p);
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($p);
        $schema=$builder->get_structured_data(['product']);
        $resp=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
        $data=json_decode(wp_json_encode($resp->get_data()),true,64,JSON_THROW_ON_ERROR);
        hr_need($resp->get_status()===200 && $data['sku']===$p->get_sku() && $schema['sku']===$data['sku'],'public');
        $doc=array_intersect_key($data,array_flip(['sku','on_sale','is_purchasable','is_in_stock','is_on_backorder','low_stock_remaining','stock_availability','sold_individually']));
        $doc['price']=$data['prices']['price'];
        $doc['currency']=$data['prices']['currency_code'];
        $doc['limits']=array_intersect_key($data['add_to_cart'],array_flip(['minimum','maximum','multiple_of']));
        $held=(int)wc_get_held_stock_quantity($p);
        $units=$p->get_stock_quantity();
        hr_need($units===1&&$p->managing_stock()&&!$p->backorders_allowed(),'units');
        $rows[]=[$p->get_sku(),(int)$p->get_price(),$p->is_on_sale(),$units,$held,$units>$held,
            $price,$stock,$schema['offers'],$doc,hr_time()];
    }
    return $rows;
}
$begin=hr_time();
$op=$input['op'];
$rows=[];
switch($op){
case 'seed':
    hr_reset();
    update_option('woocommerce_manage_stock','yes');
    update_option('woocommerce_hold_stock_minutes',10);
    for($i=0;$i<16;$i++){
        $p=hr_item($i);
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_backorders('no');
        $p->save();
    }
    break;
case 'hold':hr_hold($input['mask']);break;
case 'read':$rows=hr_read();break;
case 'reset':hr_reset();break;
default:exit(1);
}
ow_reply([$begin,hr_time(),hr_orders(),$rows]);
