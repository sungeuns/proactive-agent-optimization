<?php
// Loaded after shelf fixture guards in isolated CLI only.
if ($input['op']==='bulletin'){
    global $product,$post;
    $before=shelf_now();
    $key=get_option('shelf_rates')['63122'];
    if ($input['set']!==null){
        [$cost,$packing]=$input['set'];
        shelf_need(in_array($cost,[4000,4001],true) && in_array($packing,[0,1],true));
        if((int)get_option($key)['cost']!==$cost){
            update_option($key,['title'=>'Flat','cost'=>(string)$cost,'tax_status'=>'none','type'=>'order']);
            WC_Cache_Helper::get_transient_version('shipping',true);
        }
        update_option('shelf_extra',$packing?'OW-A':'');
    }
    $id=get_option('shelf_ids')['OW-A'];
    $product=wc_get_product($id);
    $post=get_post($id);
    $unit=(int)$product->get_price();
    $stock=$product->get_stock_quantity()-wc_get_held_stock_quantity($product);
    $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
    $charge=(int)get_option($key)['cost'];
    $fee=(int)(get_option('shelf_extra')==='OW-A');
    shelf_need($product->is_in_stock() && $product->is_purchasable() && $product->is_on_sale() &&
        $unit===95000 && $stock===8192 && !wc_tax_enabled() && $until>$before);
    $identity=implode('|',['lab','OW-A','KR','63122','KRW',1,'guest',$unit,$charge,$fee,$stock,$until]);
    $tag=substr(hash('sha256',$identity),0,24);
    ob_start();
    woocommerce_template_single_title();
    woocommerce_template_single_price();
    echo wc_get_stock_html($product);
    $html=ob_get_clean();
    $builder=new WC_Structured_Data();
    $builder->generate_product_data($product);
    $offer=$builder->get_structured_data(['product']);
    $after=shelf_now();
    ow_reply(compact('before','after','stock','unit','charge','fee','until','tag','html','offer'));
}
