<?php
// Inserted only into the ephemeral CLI lab, after its ordinary guards.
if ($op==='save' || $op==='read') {
    $begin = db_time();
    $id = wc_get_product_id_by_sku('OW-D');
    db_ok($id && wc_get_price_decimals()===0 && get_woocommerce_currency()==='KRW'
        && !wc_shipping_enabled() && !wc_tax_enabled() && !wc_coupons_enabled());
    $signals = 0;
    if ($op==='save') {
        OfferWatchDropBoard::observe(static function() use (&$signals){$signals++;});
        $x=$input['amount'];
        db_ok(is_int($x) && $x>0 && $x<=999999999);
        $p=wc_get_product($id);
        $p->set_regular_price((string)$x);
        $p->set_price((string)$x);
        db_ok($p->save()===$id && $signals===1);
    }
    $q=wc_get_product($id);
    db_ok($q && get_class($q)==='WC_Product_Simple' && $q->get_sku()==='OW-D'
        && $q->is_virtual() && !$q->needs_shipping() && $q->get_status()==='publish'
        && $q->get_tax_status()==='none' && $q->get_catalog_visibility()==='visible'
        && $q->is_purchasable() && $q->get_stock_quantity()===1 && $q->is_in_stock()
        && !$q->backorders_allowed() && $q->managing_stock() && !wc_get_held_stock_quantity($q));
    $amount=(int)$q->get_price();
    $html=$q->get_price_html();
    db_ok($amount>0 && $q->get_price()===(string)$amount && $q->get_sale_price()===''
        && $q->get_regular_price()===(string)$amount && ($op!=='save' || $amount===$x));
    ow_reply(compact('begin','amount','html')+['end'=>db_time()]);
}
