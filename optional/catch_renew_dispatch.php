<?php
// Inserted after the guard of the shelf fixture, only in an ephemeral lab.
function dispatch_timed($in) {
    global $product, $post;
    $state=shelf_change($in);
    $catalog=[];
    $base=time()+2;
    foreach ($in['ends'] as $sku=>$delta) {
        shelf_need(in_array($sku,['OW-A','OW-B','OW-C'],true) && in_array($delta,[3,5,7],true));
        $id=get_option('shelf_ids')[$sku];
        $p=wc_get_product($id);
        $p->set_date_on_sale_from($base-15);
        $p->set_date_on_sale_to($base+$delta);
        $p->set_price((string)$in['prices'][$sku]);
        $p->save();
        $product=wc_get_product($id);
        $post=get_post($id);
        shelf_need($product->is_on_sale() && $product->is_in_stock() && $product->is_visible());
        ob_start();
        woocommerce_template_single_title();
        woocommerce_template_single_price();
        echo wc_get_stock_html($product);
        $html=ob_get_clean();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $offer=$builder->get_structured_data(['product']);
        $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
        shelf_need($offer['sku']===$sku && count($offer['offers'])===1 &&
            strtotime($offer['offers'][0]['validThrough'])*1000===$until);
        $catalog[$sku]=compact('html','offer','until');
    }
    return compact('base','state','catalog')+['ready'=>shelf_now()];
}
if ($input['op']==='timed') ow_reply(dispatch_timed($input));
