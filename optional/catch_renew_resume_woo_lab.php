<?php
// The synthetic writer lives only in the temporary, isolated shop.
shelf_need($role==='clerk' && WP_HOME==='http://offerwatch.invalid');
if ($input['op']==='write') {
    $dir=$input['dir'];
    shelf_need(is_dir($dir) && str_starts_with($dir,'/tmp/'));
    $kind=$input['kind'];
    $ready=hrtime(true);
    shelf_need(touch($dir.'/ready'));
    while(!is_file($dir.'/at-end')) {
        shelf_need(hrtime(true)-$ready<10000000000);
        usleep(1000);
    }
    $start=hrtime(true);
    if ($kind==='price') {
        $p=wc_get_product(get_option('shelf_ids')['OW-A']);
        $p->set_sale_price('96001');
        $p->set_price('96001');
        $p->save();
    } elseif ($kind==='reserve') {
        wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')['OW-C']));
    } elseif ($kind==='rate') {
        $key=get_option('shelf_rates')[$input['zone']];
        $cfg=get_option($key);
        $cfg['cost']=(string)((int)$cfg['cost']+1);
        shelf_need(update_option($key,$cfg));
        WC_Cache_Helper::get_transient_version('shipping',true);
    } else throw new RuntimeException('Bad writer');
    $finish=hrtime(true);
    shelf_need(touch($dir.'/done'));
    ow_reply(compact('ready','start','finish'));
}
if ($input['op']==='bad') {
    $p=wc_get_product(get_option('shelf_ids')[$input['sku']]);
    $p->set_status($input['kind']==='private'?'private':'publish');
    $p->set_virtual($input['kind']==='virtual');
    $p->set_backorders($input['kind']==='orders'?'yes':'no');
    $p->set_catalog_visibility($input['kind']==='hidden'?'hidden':'visible');
    $p->set_date_on_sale_to($input['kind']==='end'?time()+1000:null);
    $p->save();
    ow_reply(['kind'=>$input['kind']]);
}
if ($input['op']==='expanded') {
    $ids=get_option('shelf_ids');
    foreach(range(1,24) as $i) {
        $sku=sprintf('EX-%02d',$i);
        $p=new WC_Product_Simple();
        $p->set_name($sku);
        $p->set_sku($sku);
        $p->set_regular_price((string)(95000+$i));
        $p->set_price((string)(95000+$i));
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity($i);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $ids[$sku]=$p->save();
        shelf_need($ids[$sku]>0);
    }
    shelf_need(update_option('shelf_ids',$ids));
    ow_reply($ids);
}
