<?php
// Injected only into the private, command-line WooCommerce fixture.
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache());

function ub_write(int $units): void {
    shelf_need(in_array($units,[0,1,2,3],true));
    $draft=wc_get_order(get_option('livecross_draft'));
    shelf_need($draft && $draft->get_created_via()==='livecross' &&
        $draft->has_status('checkout-draft') && !$draft->get_customer_id());
    $items=array_values($draft->get_items());
    shelf_need(count($items)===1 && $items[0] instanceof WC_Order_Item_Product);
    $line=$items[0];
    $product=$line->get_product();
    shelf_need($product && $product->get_sku()==='OW-Q' &&
        $product->get_stock_managed_by_id()===$product->get_id() &&
        $product->managing_stock() && !$product->backorders_allowed());
    $same=$units>0 && (int)wc_get_held_stock_quantity($product)===$units;
    if ($units && !$same) {
        $line->set_quantity($units);
        shelf_need($line->save()>0 && $line->get_quantity()===$units);
    }
    $pipe=fopen(__DIR__.'/unit.fifo','wb');
    shelf_need(is_resource($pipe));
    if ($same) {
        // No synthetic renewal on a duplicate command.
        $before=hrtime(true);
        $after=hrtime(true);
        $state='none';
        $units=null;
    } elseif ($units) {
        $before=hrtime(true);
        wc_reserve_stock_for_order($draft);
        $after=hrtime(true);
        $state='held';
    } else {
        $before=hrtime(true);
        wc_release_stock_for_order($draft);
        $after=hrtime(true);
        $state='free';
    }
    $at=intdiv($after,1000);
    $event=compact('at','state','units');
    $line=json_encode($event,JSON_THROW_ON_ERROR)."\n";
    shelf_need(fwrite($pipe,$line)===strlen($line) && fflush($pipe));
    fclose($pipe);
    ow_reply(['before'=>intdiv($before,1000),'after'=>$at,'pulse'=>$event]);
}

function ub_witness(int $id): array {
    global $wpdb;
    // One managed variation, a single checkout draft and no other order states.
    $sql=$wpdb->prepare("SELECT m.meta_value AS stock,
        (SELECT COALESCE(SUM(s.stock_quantity),0) FROM {$wpdb->wc_reserved_stock} s
          WHERE s.product_id=m.post_id AND s.expires>NOW()) AS held
        FROM {$wpdb->postmeta} m WHERE m.post_id=%d AND m.meta_key='_stock'", $id);
    $rows=$wpdb->get_results($sql,ARRAY_A);
    shelf_need(count($rows)===1);
    foreach ($rows[0] as $x) {
        shelf_need(is_numeric($x) && (float)(int)$x===(float)$x && $x>=0 && $x<=3);
    }
    $stock=(int)$rows[0]['stock'];
    $held=(int)$rows[0]['held'];
    $free=$stock-$held;
    return compact('stock','held','free');
}

function ub_quote(int $id): array {
    shelf_need(wp_cache_flush());
    $data=lcs_products();
    $seller=$data['seller']['OW-Q'];
    $api=$data['api']['OW-Q'];
    $product=wc_get_product($id);
    shelf_need($seller['match'] && $api['id']===$id && $product &&
        $product->get_stock_managed_by_id()===$id && $product->managing_stock() &&
        !$product->backorders_allowed() && !$product->is_sold_individually() &&
        !$seller['fee'] && $api['unit']===(int)$product->get_price());
    $stock=$product->get_stock_quantity();
    $free=$seller['free'];
    $held=$stock-$free;
    $unit=$api['unit'];
    $shipping=$data['rates']['04524'];
    $totals=[];
    foreach ([1,2] as $quantity) {
        $totals[]=$seller['quote']['04524']!==null && $free>=$quantity
            ? $quantity*$unit+$shipping : null;
    }
    return compact('unit','shipping','stock','held','free','totals');
}

if ($input['op']==='ub_write') ub_write($input['units']);
if ($input['op']==='cb_worker' && in_array($input['mode'],['witness','quote'],true)) {
    $mode=$input['mode'];
    $queen=(int)get_option('shelf_ids')['OW-Q'];
    shelf_need($queen>0);
    cb_send(['ready'=>$mode]);
    while (($command=fgets(STDIN,32))!==false) {
        if ($command==="close\n") {
            cb_send(['closed'=>$mode]);
            exit(0);
        }
        shelf_need($command==="read\n");
        cb_send(qb_measure(static fn()=> $mode==='witness'?ub_witness($queen):ub_quote($queen)));
    }
    exit(1);
}
