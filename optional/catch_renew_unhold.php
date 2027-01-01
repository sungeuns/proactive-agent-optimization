<?php
/** CLI-only time study for a disposable store. Never enqueue customer actions. */
use Automattic\WooCommerce\Checkout\Helpers\ReserveStock;
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
function uh_need($value) { if (!$value) throw new RuntimeException('Unexpected clock fixture'); }
uh_need(PHP_SAPI==='cli' && WP_HTTP_BLOCK_EXTERNAL && DISABLE_WP_CRON && !WP_DEBUG
    && !get_current_user_id() && wp_get_environment_type()==='local' && WC_VERSION==='11.4.1'
    && get_option('active_plugins')===['woocommerce/woocommerce.php']);
function uh_now(){return (int)floor(microtime(true)*1000);}
function uh_wait($ms) {
    uh_need(is_int($ms) && abs(uh_now()-$ms)<10000);
    while(($n=$ms-uh_now())>0)usleep(min($n*1000,20000));
}
function uh_product($key) {
    static $map=[];
    if (!isset($map[$key])) {
        $p=wc_get_product(wc_get_product_id_by_sku('UH-'.$key));
        uh_need($p && $p->get_sku()==='UH-'.$key && $p->is_type('simple')
            && $p->get_status()==='publish' && $p->get_price()==='30000' && $p->managing_stock()
            && !$p->backorders_allowed());
        $map[$key]=$p;
    }
    return $map[$key];
}
function uh_refs() { return ['A','B','C','D','E','F','G','H','C2','F2','H2']; }
function uh_counts() {
    global $wpdb;
    $n=fn($st)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$st]));
    return [$n(array_keys(wc_get_order_statuses())), $n(['wc-checkout-draft']),$n(['wc-cancelled']),
        (int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->wc_reserved_stock}")];
}
function uh_setup() {
    uh_need(uh_counts()===[0,0,0,0] && get_option('uh_local_refs')===false);
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no',
        'notify_no_stock'=>'no','hold_stock_minutes'=>'1','currency'=>'KRW',
        'price_num_decimals'=>'0','coming_soon'=>'no'] as $k=>$v) update_option('woocommerce_'.$k,$v);
    foreach (range('A','H') as $key) {
        $p=new WC_Product_Simple();
        $p->set_name('UH-'.$key);
        $p->set_sku('UH-'.$key);
        $p->set_regular_price('30000');
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $p->save();
    }
    $refs=[];
    foreach (uh_refs() as $alias) {
        $o=new WC_Order();
        $o->set_created_via('ow-unhold');
        $o->set_status('checkout-draft');
        $o->set_currency('KRW');
        $o->save();
        uh_need($o->add_product(uh_product($alias[0]),1)>0);
        $o->save();
        uh_need($o->has_status('checkout-draft'));
        $refs[$alias]=$o->get_id();
    }
    uh_need(add_option('uh_local_refs',$refs));
    return ['counts'=>uh_counts(),'at'=>uh_now()];
}
function uh_order($alias) {
    $id=get_option('uh_local_refs')[$alias]??0;
    $o=wc_get_order($id);
    uh_need($o && !$o->get_customer_id() && $o->get_created_via()==='ow-unhold'
        && $o->has_status(['checkout-draft','cancelled']));
    return $o;
}
function uh_snapshot($key) {
    global $wpdb;
    $p=uh_product($key);
    $s=uh_now();
    $held=(int)wc_get_held_stock_quantity($p);
    $data=$wpdb->get_results($wpdb->prepare(
        "SELECT order_id,stock_quantity,UNIX_TIMESTAMP(timestamp) stamp,UNIX_TIMESTAMP(expires) due,expires>NOW() alive
        FROM {$wpdb->wc_reserved_stock} WHERE product_id=%d ORDER BY order_id",$p->get_id()));
    uh_need(is_array($data));
    $lines=[];
    foreach ($data as $r) {
        $alias=array_search((int)$r->order_id,get_option('uh_local_refs'),true);
        uh_need($alias!==false && $alias[0]===$key && (int)$r->stock_quantity===1);
        $lines[]=[$alias,(int)$r->stamp,(int)$r->due,(int)$r->alive];
    }
    return [$s,uh_now(),$p->get_stock_quantity(),$held,$lines];
}
function uh_watch() {
    global $events;
    $events=[];
    foreach (['woocommerce_update_product','woocommerce_product_set_stock',
        'woocommerce_product_set_stock_status','woocommerce_product_object_updated_props'] as $hook) {
        add_action($hook,static function($product) use ($hook){
            global $events;
            $p=is_object($product)?$product:wc_get_product($product);
            if($p && str_starts_with($p->get_sku(),'UH-'))$events[]=[$hook,substr($p->get_sku(),3),uh_now()];
        },20,1);
    }
    foreach ([10,20] as $priority) {
        add_action('woocommerce_order_status_cancelled',static function($id)use($priority){
            global $events;
            $alias=array_search((int)$id,get_option('uh_local_refs'),true);
            uh_need($alias!==false);
            $events[]=['cancel'.$priority,$alias,uh_now(),uh_snapshot($alias[0])];
        },$priority,1);
    }
    add_action('woocommerce_order_status_changed',static function($id,$from,$to) {
        global $events;
        $alias=array_search((int)$id,get_option('uh_local_refs'),true);
        uh_need($alias!==false);
        $events[]=['status',$alias,uh_now(),$from,$to];
    },20,3);
    add_action('woocommerce_order_note_added',static function($id,$order){
        global $events;
        $alias=array_search((int)$order->get_id(),get_option('uh_local_refs'),true);
        uh_need($alias!==false);
        $events[]=['note',$alias,uh_now()];
    },20,2);
}
function uh_act($op,$alias) {
    $o=uh_order($alias);
    uh_need($o->has_status('checkout-draft'));
    $start=uh_now();
    if ($op==='reserve') {
        if ($alias==='G') (new ReserveStock())->reserve_stock_for_order($o,2);
        else wc_reserve_stock_for_order($o);
    } elseif ($op==='cancel') {
        uh_need($o->update_status('cancelled') && $o->has_status('cancelled'));
    } elseif ($op==='direct') {
        wc_release_stock_for_order($o);
    } else exit(1);
    return [$op,$alias,$start,uh_now(),uh_snapshot($alias[0])];
}
function uh_guest() {
    $history=[];
    $nonce=null;
    try {
        foreach (array_merge([''],range('A','H')) as $key) {
            if ($key) {
                WC()->cart->empty_cart();
                uh_need(WC()->cart->is_empty());
                $p=uh_product($key);
                $req=new WP_REST_Request('POST','/wc/store/v1/cart/add-item');
                $req->set_header('Nonce',$nonce);
                $req->set_header('Content-Type','application/json');
                $req->set_body(wp_json_encode(['id'=>$p->get_id(),'quantity'=>1]));
            } else $req=new WP_REST_Request('GET','/wc/store/v1/cart');
            $begin=uh_now();
            $res=rest_do_request($req);
            $end=uh_now();
            $status=$res->get_status();
            uh_need(!get_current_user_id() && WC()->customer->get_id()===0);
            $doc=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
            if ($status===400) {
                uh_need($doc['code']==='woocommerce_rest_product_partially_out_of_stock');
                $line=$doc['code'];
            } else {
                $nonce=$res->get_headers()['Nonce']??null;
                uh_need($nonce && !empty($res->get_headers()['Cart-Token']) && $doc['errors']===[]
                    && $doc['totals']['currency_code']==='KRW');
                if ($key) {
                    uh_need($status===201 && count($doc['items'])===1);
                    $item=$doc['items'][0];
                    uh_need($item['sku']==='UH-'.$key && !$item['backorders_allowed'] && !$item['show_backorder_badge']);
                    $line=[$item['sku'],$item['quantity'],$doc['items_count'],(int)$item['totals']['line_total'],(int)$doc['totals']['total_items']];
                } else {
                    uh_need($status===200 && !$doc['items'] && !$doc['items_count']);
                    $line=[];
                }
            }
            $history[]=[$begin,$end,$status,$line];
        }
    } finally {
        if (WC()->session) WC()->session->destroy_session();
    }
    return $history;
}
function uh_tick($i,$base) {
    global $events,$wpdb;
    $beg=uh_now();
    foreach(range('A','H') as $key)uh_product($key);
    uh_watch();
    $target=($i+$base)*1000;
    uh_wait($target+50);
    $pre=array_map('uh_snapshot',range('A','H'));
    $db=(int)$wpdb->get_var('SELECT UNIX_TIMESTAMP(NOW())');
    uh_wait($target+170);
    $acts=match($i){
        0=>array_map(static fn($key)=>uh_act('reserve',$key),range('A','H')),
        7=>[uh_act('cancel','A')],
        13=>[uh_act('direct','B')],
        18=>[uh_act('cancel','C'),uh_act('reserve','C2')],
        20=>[uh_act('reserve','D')],
        29=>[uh_act('cancel','C2')],
        32=>[uh_act('direct','H')],
        34=>[uh_act('reserve','H2')],
        60=>[uh_act('reserve','F2')],
        74=>[uh_act('direct','F2')],
        default=>[],
    };
    uh_wait($target+550);
    $receipt=array_map('uh_snapshot',range('A','H'));
    $cart=uh_guest();
    return ['tick'=>$i,'begin'=>$beg,'db'=>$db,'pre'=>$pre,'acts'=>$acts,'events'=>$events,
        'receipt'=>$receipt,'cart'=>$cart,'counts'=>uh_counts(),'end'=>uh_now()];
}
function uh_close() {
    global $events;
    uh_watch();
    $p=uh_product('A');
    $checks=[];
    foreach ([2,1] as $qty) {
        $p->set_stock_quantity($qty);
        $p->save();
        $checks[]=(int)get_post_meta($p->get_id(),'_stock',true);
    }
    $control=$events;
    foreach(uh_refs() as $alias){
        $o=uh_order($alias);
        wc_release_stock_for_order($o);
        $o->delete(true);
    }
    delete_option('uh_local_refs');
    return ['control'=>$control,'checks'=>$checks,'counts'=>uh_counts(),'at'=>uh_now()];
}
ow_reply(match($input['op']){
    'setup'=>uh_setup(),
    'tick'=>uh_tick($input['tick'],$input['base']),
    'close'=>uh_close(),
});
