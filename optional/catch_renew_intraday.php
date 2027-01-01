<?php
// Loaded inside the isolated test shop only. Capture the saved amount on Woo's hook.
if ($input['op']==='span_save') {
    $sku=$input['sku'];
    shelf_need(preg_match('/^RP-(0[1-9]|1[0-2])$/D',$sku));
    $id=get_option('shelf_ids')[$sku];
    $p=wc_get_product($id);
    shelf_need($p && $p->get_sku()===$sku && $p->get_type()==='simple' && !$p->is_on_sale());
    $price=$input['total']-4000;
    shelf_need(is_int($price) && $price>=94000 && $price<=118000);
    $p->set_stock_status($input['available']?'instock':'outofstock');
    $p->set_regular_price((string)$price);
    $p->set_price((string)$price);
    $events=[];
    $record=static function($k,$saved) use($id,&$events){
        if ($k!==$id) return;
        $tick=shelf_now();
        $flat=get_option(get_option('shelf_rates')['63122']);
        shelf_need($flat['cost']==='4000' && !$saved->is_virtual() && $saved->get_tax_status()==='none');
        $events[]=[$tick,(int)$saved->get_price()+(int)$flat['cost'],(int)($saved->is_in_stock() && $saved->is_purchasable())];
    };
    add_action('woocommerce_update_product',$record,20,2);
    $before=shelf_now();
    $p->save();
    $after=shelf_now();
    remove_action('woocommerce_update_product',$record,20);
    $stored=wc_get_product($id);
    ow_reply(['before'=>$before,'after'=>$after,'events'=>$events,
       'saved'=>[(int)$stored->get_price()+4000,(int)$stored->is_in_stock()]]);
}
