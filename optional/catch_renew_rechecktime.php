<?php
// Inserted only in the guarded disposable store, after shelf functions.
if ($input['op']==='prepareTimer') {
    $state=shelf_change($input);
    update_option('woocommerce_hold_stock_minutes','1');
    $drafts=get_option('shelf_drafts');
    foreach(get_option('shelf_ids') as $sku=>$id){
        if(isset($drafts[$sku]))continue;
        $o=new WC_Order();
        $o->set_status('checkout-draft');
        $o->set_created_via('ow-shelf');
        $o->set_currency('KRW');
        $o->save();
        shelf_need($o->add_product(wc_get_product($id),1)>0);
        $drafts[$sku]=$o->save();
    }
    update_option('shelf_drafts',$drafts);
    ow_reply(['state'=>$state,'counts'=>shelf_counts(),'at'=>shelf_now()]);
}
if ($input['op']==='timerAction') {
    global $wpdb;
    $sku=$input['sku'];
    $id=get_option('shelf_ids')[$sku];
    $o=wc_get_order(get_option('shelf_drafts')[$sku]);
    shelf_need($id && $o && $o->has_status('checkout-draft') && $o->get_created_via()==='ow-shelf');
    $after=$input['after'];
    shelf_need(is_int($after) && abs(shelf_now()-$after)<8000);
    while(($n=$after-shelf_now())>0)usleep(min($n*1000,10000));
    $start=shelf_now();
    if($input['release'])wc_release_stock_for_order($o);
    else wc_reserve_stock_for_order($o);
    $held=(int)wc_get_held_stock_quantity(wc_get_product($id));
    $until=(int)$wpdb->get_var($wpdb->prepare("SELECT UNIX_TIMESTAMP(expires) FROM {$wpdb->wc_reserved_stock} WHERE product_id=%d",$id))*1000;
    ow_reply(compact('sku','start','held','until')+['end'=>shelf_now()]);
}
if ($input['op']==='timerSale') {
    global $wpdb, $product, $post;
    update_option('woocommerce_currency_pos','right');
    update_option('woocommerce_price_thousand_sep',',');
    update_option('shelf_extra','OW-F');
    $catalog=[];
    foreach(get_option('shelf_ids') as $sku=>$id) {
        $p=wc_get_product($id);
        $due=(int)$wpdb->get_var($wpdb->prepare("SELECT UNIX_TIMESTAMP(expires) FROM {$wpdb->wc_reserved_stock} WHERE product_id=%d",$id))*1000;
        $held=(int)wc_get_held_stock_quantity($p);
        shelf_need($held===1 && $due>shelf_now());
        $until=$due+($sku==='OW-B'?5000:3000);
        $p->set_date_on_sale_from(time()-1);
        $p->set_date_on_sale_to((int)($until/1000));
        $p->set_sale_price('96000');
        $p->set_price('96000');
        $p->save();
        $product=wc_get_product($id);
        $post=get_post($id);
        $html=$product->get_price_html();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $data=$builder->get_structured_data(['product']);
        $offer=$data['offers'][0];
        $unit=(int)$product->get_price('edit');
        shelf_need($unit===96000 && $product->is_on_sale() && strtotime($offer['validThrough'])*1000===$until);
        $catalog[$sku]=compact('unit','due','held','html','offer','until');
    }
    ow_reply(['catalog'=>$catalog,'ready'=>shelf_now()]);
}
