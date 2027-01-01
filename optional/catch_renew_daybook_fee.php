<?php
// Loaded only after local fixture checks, for synthetic RP items.
if ($input['op']==='book_set') {
    $ids=get_option('shelf_ids');
    $prices=$input['prices'];
    shelf_need(count($prices)===12);
    $begin=shelf_now();
    $saved=[];
    foreach(range(1,12) as $i){
        $sku=sprintf('RP-%02d',$i);
        $amount=$prices[$sku];
        $p=wc_get_product($ids[$sku]);
        shelf_need(is_int($amount)&&$amount>=96000&&$amount<=110000);
        shelf_need($p&&$p->get_sku()===$sku&&!$p->is_on_sale());
        $p->set_regular_price((string)$amount);
        $p->set_price((string)$amount);
        $p->save();
        $saved[$sku]=(int)wc_get_product($ids[$sku])->get_price();
    }
    shelf_need(in_array($input['target'],['RP-12','RP-04'],true));
    update_option('rp_shipping',$input['history']?[$input['target'],'63122',6000]:[]);
    ow_reply(['before'=>$begin,'after'=>shelf_now(),'saved'=>$saved,'rule'=>get_option('rp_shipping',[])]);
}
