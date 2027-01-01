<?php
// Temporary Woo CLI lab only. Changes synthetic WX products approved for this run.
if (PHP_SAPI!=='cli' || !defined('WP_CLI') || !WP_CLI || get_current_user_id()
    || WP_HOME!=='http://offerwatch.invalid' || !WP_HTTP_BLOCK_EXTERNAL
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !DISABLE_WP_CRON || wp_get_environment_type()!=='local'
    || time()>=OFFERWATCH_CHANGES['until']) exit(2);

function ow_scan_run(string $op) {
    if ($op!=='size') return ow_echo_run($op);
    $lab=getenv('OW_LAB');
    require $lab.'/build.php';
    $ids=json_decode(file_get_contents($lab.'/fare-approved.json'),true,8,JSON_THROW_ON_ERROR);
    [$count,$base]=json_decode(file_get_contents($lab.'/scan-size.json'),true,8,JSON_THROW_ON_ERROR);
    ow_l_check(in_array($count,[0,1,10,90,99,100],true) && is_int($base) && $base<=time() && time()<$base+850);
    ow_notice_manager();
    $now=ow_l_now();
    $changed=[];
    foreach (range(101,200) as $n) {
        $id=ow_w_id($n);
        $p=wc_get_product($id);
        ow_l_check($p && $ids[$id]==="WX-$n" && $p->get_sku()===$ids[$id] && $p->get_regular_price('edit')==='120000');
        $active=($n-101<$count);
        if ($active===$p->is_on_sale()) continue;
        $price=(string)(95000-100*($n-101));
        $p->set_sale_price($active?$price:'');
        $p->set_price($active?$price:'120000');
        $p->set_date_on_sale_from($active?$base-600-($n-101):null);
        $p->set_date_on_sale_to($active?$base+900+($n-101):null);
        ow_l_check($p->save()===$id);
        $changed[]=$ids[$id];
    }
    return ['at'=>$now,'end'=>ow_l_now(),'count'=>$count,'changed'=>$changed];
}
