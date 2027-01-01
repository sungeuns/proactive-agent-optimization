<?php
// Loaded only inside the temporary CLI fixture after the offline shelf guard.
if ($input['op']==='outbid') {
    global $product,$post;
    $sku=$input['sku'];
    $price=$input['price'];
    $view=$input['view'];
    $before=shelf_now();
    shelf_need(in_array($sku,['OW-A','OW-B'],true) && is_int($price) && $price>=95000 && $price<=101000);
    $key=get_option('shelf_rates')['04524'];
    $free=get_option('ow_minimum_key');
    if (!$free) {
        shelf_need(!$view);
        $zone=WC_Shipping_Zones::get_zone_matching_package(['destination'=>[
            'country'=>'KR','postcode'=>'04524','state'=>'','city'=>'','address'=>'','address_2'=>''
        ]]);
        $id=$zone->add_shipping_method('free_shipping');
        shelf_need($id>0);
        $free="woocommerce_free_shipping_{$id}_settings";
        update_option('ow_minimum_key',$free);
        update_option('woocommerce_shipping_hide_rates_when_free','yes');
    }
    // Only enrollment or the explicit rate-change controls can edit the tariff.
    $write=!$view || is_int($input['rate']) || ($input['rate'][2]??false);
    if ($write) {
        [$min,$cost]=is_int($input['rate'])?[100000,$input['rate']]:$input['rate'];
        shelf_need(in_array($min,[99000,100000],true) && is_int($cost) && $cost>=2000 && $cost<=5000);
        update_option($key,['title'=>'Flat','cost'=>(string)$cost,'tax_status'=>'none','type'=>'order']);
        update_option($free,['title'=>'Free','requires'=>'min_amount','min_amount'=>(string)$min,'ignore_discounts'=>'no']);
        WC_Cache_Helper::get_transient_version('shipping',true);
    }
    $minimum=(int)get_option($free)['min_amount'];
    $paid=(int)get_option($key)['cost'];
    $rate=$price>=$minimum?0:$paid;
    $id=get_option('shelf_ids')[$sku];
    $product=wc_get_product($id);
    $product->set_date_on_sale_from(time()-15);
    $product->set_date_on_sale_to($input['until']);
    $product->set_sale_price((string)$price);
    $product->set_price((string)$price);
    $product->save();
    $product=wc_get_product($id);
    shelf_need($product->is_on_sale() && (int)$product->get_price()===$price && $product->is_in_stock());
    $until=$product->get_date_on_sale_to()->getTimestamp()*1000;
    $after=shelf_now();
    $out=compact('before','after','sku','price','rate','until','minimum','paid','write');
    if ($view){
        $post=get_post($id);
        ob_start();
        woocommerce_template_single_title();
        woocommerce_template_single_price();
        echo wc_get_stock_html($product);
        $html=ob_get_clean();
        $builder=new WC_Structured_Data();
        $builder->generate_product_data($product);
        $offer=$builder->get_structured_data(['product']);
        $marked=$offer;
        $matches=0;
        foreach ($marked['offers'][0]['shippingDetails'] as &$row) {
            if (($row['shippingDestination'][0]['postalCode']??[])===['04524']){
                shelf_need(!isset($row['shippingRate']));
                $row['shippingRate']=['@type'=>'MonetaryAmount','currency'=>'KRW','value'=>$rate];
                ++$matches;
            }
        }
        unset($row);
        shelf_need($matches===1 && strtotime($offer['offers'][0]['validThrough'])*1000===$until);
        $out+=compact('html','offer','marked');
    }
    ow_reply($out);
}
