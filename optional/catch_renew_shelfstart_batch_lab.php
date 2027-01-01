<?php
// Fixture extension inserted into the offline Clerk dispatcher by the lab only.
function panel_names(){
    return array_merge(['CL-101'],array_map(fn($n)=>sprintf('SKU-%03d',$n),range(1,15)));
}
function panel_seed(){
    ck_need(ck_setup()===[1,1,0]);
    $ids=[];
    foreach(panel_names() as $i=>$sku){
        if(!$i) $id=ck_product()->get_id();
        else{
            $p=new WC_Product_Simple();
            $p->set_name($sku);
            $p->set_sku($sku);
            $p->set_regular_price('120000');
            $p->set_price('120000');
            $p->set_tax_status('none');
            $p->set_manage_stock(true);
            $p->set_stock_quantity(1);
            $p->set_stock_status('instock');
            $p->set_status('publish');
            $id=$p->save();
        }
        ck_need($id>0);
        $ids[]=[$sku,$id];
    }
    return $ids;
}
function panel_edit($input){
    $prices=$input['prices'];
    ck_need(count($prices)===16);
    $changed=ck_change(['state'=>[$prices[0],$input['fee'],4000,$input['held']],
        'unsupported'=>$input['bad']??'']);
    foreach(panel_names() as $i=>$sku){
        if(!$i)continue;
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        $p->set_sale_price((string)$prices[$i]);
        $p->set_price((string)$prices[$i]);
        $p->set_catalog_visibility(($input['bad']??'')==='hide_last' && $i===15?'hidden':'visible');
        $p->save();
    }
    return ['at'=>ck_now(),'counts'=>$changed['counts']];
}
ow_reply(match($input['op']){
    'setup'=>panel_seed(),
    'change'=>panel_edit($input),
    'guest'=>ck_guest('63122',$input['sku']),
    'close'=>ck_close(),
});
