<?php
shelf_need($role==='clerk' && WP_HOME==='http://offerwatch.invalid');
if (in_array($input['op'],['startHold','idle','drop'],true)) {
    require_once '/lab/tools/offerwatch_renew_tracegap_woo.php';
    $target=get_option('shelf_ids')['OW-C'];
    $rate=get_option('shelf_rates')['04524'];
    $dir=$input['dir'];
    shelf_need(is_dir($dir) && str_starts_with($dir,'/tmp/'));
    $inspect=static function() use ($target,$rate) {
        $p=wc_get_product($target);
        shelf_need($p->get_sku()==='OW-C' && $p->get_stock_quantity()===1);
        $held=wc_get_held_stock_quantity($p);
        $total=$held ? null : (int)$p->get_price()+(int)get_option($rate)['cost'];
        return ['at'=>shelf_now(),'held'=>$held,'total'=>$total];
    };
    $observer=new OfferWatchTraceGap($target,$rate,static function($signal) use ($dir,$inspect) {
        $entry=['signal'=>$signal]+$inspect();
        return file_put_contents($dir.'/marks',json_encode($entry,JSON_THROW_ON_ERROR)."\n",FILE_APPEND)!==false;
    });
    if ($input['op']==='idle') {
        $before=$inspect();
        sleep(20);
        $after=$inspect();
        shelf_need(!$observer->incomplete());
        ow_reply(compact('before','after'));
    }
    $p=wc_get_product($target);
    $value=$input['op']==='startHold' ? '96001' : '96000';
    $p->set_sale_price($value);
    $p->set_price($value);
    $p->save();
    if ($input['op']==='startHold') {
        shelf_need(update_option('woocommerce_hold_stock_minutes','1'));
        wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')['OW-C']));
        $observer->afterReservationChange();
    }
    shelf_need(!$observer->incomplete());
    ow_reply($inspect());
}
