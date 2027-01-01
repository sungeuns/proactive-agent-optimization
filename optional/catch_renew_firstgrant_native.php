<?php
// Temporary CLI fixture only. All requests run in fresh PHP processes in the private test shop.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || getcwd() !== getenv('OW_LAB')
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || wp_get_environment_type() !== 'local'
    || get_current_user_id() || WC_VERSION !== '11.4.1' || !function_exists('fc_name')) exit(1);

function fg_tick(): int {
    return (int)floor(microtime(true)*1000000);
}

function fg_create(): array {
    global $wpdb;
    foreach (['manage_stock'=>'yes','notify_no_stock_amount'=>'0','notify_low_stock'=>'no',
        'notify_no_stock'=>'no'] as $k=>$v) update_option('woocommerce_'.$k, $v);
    ib_ok($wpdb->query("CREATE TABLE fg_campaign (cid INT PRIMARY KEY, budget INT NOT NULL) ENGINE=InnoDB")!==false);
    ib_ok($wpdb->query("CREATE TABLE fg_slot (n INT AUTO_INCREMENT PRIMARY KEY, cid INT NOT NULL,
        buyer CHAR(75) NOT NULL, issued BIGINT NOT NULL, until_ms BIGINT NOT NULL,
        revoked TINYINT NOT NULL DEFAULT 0, UNIQUE KEY one_claim (cid,buyer)) ENGINE=InnoDB")!==false);
    $engines=[];
    foreach (['fg_campaign','fg_slot',$wpdb->postmeta] as $table) {
        $engines[]=$wpdb->get_var($wpdb->prepare(
            'SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s',$table));
    }
    ib_ok($engines===['InnoDB','InnoDB','InnoDB']);
    return $engines;
}

function fg_limits(int $cid, bool $lock=false): array {
    global $wpdb;
    $tail=$lock?' FOR UPDATE':'';
    $budget=$wpdb->get_var($wpdb->prepare('SELECT budget FROM fg_campaign WHERE cid=%d'.$tail,$cid));
    ib_ok($budget!==null);
    $limits=[(int)$budget];
    foreach (get_option('ow_ib_ids') as $pid) {
        // Bypass the stale product object loaded for the initial Store API response.
        $stock=$wpdb->get_var($wpdb->prepare("SELECT meta_value FROM {$wpdb->postmeta}
            WHERE post_id=%d AND meta_key='_stock'".$tail,$pid));
        ib_ok(is_string($stock) && ctype_digit($stock));
        $limits[]=(int)$stock;
    }
    ib_ok(count($limits)===3);
    return $limits;
}

function fg_cap(array $limits): int {
    return min(intdiv($limits[0],5000),$limits[1],$limits[2]);
}

function fg_active_rows(int $cid, bool $lock=false): array {
    global $wpdb;
    $at=fc_now();
    $rows=$wpdb->get_col($wpdb->prepare('SELECT n FROM fg_slot
        WHERE cid=%d AND revoked=0 AND issued<=%d AND until_ms>%d ORDER BY n'.($lock?' FOR UPDATE':''),
        $cid,$at,$at));
    ib_ok(!$wpdb->last_error);
    return array_map('intval',$rows);
}

function fg_identify(int $cid, string $key): ?array {
    global $wpdb;
    $row=$wpdb->get_row($wpdb->prepare(
        'SELECT n,issued issued_ms,until_ms,revoked FROM fg_slot WHERE cid=%d AND buyer=%s',
        $cid,$key),ARRAY_A);
    ib_ok(!$wpdb->last_error);
    return $row ? array_map('intval',$row) : null;
}

function fg_policy(string $key) {
    $row=fg_identify($GLOBALS['fg_cid'],$key);
    return ($row && !$row['revoked']) ? $row : false;
}

function fg_state(int $cid): array {
    global $wpdb;
    $limits=fg_limits($cid);
    $entries=$wpdb->get_results($wpdb->prepare(
        'SELECT n,issued,until_ms,revoked FROM fg_slot WHERE cid=%d ORDER BY n',$cid),ARRAY_N);
    ib_ok(is_array($entries));
    $entries=array_map(fn($row)=>array_map('intval',$row),$entries);
    $woo=[];
    foreach (get_option('ow_ib_ids') as $i=>$pid) {
        $p=wc_get_product($pid);
        ib_ok($p->managing_stock() && !$p->backorders_allowed() && $p->get_stock_quantity()===$limits[$i+1]);
        $woo[]=[$p->get_stock_quantity(),(int)wc_get_held_stock_quantity($p),$p->is_in_stock()];
    }
    $at=fc_now();
    $active=fg_active_rows($cid);
    $end=fc_now();
    $reserved=(int)$wpdb->get_var("SELECT COUNT(*) FROM {$wpdb->prefix}wc_reserved_stock");
    ib_ok(!$wpdb->last_error && !$reserved);
    return compact('limits','entries','woo','at','active','end','reserved');
}

function fg_adjust(int $cid, array $limits, bool $init): array {
    global $wpdb;
    [$krw,$a,$b]=$limits;
    foreach ($limits as $i=>$v) ib_ok(is_int($v) && $v>=0 && $v<=($i===0?20000:4));
    if ($init) {
        ib_ok($wpdb->insert('fg_campaign',['cid'=>$cid,'budget'=>$krw])===1);
        ib_shipping(110000,5000);
    } else {
        ib_ok($wpdb->update('fg_campaign',['budget'=>$krw],['cid'=>$cid])!==false);
    }
    foreach (get_option('ow_ib_ids') as $i=>$pid) {
        $p=wc_get_product($pid);
        $p->set_manage_stock(true);
        $p->set_backorders('no');
        $p->set_stock_quantity($limits[$i+1]);
        $p->set_stock_status($limits[$i+1]?'instock':'outofstock');
        ib_ok($p->save()===$pid);
    }
    return fg_state($cid);
}

function fg_trim(int $cid): array {
    global $wpdb;
    ib_ok($wpdb->query('START TRANSACTION')!==false);
    $limits=fg_limits($cid,true);
    $rows=fg_active_rows($cid,true);
    foreach (array_slice($rows,fg_cap($limits)) as $n) {
        ib_ok($wpdb->update('fg_slot',['revoked'=>1],['cid'=>$cid,'n'=>$n])===1);
    }
    ib_ok($wpdb->query('COMMIT')!==false);
    return fg_state($cid);
}

function fg_wait(int $cid, int $worker): int {
    ib_ok($worker>=0 && $worker<4);
    $prefix=__DIR__."/wave-$cid";
    $file=$prefix."-go";
    ib_ok(touch($prefix."-$worker"));
    $deadline=fg_tick()+15000000;
    while (!is_file($file)) {
        ib_ok(fg_tick()<$deadline);
        usleep(500);
        clearstatcache(true,$file);
    }
    $at=(int)file_get_contents($file);
    ib_ok($at>0 && $at<$deadline);
    while (($d=$at-fg_tick())>0) usleep(min(500,$d));
    return $at;
}

function fg_request(array $in, array $trace, array $cart): array {
    global $wpdb;
    $cid=$in['cid'];
    $key=fc_name();
    $ttl=$in['ttl'];
    ib_ok(in_array($ttl,[4000,10000],true));
    $start=fg_tick();
    ib_ok(fc_exact($cart,true));
    $seq=$in['worker'];
    $barrier=null;
    if ($seq!==null && $in['free']) $barrier=fg_wait($cid,$seq);
    $read=fg_tick();
    $snapshot=fg_limits($cid);
    $filled=count(fg_active_rows($cid));
    $ready=fg_tick();
    if ($seq!==null && !$in['free']) $barrier=fg_wait($cid,$seq);
    $begin=fg_tick();
    if ($in['locked']) {
        ib_ok($wpdb->query('START TRANSACTION')!==false);
        $limits=fg_limits($cid,true);
        $taken=count(fg_active_rows($cid,true));
    } else {
        $limits=$snapshot;
        $taken=$filled;
    }
    $check=fg_tick();
    $record=fg_identify($cid,$key);
    if ($record) {
        $decision=($record['revoked']?'revoked':(fc_active($record,fc_now())?'repeat':'expired'));
    } elseif ($taken>=fg_cap($limits)) {
        $decision='full';
    } else {
        $issued=fc_now();
        $until_ms=$issued+$ttl;
        foreach ($cart['items'] as $item) {
            ib_ok(wc_get_product($item['id'])->get_date_on_sale_to()->getTimestamp()*1000 >= $until_ms);
        }
        ib_ok($wpdb->insert('fg_slot',['cid'=>$cid,'buyer'=>$key,'issued'=>$issued,'until_ms'=>$until_ms])===1);
        $decision='granted';
    }
    if ($in['locked']) {
        ib_ok($wpdb->query('COMMIT')!==false);
    }
    $end=fg_tick();
    $record=fg_identify($cid,$key);
    return compact('trace','start','read','snapshot','filled','ready','barrier','begin','limits',
        'taken','check','decision','end','record');
}

if ($op==='fg_create') ow_reply(fg_create());
if (isset($input['cid'])) {
    $cid=$input['cid'];
    ib_ok(is_int($cid) && $cid>0 && $cid<=100);
    $GLOBALS['fg_cid']=$cid;
    if ($op==='fg_init' || $op==='fg_edit') ow_reply(fg_adjust($cid,$input['limits'],$op==='fg_init'));
    if ($op==='fg_state') ow_reply(fg_state($cid));
    if ($op==='fg_trim') ow_reply(fg_trim($cid));
    if ($op==='fg_request') {
        $input['slots']=[];
        $op='basket';
    }
}
