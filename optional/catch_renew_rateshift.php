<?php
// In-memory fixture extension, after the shelf CLI and store guard.
if ($input['op']==='rs_init') {
    shelf_release();
    update_option('shelf_extra','');
    update_option('woocommerce_shipping_hide_rates_when_free','yes');
    $keys=get_option('shelf_rates');
    update_option($keys['63122'],['title'=>'Flat','cost'=>'4000','tax_status'=>'none','type'=>'order']);
    $zone=WC_Shipping_Zones::get_zone_matching_package(['destination'=>['country'=>'KR','state'=>'','postcode'=>'63122']]);
    $free=$zone->add_shipping_method('free_shipping');
    shelf_need($free && add_option('rs_free',"woocommerce_free_shipping_{$free}_settings"));
    $ids=get_option('shelf_ids');
    foreach($input['prices'] as $sku=>$value){
        shelf_need(preg_match('/^RS-[0-9]{3}$/D',$sku)&&$value>=95000&&$value<=100000&&!isset($ids[$sku]));
        $p=new WC_Product_Simple();
        $p->set_name('Local '.$sku);
        $p->set_sku($sku);
        $p->set_status('publish');
        $p->set_tax_status('none');
        $p->set_regular_price((string)$value);
        $p->set_price((string)$value);
        $ids[$sku]=$p->save();
    }
    update_option('shelf_ids',$ids);
    ow_reply(array_intersect_key($ids,$input['prices']));
}
if ($input['op']==='rs_set') {
    $key=get_option('rs_free');
    $floor=$input['floor'];
    shelf_need($key && in_array($floor,[95000,100000],true));
    update_option($key,['requires'=>'min_amount','min_amount'=>(string)$floor,'ignore_discounts'=>'no']);
    $ids=get_option('shelf_ids');
    foreach($input['patch'] as $sku=>$n){
        shelf_need(isset($ids[$sku])&&$n>=95000&&$n<=100000);
        $p=wc_get_product($ids[$sku]);
        $p->set_regular_price((string)$n);
        $p->set_price((string)$n);
        $p->save();
    }
    update_option('shelf_extra',$input['fee']?'RS-239':'');
    WC_Cache_Helper::get_transient_version('shipping',true);
    $prices=[];
    foreach($ids as $sku=>$id) if(str_starts_with($sku,'RS-')) {
        $p=wc_get_product($id);
        shelf_need($p->is_purchasable()&&$p->is_in_stock()&&!$p->is_on_sale()&&!$p->is_virtual());
        $prices[$sku]=(int)$p->get_price();
    }
    $rate=(int)get_option(get_option('shelf_rates')['63122'])['cost'];
    $min=(int)get_option($key)['min_amount'];
    shelf_need(!wc_tax_enabled()&&get_option('woocommerce_shipping_hide_rates_when_free')==='yes');
    ow_reply(compact('prices','rate','min')+['at'=>shelf_now(),'fee'=>get_option('shelf_extra')]);
}
