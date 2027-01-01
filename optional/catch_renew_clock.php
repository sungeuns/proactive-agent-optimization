<?php
// This fragment runs after the isolated shelf guard. Never installed on a shop.
if ($input['op']==='clock') {
    global $product, $post;
    update_option('woocommerce_currency_pos','right');
    update_option('woocommerce_price_thousand_sep',',');
    $state=shelf_change($input);
    $base=time()+4;
    $catalog=[];
    foreach (get_option('shelf_ids') as $sku=>$id) {
        $p=wc_get_product($id);
        $d=$input['ends'][$sku];
        shelf_need(in_array($d,[2,4,6,30],true));
        $p->set_date_on_sale_from(time()-1);
        $p->set_date_on_sale_to($base+$d);
        $p->set_sale_price((string)$input['prices'][$sku]);
        $p->set_price((string)$input['prices'][$sku]);
        $p->save();
        $product=wc_get_product($id);
        $post=get_post($id);
        shelf_need($product->is_visible() && $product->is_on_sale() && $product->is_in_stock());
        $html=$product->get_price_html();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $json=$builder->get_structured_data(['product']);
        shelf_need($json['sku']===$sku && count($json['offers'])===1);
        $offer=$json['offers'][0];
        $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
        $unit=(int)$product->get_price('edit');
        shelf_need(strtotime($offer['validThrough'])*1000===$until && $unit===$input['prices'][$sku]);
        $catalog[$sku]=compact('unit','until','html','offer');
    }
    ow_reply(compact('base','state','catalog')+['ready'=>shelf_now()]);
}
