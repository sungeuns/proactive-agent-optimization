<?php
// Only loaded from the temporary private CLI bootstrap in this lab.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0
    || wp_get_environment_type() !== 'local') exit(1);
function tick(): int {
    return (int) floor(microtime(true)*1000);
}
function snapshot_item($p): array {
    return [(int)$p->get_price('edit'), (int)$p->get_price(), $p->is_on_sale(),
            $p->get_date_on_sale_to('edit')?->getTimestamp()*1000];
}
$action=$input['op'];
$round=$input['round'];
$end=$input['end'];
if (!is_int($end) || !in_array($round,[0,1],true) ||
    !in_array($action,['read','fire','scan','batch','stale'],true)) exit(1);
$start=tick();
$ids=[];
for ($i=0;$i<8;$i++) {
    $id=wc_get_product_id_by_sku('WX-'.(101+$i));
    if (!$id) exit(1);
    $ids[]=$id;
}
if ($action==='scan') {
    $products=[wc_get_product($ids[0]),wc_get_product($ids[4])];
    if (abs($end-tick())>2000) exit(1);
    $steps=[];
    $discarded=0;
    $last=null;
    while (tick()<$end+1180) {
        $a=tick();
        $pair=array_map('snapshot_item',$products);
        $b=tick();
        if (intdiv($a,1000)===intdiv($b,1000)) {
            if ($pair!==$last) {
                $steps[]=['first'=>$a,'last'=>$b,'values'=>$pair,'count'=>1];
                $last=$pair;
            } else {
                $index=count($steps)-1;
                $steps[$index]['last']=$b;
                $steps[$index]['count']++;
            }
        } else {
            ++$discarded;
        }
        usleep(5000);
    }
    ow_reply(['start'=>$start,'finish'=>tick(),'steps'=>$steps,'discarded'=>$discarded]);
}
if ($action==='fire' || $action==='stale') {
    foreach ($ids as $i=>$id) {
        if ($action==='stale' || intdiv($i,4)===$round) {
            do_action('wc_product_end_scheduled_sale',$id);
        }
    }
} elseif ($action==='batch') {
    wc_scheduled_sales();
}
$pending=WC_Data_Store::load('product')->get_ending_sales();
$rows=[];
foreach ($ids as $id) {
    $p=wc_get_product($id);
    $row=snapshot_item($p);
    $row[]=(int)get_post_meta($id,'_price',true);
    $row[]=in_array($id,$pending);
    $rows[]=$row;
}
ow_reply(['start'=>$start, 'finish'=>tick(), 'rows'=>$rows]);
