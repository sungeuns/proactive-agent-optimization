<?php
// Only included after the temporary store's CLI guards.
if ($input['op']==='rp_create') {
    shelf_release();
    update_option('shelf_extra','');
    $keys=get_option('shelf_rates');
    foreach ($keys as $k) update_option($k,['title'=>'Flat','cost'=>'4000','tax_status'=>'none','type'=>'order']);
    WC_Cache_Helper::get_transient_version('shipping',true);
    $all=get_option('shelf_ids');
    $ids=[];
    foreach (range(1,12) as $n){
        $sku=sprintf('RP-%02d',$n);
        $p=new WC_Product_Simple();
        $p->set_name("Sample $sku");
        $p->set_status('publish');
        $p->set_sku($sku);
        $p->set_tax_status('none');
        $p->set_regular_price('96000');
        $p->set_price('96000');
        $ids[$sku]=$p->save();
        shelf_need($ids[$sku] && $p->is_in_stock() && $p->is_purchasable() && $p->needs_shipping());
    }
    update_option('shelf_ids',$all+$ids);
    ow_reply($ids);
}
if ($input['op']==='rp_edit') {
    require __DIR__.'/events.php';
    require __DIR__.'/previous.php';
    $new=new OfferWatchRepriceEvents();
    $new->observe();
    $old=new OfferWatchRateShiftHooks();
    $old->observe();
    $target=$input['sku'];
    $area=$input['area'];
    shelf_need(preg_match('/^RP-(0[1-9]|1[0-2])$/D',$target) && in_array($area,['63122','04524'],true));
    $existing=get_option('rp_shipping',[]);
    $next=$input['add']?[$target,$area,(int)$input['extra']]:[];
    shelf_need($input['add']?!$existing:array_slice($existing,0,2)===[$target,$area]);
    $at=shelf_now();
    shelf_need(update_option('rp_shipping',$next));
    if ($input['notify']){
        do_action('offerwatch_guest_fee_changed',$target,$input['notify']);
    }
    ow_reply(['was'=>$existing,'saved'=>get_option('rp_shipping'),'before'=>$at,'after'=>shelf_now(),
        'events'=>$new->reasons(),'scopes'=>$new->scopes(),'legacy'=>$old->reasons()]);
}
