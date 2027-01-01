<?php
if ($input['op']==='outbid') {
    global $product,$post;
    $sku=$input['sku'];
    $rate=$input['rate'];
    $price=$input['price'];
    shelf_need(in_array($sku,['OW-A','OW-B'],true) && is_int($rate) && $rate>=2000 && $rate<=6000);
    shelf_need(is_int($price) && $price>=95000 && $price<=97000);
    $key=get_option('shelf_rates')['04524'];
    $before=shelf_now();
    update_option($key,['title'=>'Flat','cost'=>(string)$rate,'tax_status'=>'none','type'=>'order']);
    WC_Cache_Helper::get_transient_version('shipping',true);
    $id=get_option('shelf_ids')[$sku];
    $product=wc_get_product($id);
    $product->set_date_on_sale_from(time()-15);
    $product->set_date_on_sale_to($input['until']);
    $product->set_sale_price((string)$price);
    $product->set_price((string)$price);
    $product->save();
    $product=wc_get_product($id);
    shelf_need($product->is_on_sale() && (int)$product->get_price()===$price && $product->is_in_stock());
    $after=shelf_now();
    $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
    $out=compact('before','after','sku','price','rate','until');
    if ($input['view']){
        require '/lab/tools/offerwatch_renew_outbid.php';
        $post=get_post($id);
        ob_start();
        woocommerce_template_single_title();
        woocommerce_template_single_price();
        echo wc_get_stock_html($product);
        $html=ob_get_clean();
        $read=static function() use($product) {
            $builder=new WC_Structured_Data();
            $builder->generate_product_data($product);
            return $builder->get_structured_data(['product']);
        };
        $offer=$read();
        add_filter('woocommerce_structured_data_product_offer','ow_outbid_mark',20,2);
        $marked=$read();
        remove_filter('woocommerce_structured_data_product_offer','ow_outbid_mark',20);
        $found=[];
        foreach ($marked['offers'][0]['shippingDetails'] as $detail) {
            if (isset($detail['shippingRate'])) $found[]=$detail['shippingRate']['value'];
        }
        shelf_need($found===[$rate] && strtotime($offer['offers'][0]['validThrough'])*1000===$until);
        $out+=compact('html','offer','marked');
    }
    ow_reply($out);
}
