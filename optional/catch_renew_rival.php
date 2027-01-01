<?php
// In the ephemeral shelf fixture only. Bracket the effective write, not the announcement.
if ($input['op']==='rival') {
    global $product,$post;
    $sku=$input['sku'];
    shelf_need(in_array($sku,['OW-A','OW-B'],true));
    $id=get_option('shelf_ids')[$sku];
    $product=wc_get_product($id);
    $price=$input['price'];
    shelf_need(in_array($price,[95000,96000,97000],true));
    $product->set_date_on_sale_from(time()-15);
    $product->set_date_on_sale_to($input['until']);
    $product->set_sale_price((string)$price);
    $product->set_price((string)$price);
    $before=shelf_now();
    $product->save();
    $product=wc_get_product($id);
    shelf_need($product->is_on_sale() && (int)$product->get_price()===$price && $product->is_in_stock());
    $after=shelf_now();
    $out=compact('before','after','sku','price');
    if ($input['view']){
        $post=get_post($id);
        ob_start();
        woocommerce_template_single_title();
        woocommerce_template_single_price();
        echo wc_get_stock_html($product);
        $html=ob_get_clean();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $offer=$builder->get_structured_data(['product']);
        $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
        shelf_need($offer['sku']===$sku&&strtotime($offer['offers'][0]['validThrough'])*1000===$until);
        $out+=compact('html','offer','until');
    }
    ow_reply($out);
}
