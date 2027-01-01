<?php
// Local fixture, appended to a temporary CLI-only Clerk dispatcher.
ck_need(PHP_SAPI==='cli' && ABSPATH===getenv('OW_LAB').'/wordpress/' &&
    getcwd()===getenv('OW_LAB') && DISABLE_WP_CRON && WP_HTTP_BLOCK_EXTERNAL &&
    WC_VERSION==='11.4.1' && !get_current_user_id());

function bank_update($data,$zone){
    $start=ck_now();
    $prices=$data['prices'];
    $fees=$data['fees'];
    ck_need(count($prices)===8 && ($fees===[4000,4000] || $fees===[5000,4000]));
    $keys=array_slice(panel_names(),0,8);
    ck_change(['state'=>[$prices[0],$fees[0],$fees[1],$data['hold']]]);
    foreach($keys as $i=>$sku){
        if(!$i)continue;
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        ck_need(in_array($prices[$i],[95000,96000,98000],true));
        $p->set_sale_price((string)$prices[$i]);
        $p->set_price((string)$prices[$i]);
        if($p->get_changes())$p->save();
    }
    $done=ck_now();
    $counts=ck_counts();
    $items=[];
    foreach($keys as $sku){
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        ck_need($p && $p->get_sku()===$sku && $p->is_in_stock() && $p->is_purchasable()
            && $p->managing_stock() && $p->get_stock_quantity()===1);
        $items[]=[(int)$p->get_price(),(int)wc_get_held_stock_quantity($p)];
    }
    ck_need($zone===0 || $zone===1);
    $fee=(int)get_option(get_option('ck_rates')[$zone])['cost'];
    $at=ck_now();
    return compact('start','done','counts','items','fee','at');
}
ow_reply(match($input['op']){
    'setup'=>panel_seed(),
    'change'=>bank_update($input['changes'],$input['zone']),
    'guest'=>ck_guest($input['zip'],$input['sku']),
    'close'=>ck_close(),
});
