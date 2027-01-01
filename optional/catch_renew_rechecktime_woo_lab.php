<?php
shelf_need($role==='clerk' && WP_HOME==='http://offerwatch.invalid');
if (in_array($input['op'],['prepare','extend','rebook','probe','finish','controls'],true)) {
    require_once '/lab/tools/offerwatch_renew_rechecktime_woo.php';
    $ids=get_option('shelf_ids');
    $drafts=get_option('watch_drafts',[]);
    $draft=static function($sku,$quantity,$minutes) use (&$drafts,$ids) {
        $order=new WC_Order();
        $order->set_status('checkout-draft');
        $order->set_created_via('ow-watch');
        $order->set_currency('KRW');
        $order->save();
        shelf_need($order->add_product(wc_get_product($ids[$sku]),$quantity)>0);
        $drafts[$sku][]=$order->save();
        update_option('woocommerce_hold_stock_minutes',(string)$minutes);
        wc_reserve_stock_for_order($order);
    };
    if ($input['op']==='prepare') {
        shelf_need(!$drafts);
        foreach ($ids as $sku=>$id) {
            $p=wc_get_product($id);
            $p->set_stock_quantity($sku==='OW-H'?2:3);
            $p->save();
        }
        foreach ($input['holds'] as $sku=>$holds) {
            foreach ($holds as [$qty,$minutes]) $draft($sku,$qty,$minutes);
        }
        shelf_need(add_option('watch_drafts',$drafts));
        ow_reply([true]);
    }
    if ($input['op']==='extend') {
        update_option('woocommerce_hold_stock_minutes','1');
        wc_reserve_stock_for_order(wc_get_order($drafts['OW-E'][0]));
        wc_release_stock_for_order(wc_get_order($drafts['OW-F'][1]));
        ow_reply([true]);
    }
    if ($input['op']==='rebook') {
        $draft('OW-F',2,1);
        $draft('OW-G',3,1);
        shelf_need(update_option('watch_drafts',$drafts));
        ow_reply([true]);
    }
    if ($input['op']==='finish') {
        foreach ($drafts as $orders) foreach ($orders as $id) {
            $order=wc_get_order($id);
            shelf_need($order && $order->get_created_via()==='ow-watch' && !$order->get_customer_id());
            wc_release_stock_for_order($order);
            $order->delete(true);
        }
        ow_reply(shelf_counts());
    }
    if ($input['op']==='controls') {
        $bad=0;
        foreach ([[],[true],[0],[-1],[1.5],['1'],[1000000],array_fill(0,33,1)] as $invalid) {
            try { OfferWatchRecheckTime::plan($ids['OW-A'],$invalid); }
            catch (InvalidArgumentException $e) { $bad++; }
        }
        add_filter('woocommerce_hold_stock_for_checkout','__return_false');
        $mismatch=OfferWatchRecheckTime::plan($ids['OW-A'],[1,2,3]);
        remove_filter('woocommerce_hold_stock_for_checkout','__return_false');
        ow_reply(compact('bad','mismatch'));
    }
    $measure=static function($fn) {
        global $wpdb;
        $a=hrtime(true);
        $n=$wpdb->num_queries;
        $rows=$fn();
        return ['rows'=>$rows,'queries'=>$wpdb->num_queries-$n,'ns'=>hrtime(true)-$a];
    };
    $listing=$measure(static function() {
        $req=new WP_REST_Request('GET','/wc/store/v1/products');
        $req->set_param('per_page',100);
        $res=rest_do_request($req);
        shelf_need($res->get_status()===200);
        $result=[];
        $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        foreach ($data as $p) {
            $open=$p['is_in_stock'] && $p['is_purchasable'];
            $lim=$p['add_to_cart']['maximum'];
            $result[$p['sku']]=[$open,array_map(static fn($q)=>$open && $lim>=$q,[1,2,3])];
        }
        return $result;
    });
    $estimate=$measure(static function() use ($ids) {
        return array_map(static fn($id)=>OfferWatchRecheckTime::plan($id,[1,2,3]),$ids);
    });
    $earliest=$measure(static function() use ($ids) {
        global $wpdb;
        return array_map(static function($id) use ($wpdb) {
            $delay=$wpdb->get_var($wpdb->prepare(
                "SELECT TIMESTAMPDIFF(SECOND,NOW(),MIN(expires)) FROM {$wpdb->wc_reserved_stock}
                 WHERE product_id=%d AND expires>NOW()",$id));
            return $delay===null ? null : (int)$delay;
        },$ids);
    });
    ow_reply(compact('listing','estimate','earliest'));
}
