<?php
// This helper is injected into a disposable CLI installation. No HTTP server.
shelf_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && !get_current_user_id() &&
    WP_HOME==='http://offerwatch.invalid' && !wp_using_ext_object_cache());
const TB_SKUS=['OW-Q','OW-S'];

function tb_drafts(): array {
    $orders=[];
    foreach (['livecross_draft','twin_single'] as $key) {
        $o=wc_get_order(get_option($key));
        shelf_need($o && $o->get_created_via()==='livecross' &&
            $o->has_status('checkout-draft') && !$o->get_customer_id());
        $orders[]=$o;
    }
    shelf_need($orders[0]->get_id()!==$orders[1]->get_id());
    return $orders;
}

function tb_write(array $ids, array $in): array {
    global $wpdb;
    shelf_need(wp_cache_flush());
    $pool=$in['pool'];
    $stock=$in['stock'];
    $unit=$in['unit'];
    $hold=$in['hold'];
    foreach (tb_drafts() as $order) wc_release_stock_for_order($order);
    $parent=wc_get_product($ids['OW-BED']);
    $parent->set_manage_stock($pool!=='separate');
    $parent->set_stock_quantity($pool!=='separate'?$stock:null);
    $parent->set_stock_status('instock');
    $parent->save();
    foreach (TB_SKUS as $i=>$sku) {
        $own=$pool==='separate' || ($pool==='mixed' && $i===0);
        $v=wc_get_product($ids[$sku]);
        shelf_need($v->get_sku()===$sku && $v->get_parent_id()===$ids['OW-BED']);
        $v->set_manage_stock($own);
        $v->set_stock_quantity($own?$stock:null);
        $v->set_stock_status('instock');
        $v->set_sale_price((string)$unit);
        $v->set_price((string)$unit);
        $v->save();
    }
    WC_Product_Variable::sync($ids['OW-BED']);
    wc_delete_product_transients($ids['OW-BED']);
    shelf_need(wp_cache_flush());
    $drafts=tb_drafts();
    foreach ($drafts as $i=>$order) {
        if (!$hold[$i]) continue;
        $items=array_values($order->get_items());
        shelf_need(count($items)===1 && $items[0]->get_variation_id()===$ids[TB_SKUS[$i]]);
        $items[0]->set_quantity($hold[$i]);
        shelf_need($items[0]->save()>0);
        wc_reserve_stock_for_order($order);
    }
    $rows=$wpdb->get_results("SELECT product_id,order_id,stock_quantity FROM {$wpdb->wc_reserved_stock}
        WHERE expires>NOW() ORDER BY order_id",ARRAY_A);
    shelf_need(!$wpdb->last_error && count($rows)===count(array_filter($hold)));
    $manager=$stocks=$held=$free=[];
    foreach (TB_SKUS as $i=>$sku) {
        $v=wc_get_product($ids[$sku]);
        $managed=$v->get_stock_managed_by_id();
        $own=$pool==='separate' || ($pool==='mixed' && $i===0);
        shelf_need($managed===($own?$ids[$sku]:$ids['OW-BED']));
        $allocated=0;
        $matches=0;
        foreach ($rows as $row) {
            if ((int)$row['order_id']===$drafts[$i]->get_id()) {
                shelf_need((int)$row['product_id']===$managed && (int)$row['stock_quantity']===$hold[$i]);
                ++$matches;
            }
            if ((int)$row['product_id']===$managed) $allocated+=(int)$row['stock_quantity'];
        }
        shelf_need($matches===($hold[$i]?1:0) &&
            $v->get_stock_quantity()===$stock && (int)$v->get_price()===$unit &&
            $allocated===(int)wc_get_held_stock_quantity($v) && $allocated<=$stock);
        $manager[]=$managed;
        $stocks[]=$stock;
        $held[]=$allocated;
        $free[]=$stock-$allocated;
    }
    return compact('manager','held','free')+['stock'=>$stocks,'reservations'=>count($rows)];
}

function tb_html(array $ids): string {
    global $product,$post;
    shelf_need(wp_cache_flush());
    $post=get_post($ids['OW-BED']);
    $product=wc_get_product($ids['OW-BED']);
    ob_start();
    try {
        woocommerce_variable_add_to_cart();
        return ob_get_contents();
    } finally {
        ob_end_clean();
    }
}

function tb_api(array $ids): array {
    shelf_need(wp_cache_flush());
    $rows=[];
    foreach (TB_SKUS as $sku) {
        $req=new WP_REST_Request('GET','/wc/store/v1/products/'.$ids[$sku]);
        $res=rest_do_request($req);
        shelf_need($res->get_status()===200);
        $rows[]=wp_json_encode(rest_get_server()->response_to_data($res,false));
    }
    return $rows;
}

function tb_seller(array $ids): array {
    shelf_need(wp_cache_flush());
    return twinbell_read(wc_get_product($ids['OW-Q']),wc_get_product($ids['OW-S']));
}

function tb_cart(array $ids,array $in): array {
    shelf_need(wp_cache_flush() && !get_current_user_id());
    $qty=$in['qty'];
    $nonce=null;
    $send=static function(string $route,?array $data=null) use (&$nonce) {
        $request=new WP_REST_Request($data===null?'GET':'POST','/wc/store/v1/cart'.$route);
        if ($data!==null) {
            shelf_need($nonce);
            $request->set_header('Nonce',$nonce);
            $request->set_header('Content-Type','application/json');
            $request->set_body(wp_json_encode($data));
        }
        $response=rest_do_request($request);
        $body=json_decode(wp_json_encode($response->get_data()),true,64,JSON_THROW_ON_ERROR);
        $status=$response->get_status();
        shelf_need(!get_current_user_id() && WC()->customer->get_id()===0);
        if ($status===200 || $status===201) {
            $nonce=$response->get_headers()['Nonce']??null;
            shelf_need($nonce && !$body['coupons'] && $body['totals']['currency_code']==='KRW');
        }
        return [$status,$body];
    };
    try {
        [$status,$cart]=$send('');
        shelf_need($status===200 && !$cart['items'] && !$cart['items_count'] && !$cart['errors']);
        $address=['country'=>'KR','state'=>'','postcode'=>'04524'];
        [$status,$cart]=$send('/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        shelf_need($status===200 && !$cart['items'] && !$cart['errors']);
        $steps=[];
        $added=true;
        foreach ($in['reverse']?[1,0]:[0,1] as $i) {
            if (!$qty[$i]) continue;
            $sku=TB_SKUS[$i];
            [$status,$doc]=$send('/add-item',['id'=>$ids[$sku],'quantity'=>$qty[$i]]);
            shelf_need(in_array($status,[201,400,409],true));
            $error=$doc['code']??($doc['errors'][0]['code']??null);
            shelf_need($error===null || is_string($error));
            $steps[]=compact('sku','status','error');
            if ($status!==201 || $error!==null) {
                $added=false;
                break;
            }
        }
        [$status,$cart]=$send('');
        shelf_need($status===200);
        $actual=[0,0];
        foreach ($cart['items'] as $line) {
            $i=array_search($line['sku'],TB_SKUS,true);
            shelf_need($i!==false && $actual[$i]===0 && $line['id']===$ids[TB_SKUS[$i]] &&
                $line['variation'][0]['value']===LCS_SIZES[TB_SKUS[$i]]);
            $actual[$i]=$line['quantity'];
        }
        $controller=new Automattic\WooCommerce\StoreApi\Utilities\CartController();
        $codes=$controller->get_cart_errors()->get_error_codes();
        $errors=array_values(array_unique(array_merge($codes,array_column($cart['errors'],'code'))));
        $sums=$cart['totals'];
        $shipping=(int)$sums['total_shipping'];
        $total=(int)$sums['total_price'];
        shelf_need((int)$sums['total_items']+$shipping===$total && !(int)$sums['total_tax'] &&
            !(int)$sums['total_fees'] && $cart['items_count']===array_sum($actual));
        if (array_sum($actual)>0) {
            $rates=$cart['shipping_rates'][0]['shipping_rates'];
            shelf_need($cart['shipping_address']['postcode']==='04524' && $cart['has_calculated_shipping'] &&
                count($rates)===1 && $rates[0]['selected'] && $rates[0]['method_id']==='flat_rate' && $shipping===4000);
        }
        $valid=$added && $actual===$qty && !$errors;
        return compact('qty','steps','actual','valid','total','shipping','errors')+['cart'=>$valid?$total:null];
    } finally {
        if (WC()->session) {
            $guest=WC()->session->get_customer_id();
            WC()->session->destroy_session();
            WC()->cart->empty_cart(false);
            WC()->shipping()->reset_shipping();
            shelf_need(WC()->session->get_customer_id()!==$guest && WC()->cart->is_empty());
        }
    }
}

if ($input['op']==='tb_setup') {
    $order=new WC_Order();
    $order->set_status('checkout-draft');
    $order->set_created_via('livecross');
    $order->set_currency('KRW');
    $order->save();
    shelf_need($order->add_product(wc_get_product(get_option('shelf_ids')['OW-S']),1)>0);
    shelf_need(add_option('twin_single',$order->save()));
    ow_reply(shelf_counts());
}
if ($input['op']==='tb_close') {
    foreach (tb_drafts() as $draft) {
        wc_release_stock_for_order($draft);
        $draft->delete(true);
    }
    ow_reply(shelf_counts());
}
if ($input['op']==='cb_worker' && str_starts_with($input['mode'],'tb_')) {
    $mode=$input['mode'];
    $ids=get_option('shelf_ids');
    if ($mode==='tb_seller') require_once '/lab/tools/offerwatch_renew_twinbell_woo.php';
    cb_send(['ready'=>$mode]);
    while (($command=fgets(STDIN,8192))!==false) {
        if ($command==="close\n") {
            cb_send(['closed'=>$mode]);
            exit(0);
        }
        $args=json_decode($command,true,32,JSON_THROW_ON_ERROR);
        $value=match ($mode) {
            'tb_write'=>tb_write($ids,$args),
            'tb_html'=>tb_html($ids),
            'tb_api'=>tb_api($ids),
            'tb_seller'=>tb_seller($ids),
            'tb_cart'=>tb_cart($ids,$args),
        };
        cb_send(['value'=>$value]);
    }
    exit(1);
}
