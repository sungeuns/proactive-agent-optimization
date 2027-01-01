<?php
// Loaded only by the isolated, throwaway CLI shop. No checkout submission.
use Automattic\WooCommerce\Checkout\Helpers\ReserveStock;
use Automattic\WooCommerce\Checkout\Helpers\ReserveStockException;

if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || WC_VERSION !== '11.4.1' || !function_exists('fg_create')) exit(1);

function fr_counts(): array {
    $count=static fn($status)=>count(wc_get_orders(['limit'=>-1,'return'=>'ids','status'=>$status]));
    return [$count(array_keys(wc_get_order_statuses())), $count(['wc-checkout-draft'])];
}

function fr_create(array $lines): array {
    ib_ok(fr_counts()===[0,0] && !get_option('fr_drafts'));
    update_option('woocommerce_hold_stock_minutes','10');
    $drafts=[];
    foreach ($lines as $qty) {
        $o=new WC_Order();
        $o->set_created_via('ow-firstrecall');
        $o->set_status('checkout-draft');
        $o->set_currency('KRW');
        $o->save();
        foreach (get_option('ow_ib_ids') as $i=>$pid) {
            ib_ok(is_int($qty[$i]) && $qty[$i]>=0 && $qty[$i]<=4);
            if ($qty[$i]) ib_ok($o->add_product(wc_get_product($pid),$qty[$i])>0);
        }
        $drafts[]=$o->save();
    }
    ib_ok(add_option('fr_drafts',$drafts));
    return fr_counts();
}

function fr_draft(int $k) {
    $o=wc_get_order(get_option('fr_drafts')[$k]);
    ib_ok($o && $o->has_status('checkout-draft') && $o->get_created_via()==='ow-firstrecall'
        && !$o->get_customer_id());
    return $o;
}

function fr_state(int $cid): array {
    global $wpdb;
    $begin=fg_tick();
    $stock=fg_limits($cid);
    $held=[];
    $ids=get_option('ow_ib_ids');
    foreach ($ids as $i=>$pid) {
        $p=wc_get_product($pid);
        ib_ok($p->managing_stock() && !$p->backorders_allowed()
            && $p->get_stock_quantity()===$stock[$i+1]);
        $held[]=(int)wc_get_held_stock_quantity($p);
    }
    $drafts=get_option('fr_drafts',[]);
    $rows=array_fill(0,count($drafts),[0,0]);
    $data=$wpdb->get_results("SELECT order_id,product_id,stock_quantity,expires>NOW() active FROM {$wpdb->wc_reserved_stock}");
    ib_ok(!$wpdb->last_error);
    foreach ($data as $r) {
        $k=array_search((int)$r->order_id,$drafts,true);
        $p=array_search((int)$r->product_id,$ids,true);
        ib_ok($k!==false && $p!==false && !$rows[$k][$p] && (int)$r->active===1 && $r->stock_quantity>0);
        $rows[$k][$p]=(int)$r->stock_quantity;
    }
    $grants=$wpdb->get_results($wpdb->prepare(
        'SELECT n,issued,until_ms,revoked,suspended FROM fg_slot WHERE cid=%d ORDER BY n',$cid),ARRAY_N);
    ib_ok(!$wpdb->last_error);
    $grants=array_map(fn($x)=>array_map('intval',$x),$grants);
    $orders=fr_counts();
    $end=fg_tick();
    return compact('begin','end','stock','held','rows','grants','orders');
}

function fr_refresh(int $cid,string $mode): array {
    global $wpdb;
    ib_ok(in_array($mode,['fixed','drop','pause'],true));
    $start=fg_tick();
    ib_ok($wpdb->query('START TRANSACTION')!==false);
    try {
        $limits=fg_limits($cid,true);
        $held=[];
        foreach (get_option('ow_ib_ids') as $pid) {
            $held[]=(int)wc_get_held_stock_quantity(wc_get_product($pid));
            ib_ok(!$wpdb->last_error);
        }
        $active=fg_active_rows($cid,true);
        $cap=max(0,min(intdiv($limits[0],5000),$limits[1]-$held[0],$limits[2]-$held[1]));
        if ($mode!=='fixed') {
            foreach ($active as $pos=>$n) {
                $flag=$mode==='drop'?'revoked':'suspended';
                ib_ok($wpdb->update('fg_slot',[$flag=>(int)($pos>=$cap)],['cid'=>$cid,'n'=>$n])!==false);
            }
        }
        ib_ok($wpdb->query('COMMIT')!==false);
    } catch (Throwable $e) {
        $wpdb->query('ROLLBACK');
        throw $e;
    }
    $end=fg_tick();
    return compact('mode','limits','held','active','cap','start','end')+['state'=>fr_state($cid)];
}

function fr_hold(int $k,bool $stall=false): array {
    $o=fr_draft($k);
    $ids=get_option('ow_ib_ids');
    $request=[0,0];
    foreach ($o->get_items() as $line) {
        $i=array_search($line->get_product_id(),$ids,true);
        ib_ok($i!==false);
        $request[$i]+=$line->get_quantity();
    }
    $calls=[];
    $paused=$resume=0;
    $watch=static function($sql,$pid,$oid) use ($ids,$o,$stall,&$calls,&$paused,&$resume) {
        if ((int)$oid===$o->get_id()) {
            $i=array_search((int)$pid,$ids,true);
            $calls[]=[$i,fg_tick()];
            if ($stall && $i===1 && !$paused) {
                $paused=fg_tick();
                $prefix=__DIR__.'/draft-'.$oid;
                touch($prefix.'-paused');
                while (!is_file($prefix.'-go')) {
                    ib_ok(fg_tick()<$paused+20000000);
                    usleep(1000);
                    clearstatcache(true,$prefix.'-go');
                }
                $resume=fg_tick();
            }
        }
        return $sql;
    };
    add_filter('woocommerce_query_for_reserved_stock',$watch,10,3);
    $result='ok';
    $start=fg_tick();
    try {
        (new ReserveStock())->reserve_stock_for_order($o,10);
    } catch (ReserveStockException $e) {
        $result=$e->getErrorCode();
    } finally {
        remove_filter('woocommerce_query_for_reserved_stock',$watch,10);
    }
    $end=fg_tick();
    return compact('k','request','calls','paused','resume','start','end','result');
}

function fr_test(int $cid): array {
    $attempts=[];
    for ($i=0;$i<4;$i++) $attempts[]=fr_hold($i);
    $state=fr_state($cid);
    for ($i=0;$i<4;$i++) wc_release_stock_for_order(fr_draft($i));
    return compact('attempts','state')+['released'=>fr_state($cid)];
}

function fr_clear(int $cid,bool $close): array {
    foreach (array_keys(get_option('fr_drafts')) as $k) {
        $draft=fr_draft($k);
        wc_release_stock_for_order($draft);
        if ($close) $draft->delete(true);
    }
    if ($close) delete_option('fr_drafts');
    return fr_state($cid);
}

if ($op==='fr_create') {
    ib_ok($wpdb->query('ALTER TABLE fg_slot ADD suspended TINYINT NOT NULL DEFAULT 0')!==false);
    ow_reply([true]);
}
if (str_starts_with($op,'fr_')) {
    if ($op==='fr_withdraw') {
        ib_ok($wpdb->update('fg_slot',['revoked'=>1],['cid'=>$cid,'n'=>$input['n']])===1);
        ow_reply(fr_state($cid));
    }
    ow_reply(match($op) {
        'fr_open'=>fr_create($input['lines']),
        'fr_state'=>fr_state($cid),
        'fr_probe'=>fr_test($cid),
        'fr_hold'=>fr_hold($input['k'],$input['stall']??false),
        'fr_refresh'=>fr_refresh($cid,$input['mode']),
        'fr_clear'=>fr_clear($cid,$input['close']),
    });
}
