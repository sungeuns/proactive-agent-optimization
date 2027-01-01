<?php
// Only after crossing.php has checked the isolated guest fixture.
if (isset($input['mode'])) {
    shelf_need(array_keys($input)===['mode','keys','zone']&&in_array($input['mode'],['full','blind'],true)
        &&$input['zone']==='04524' && !wc_tax_enabled() && get_woocommerce_currency()==='KRW'
        && get_option('active_plugins')===['woocommerce/woocommerce.php']);
    $ids=get_option('shelf_ids');
    $keys=$input['keys'];
    shelf_need(count($keys)>0 && count($keys)<=64 && count(array_unique($keys))===count($keys)
        && !array_diff($keys,array_keys($ids)));
    $shipping=(int)get_option(get_option('shelf_rates')[$input['zone']])['cost'];
    shelf_need($shipping===4000);
    $rows=[];
    $complete=$input['mode']==='full';
    foreach($keys as $sku) {
        $p=wc_get_product($ids[$sku]);
        shelf_need($p && $p->is_type('simple') && $p->get_sku()===$sku && $p->managing_stock()
            && !$p->backorders_allowed() && !$p->is_virtual() && !$p->is_taxable()
            && $p->get_status()==='publish' && $p->is_purchasable() && $p->is_in_stock());
        $held=$complete?(int)wc_get_held_stock_quantity($p):0;
        $stock=(int)$p->get_stock_quantity();
        $unit=(int)$p->get_price();
        $fee=(int)($complete && $sku===get_option('shelf_extra'));
        $rows[$sku]=[$unit,$shipping,$fee,$stock,$held];
    }
    header('Content-Type: application/json');
    echo wp_json_encode(['rows'=>$rows,'zone'=>$input['zone'],'quantity'=>1,'currency'=>'KRW','at'=>shelf_now()]);
    exit;
}
