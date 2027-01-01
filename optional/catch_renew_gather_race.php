<?php
// Included only after the CLI guard in the synthetic local shelf. No HTTP route.
shelf_need(PHP_SAPI==='cli' && $role==='shelf' && !get_current_user_id() && WP_HTTP_BLOCK_EXTERNAL
    && wp_get_environment_type()==='local' && !empty(getenv('OW_LAB')) && !$_COOKIE);
function gr_stamp(): int {return hrtime(true);}
function gr_version(): int {
    global $wpdb;
    $x=$wpdb->get_var("SELECT option_value FROM {$wpdb->options} WHERE option_name='ow_gr_revision'");
    shelf_need(is_string($x)&&preg_match('/^[1-9][0-9]*$/D',$x));
    return (int)$x;
}
function gr_bump(int $to) {
    shelf_need(update_option('ow_gr_revision',(string)$to,false) && gr_version()===$to);
}
function gr_barrier(int $stage,bool $raise) {
    global $input;
    $n=$input['seq'];
    shelf_need(is_int($n) && $n>=1 && $n<=24 && $stage>0 && $stage<4);
    $path=getenv('OW_LAB')."/gr-$n-$stage";
    if ($raise) {
        $h=fopen($path,'x');
        shelf_need($h && fclose($h));
    } else {
        $start=gr_stamp();
        while (!is_file($path)) {
            shelf_need(gr_stamp()-$start < 8000000000);
            usleep(1000);
        }
    }
}
function gr_price($id,int $amount) {
    $p=wc_get_product($id);
    shelf_need($p && $p->get_regular_price()==='120000' && $p->get_stock_quantity()===1);
    $p->set_sale_price((string)$amount);
    $p->set_price((string)$amount);
    $p->save();
}
function gr_row(string $sku): array {
    $p=wc_get_product(get_option('shelf_ids')[$sku]);
    shelf_need($p && $p->get_sku()===$sku && $p->managing_stock() && $p->get_stock_quantity()===1 &&
        $p->is_in_stock() && $p->is_purchasable() && !$p->backorders_allowed() &&
        !$p->is_taxable() && !$p->is_virtual() && $p->is_type('simple'));
    $shipping=(int)get_option(get_option('shelf_rates')['04524'])['cost'];
    shelf_need($shipping===4000 && !get_option('shelf_extra') && !wc_tax_enabled());
    return [(int)$p->get_price()+$shipping,(int)wc_get_held_stock_quantity($p)];
}
function gr_pair(): array {
    global $a,$b;
    return [gr_stamp(),gr_version(),gr_row($a),gr_row($b),gr_stamp()];
}
$skus=$input['skus'];
$ids=get_option('shelf_ids');
shelf_need(in_array(count($skus),[8,64],true) && count(array_unique($skus))===count($skus)
    && !array_diff($skus,array_keys($ids)));
$a=$skus[0]; $b=end($skus); $stock=$input['stock'];
shelf_need(is_bool($stock) && (!$stock||(!array_diff([$a,$b],['OW-C','OW-D']))));
$scene=$input['scene'];
$op=$input['op'];
$n=$input['seq']*10;
if ($op==='gr_reset') {
    shelf_release();
    $changed=get_option('ow_gr_pair',[]);
    foreach (array_unique([...$changed,$a,$b]) as $k) {
        gr_price($ids[$k],($k===$b && !$stock)?96001:96000);
    }
    update_option('ow_gr_pair',[$a,$b],false);
    if ($stock) wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')[$b]));
    gr_bump($n);
    ow_reply(gr_pair());
}
if ($op==='gr_write') {
    $begin=gr_stamp();
    if ($scene==='mid' || $scene==='unmarked' || $scene==='late') gr_barrier(1,false);
    if ($scene!=='unmarked') gr_bump($n+1);
    $open=gr_pair();
    if ($stock) wc_reserve_stock_for_order(wc_get_order(get_option('shelf_drafts')[$a]));
    else gr_price($ids[$a],96001);
    $part=gr_pair();
    if ($scene==='during') {
        gr_barrier(2,true);
        gr_barrier(3,false);
    }
    if ($scene!=='stopped') {
        if ($stock) wc_release_stock_for_order(wc_get_order(get_option('shelf_drafts')[$b]));
        else gr_price($ids[$b],96000);
    }
    $both=gr_pair();
    if ($scene!=='unmarked' && $scene!=='stopped') gr_bump($n+2);
    $last=gr_pair();
    if ($scene!=='during') gr_barrier(2,true);
    ow_reply(compact('begin','open','part','both','last'));
}
if ($op==='gr_read' || $op==='gr_retry') {
    $first=$op==='gr_read';
    if ($first && ($scene==='during' || $scene==='stopped')) gr_barrier(2,false);
    $start=gr_stamp();
    $cache0=(int)get_option('ow_gr_revision');
    $v0=gr_version();
    $rows=[];
    foreach ($skus as $k) {
        $rows[$k]=gr_row($k);
        if (count($rows)===count($skus)/2) {
            $half=gr_stamp();
            if ($first && in_array($scene,['mid','unmarked'],true)) {
                gr_barrier(1,true);
                gr_barrier(2,false);
            }
            $resume=gr_stamp();
        }
    }
    $v1=gr_version();
    $cache1=(int)get_option('ow_gr_revision');
    $end=gr_stamp();
    if ($first && $scene==='late') {
        gr_barrier(1,true);
        gr_barrier(2,false);
    }
    if ($first && $scene==='during') gr_barrier(3,true);
    ow_reply(compact('start','cache0','v0','half','resume','rows','v1','cache1','end'));
}
if ($op==='gr_publish') ow_reply(gr_pair());
throw new RuntimeException('Unknown local experiment operation');
