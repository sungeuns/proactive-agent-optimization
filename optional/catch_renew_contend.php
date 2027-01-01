<?php
/** Temporary local guest fixture. No checkout submission. */
use Automattic\WooCommerce\Checkout\Helpers\ReserveStock;
use Automattic\WooCommerce\Checkout\Helpers\ReserveStockException;

require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function ct_ok($b) { if (!$b) throw new RuntimeException('Unexpected hold fixture'); }
ct_ok(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && wp_get_environment_type()==='local'
    && get_option('active_plugins')===['woocommerce/woocommerce.php'] && WC_VERSION==='11.4.1');
function ct_clock() {return (int)floor(microtime(true)*1000000);}
function ct_item($letter) {
    ct_ok(in_array($letter,['A','B'],true));
    $p=wc_get_product(wc_get_product_id_by_sku('RACE-'.$letter));
    ct_ok($p && $p->is_type('simple') && $p->get_sku()==='RACE-'.$letter
        && $p->get_status()==='publish' && $p->get_price()==='30000'
        && $p->managing_stock() && !$p->backorders_allowed());
    return $p;
}
function ct_lines($label) {
    ct_ok(in_array($label,['A','B','AA','AB','BA'],true));
    return array_count_values(str_split($label));
}
function ct_counts() {
    global $wpdb;
    $n=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$n(array_keys(wc_get_order_statuses())), $n(['wc-checkout-draft']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock")];
}
function ct_load($k) {
    $ids=get_option('ct_synthetic_ids');
    ct_ok(is_int($k) && isset($ids[$k]));
    $o=wc_get_order($ids[$k]);
    ct_ok($o && $o->has_status('checkout-draft') && $o->get_created_via()==='ow-contend'
        && !$o->get_customer_id());
    return $o;
}
function ct_label($draft) {
    $label='';
    foreach ($draft->get_items() as $line) {
        $p=$line->get_product();
        $label.=str_repeat(substr($p->get_sku(),5),$line->get_quantity());
    }
    return $label;
}
function ct_init($in) {
    global $wpdb;
    ct_ok(ct_counts()===[0,0,0] && get_option('ct_synthetic_ids')===false);
    $engines=[];
    foreach ([$wpdb->postmeta,$wpdb->wc_reserved_stock] as $table) {
        $engines[]=$wpdb->get_var($wpdb->prepare('SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s',$table));
    }
    if (!$in['j']) {
        foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no',
            'notify_no_stock'=>'no','hold_stock_minutes'=>'10','currency'=>'KRW',
            'price_num_decimals'=>'0','coming_soon'=>'no'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    }
    foreach (['A','B'] as $i=>$letter) {
        if (!$in['j']) {
            $p=new WC_Product_Simple();
            $p->set_name('RACE-'.$letter);
            $p->set_sku('RACE-'.$letter);
            $p->set_regular_price('30000');
            $p->set_tax_status('none');
            $p->set_status('publish');
            $p->set_manage_stock(true);
            $p->set_backorders('no');
        } else $p=ct_item($letter);
        $p->set_stock_quantity($in['stock'][$i]);
        $p->set_stock_status('instock');
        $p->save();
    }
    ct_ok(ct_item('A')->get_id()<ct_item('B')->get_id());
    $ids=[];
    foreach ($in['orders'] as $label) {
        $o=new WC_Order();
        $o->set_created_via('ow-contend');
        $o->set_status('checkout-draft');
        $o->set_currency('KRW');
        $o->save();
        foreach (ct_lines($label) as $letter=>$qty) ct_ok($o->add_product(ct_item($letter),$qty)>0);
        $o->save();
        ct_ok($o->has_status('checkout-draft') && ct_label($o)===$label);
        $ids[]=$o->get_id();
    }
    ct_ok(add_option('ct_synthetic_ids',$ids));
    return ['engines'=>$engines,'counts'=>ct_counts(),'at'=>ct_clock()];
}
function ct_inventory() {
    $data=[];
    foreach (['A','B'] as $l) {
        $p=ct_item($l);
        $data[]=[$p->get_stock_quantity(),(int)get_post_meta($p->get_id(),'_stock',true),(int)wc_get_held_stock_quantity($p)];
    }
    return $data;
}
function ct_state() {
    global $wpdb;
    $start=ct_clock();
    $ids=get_option('ct_synthetic_ids');
    $book=array_fill(0,count($ids),[0,0]);
    $products=[ct_item('A')->get_id(),ct_item('B')->get_id()];
    $rows=$wpdb->get_results("SELECT order_id, product_id, stock_quantity, expires>NOW() alive FROM {$wpdb->wc_reserved_stock}");
    ct_ok(is_array($rows));
    foreach ($rows as $row) {
        $k=array_search((int)$row->order_id,$ids,true);
        $i=array_search((int)$row->product_id,$products,true);
        ct_ok($k!==false && $i!==false && !$book[$k][$i] && (int)$row->alive===1 && $row->stock_quantity>0);
        $book[$k][$i]=(int)$row->stock_quantity;
    }
    return ['start'=>$start,'ledger'=>$book,'inventory'=>ct_inventory(),'counts'=>ct_counts(),'end'=>ct_clock()];
}
function ct_gate($file) {
    $deadline=ct_clock()+20000000;
    while (!is_file($file)) {
        ct_ok(ct_clock()<$deadline);
        clearstatcache(true,$file);
        usleep(500);
    }
    $stamp=(int)file_get_contents($file);
    ct_ok($stamp>0 && $stamp<$deadline);
    while (($diff=$stamp-ct_clock())>0) usleep(min(500,max(20,$diff-100)));
    return $stamp;
}
function ct_try($k,$pause=null,$barrier=null) {
    $order=ct_load($k);
    $label=ct_label($order);
    $map=[ct_item('A')->get_id()=>'A',ct_item('B')->get_id()=>'B'];
    $queries=[];
    $released=0;
    $probe=static function($sql,$pid,$oid) use (&$queries,&$released,$order,$map,$pause) {
        if ((int)$oid===$order->get_id()) {
            $queries[]=[$map[$pid],ct_clock()];
            if ($pause && $map[$pid]==='B' && !$released) {
                touch($pause.'-paused');
                $released=ct_gate($pause.'-resume');
            }
        }
        return $sql;
    };
    add_filter('woocommerce_query_for_reserved_stock',$probe,10,3);
    $result='ok';
    $helper=new ReserveStock();
    if ($barrier) $barrier();
    $begin=ct_clock();
    try {
        $helper->reserve_stock_for_order($order,10);
    } catch (ReserveStockException $e) {
        $result=$e->getErrorCode();
    }
    $end=ct_clock();
    remove_filter('woocommerce_query_for_reserved_stock',$probe,10);
    return ['index'=>$k,'request'=>$label,'start'=>$begin,'queries'=>$queries,'resume'=>$released,
        'end'=>$end,'result'=>$result];
}
function ct_cart($label) {
    $nonce=null;
    $request=static function($p=null,$qty=0) use (&$nonce) {
        $r=$p ? new WP_REST_Request('POST','/wc/store/v1/cart/add-item') : new WP_REST_Request('GET','/wc/store/v1/cart');
        if ($p) {
            $r->set_header('Nonce',$nonce);
            $r->set_header('Content-Type','application/json');
            $r->set_body(wp_json_encode(['id'=>$p->get_id(),'quantity'=>$qty]));
        }
        $res=rest_do_request($r);
        $code=$res->get_status();
        $nonce=$res->get_headers()['Nonce']??null;
        $d=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        ct_ok(!get_current_user_id() && WC()->customer->get_id()===0);
        if ($code>=400) return [$code,[],0,0];
        ct_ok($nonce && $d['errors']===[] && $d['totals']['currency_code']==='KRW');
        $units=[0,0];
        foreach ($d['items'] as $line) {
            $i=array_search($line['sku'],['RACE-A','RACE-B'],true);
            ct_ok($i!==false && !$units[$i] && !$line['backorders_allowed'] && !$line['show_backorder_badge']);
            $units[$i]=$line['quantity'];
        }
        return [$code,$units,$d['items_count'],(int)$d['totals']['total_items']];
    };
    $history=[$request()];
    foreach (ct_lines($label) as $l=>$qty) {
        $part=$request(ct_item($l),$qty);
        $history[]=$part;
        if ($part[0]!==201) break;
    }
    return $history;
}
function ct_run($in) {
    $k=$in['k'];
    $dir=__DIR__.'/g'.$in['j'];
    $start=ct_clock();
    $label=ct_label(ct_load($k));
    $cart=ct_cart($label);
    $inventory=ct_inventory();
    $ready=ct_clock();
    $stamp=0;
    $barrier=static function() use ($in,$dir,$k,&$stamp) {
        touch($dir.'-ready'.$k);
        $stamp=ct_gate($dir.($in['intervene']?'-go'.$k:'-go'));
    };
    try {
        $attempt=ct_try($k,$in['intervene'] && !$k ? $dir:null,$barrier);
        return ['start'=>$start,'cart'=>$cart,'inventory'=>$inventory,'ready'=>$ready,'gate'=>$stamp,'attempt'=>$attempt];
    } finally {
        if (WC()->session) WC()->session->destroy_session();
    }
}
function ct_clear($remove) {
    $at=ct_clock();
    foreach (array_keys(get_option('ct_synthetic_ids')) as $i) {
        $o=ct_load($i);
        wc_release_stock_for_order($o);
        if ($remove) $o->delete(true);
    }
    if ($remove) delete_option('ct_synthetic_ids');
    return ['start'=>$at,'counts'=>ct_counts(),'inventory'=>ct_inventory(),'end'=>ct_clock()];
}
ct_ok(is_int($input['j']) && $input['j']>=0 && $input['j']<=38);
ow_reply(match($input['op']) {
    'init'=>ct_init($input),
    'guest'=>ct_run($input),
    'reserve'=>ct_try($input['k']),
    'state'=>ct_state(),
    'release'=>ct_clear(false),
    'close'=>ct_clear(true),
});
