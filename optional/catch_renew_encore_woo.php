<?php
// Fixture extension for a throwaway store inside the offline harness only.
function encore_replace() {
    $old=wc_get_product(wc_get_product_id_by_sku('SKU-015'));
    ck_need($old && $old->get_status()==='publish');
    $old->set_status('private');
    $old->save();
    $p=new WC_Product_Simple();
    $p->set_name('Replacement');
    $p->set_sku('SKU-NEW');
    $p->set_regular_price('120000');
    $p->set_sale_price('95000');
    $p->set_price('95000');
    $p->set_tax_status('none');
    $p->set_manage_stock(true);
    $p->set_stock_quantity(1);
    $p->set_stock_status('instock');
    $p->set_status('publish');
    $id=$p->save();
    ck_need($id>0);
    return [$p->get_sku(),$id];
}
ow_reply(match($input['op']){
    'setup'=>panel_seed(),
    'change'=>panel_edit($input),
    'replace'=>encore_replace(),
    'guest'=>ck_guest($input['zip'],$input['sku']),
    'close'=>ck_close(),
});
