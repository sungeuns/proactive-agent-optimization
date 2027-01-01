<?php
// Lab-only controls, loaded from a temporary copy of the CLI bridge after the Clerk guards.
ck_need(PHP_SAPI==='cli' && ABSPATH === getenv('OW_LAB').'/wordpress/'
    && getcwd() === getenv('OW_LAB') && DISABLE_WP_CRON && WP_HTTP_BLOCK_EXTERNAL
    && WC_VERSION==='11.4.1' && !get_current_user_id() && class_exists('OfferWatchCapture'));

function ow_cron_pending($id) {
    $query = ['hook'=>'wc_product_end_scheduled_sale','args'=>['product_id'=>$id],
        'group'=>'woocommerce-sales','status'=>ActionScheduler_Store::STATUS_PENDING,
        'per_page'=>10];
    $actions=as_get_scheduled_actions($query, 'ids');
    $records=[];
    foreach ($actions as $n) {
        $job=ActionScheduler::store()->fetch_action($n);
        ck_need($job->get_hook()===$query['hook'] && $job->get_args()===$query['args']);
        $records[]=[(int)$n,1000*$job->get_schedule()->get_date()->getTimestamp()];
    }
    return $records;
}
function ow_cron_observe() {
    $begin=ck_now();
    $p=ck_product();
    $id=$p->get_id();
    $meta=(int)get_post_meta($id,'_price',true);
    $edit=(int)$p->get_price('edit');
    $view=(int)$p->get_price();
    $sale=$p->get_sale_price('edit');
    $active=$p->is_on_sale();
    $deadline=($p->get_date_on_sale_to('edit')?->getTimestamp()??0)*1000;
    $due=in_array($id, WC_Data_Store::load('product')->get_ending_sales());
    $pending=ow_cron_pending($id);
    $before=ck_now();
    $public=OfferWatchCapture::read();
    $after=ck_now();
    $guest=ck_guest('63122');
    $end=ck_now();
    return compact('begin','meta','edit','view','sale','active','deadline','due','pending',
        'before','public','after','guest','end');
}

$kind=$input['kind'];
if ($kind==='observe') ow_reply(ow_cron_observe());
$p=ck_product();
$id=$p->get_id();
$before=ow_cron_pending($id);
$begin=ck_now();
$job=null;
$hook=null;
$target=null;
if (in_array($kind, ['schedule','extend','cancel','restore'],true)) {
    if ($kind==='cancel') {
        $p->set_date_on_sale_to(null);
        $p->set_sale_price('');
        $p->set_price('120000');
    } else {
        $target=$kind==='schedule' ? (time()+5)*1000 : $input['target'];
        ck_need(is_int($target) && $target%1000===0 && $target>$begin+1500 && $target<$begin+25000);
        $p->set_sale_price('96000');
        $p->set_price('96000');
        $p->set_date_on_sale_to(intdiv($target,1000));
    }
    $p->save();
} elseif ($kind==='run') {
    ck_need(count($before)===1 && $before[0][1]<=$begin);
    $hook='wc_product_end_scheduled_sale';
    $n=$before[0][0];
    ActionScheduler::runner()->process_action($n,'Isolated action');
    $job=ActionScheduler::store()->get_status($n);
} elseif ($kind==='batch') {
    $hook='woocommerce_scheduled_sales';
    do_action($hook);
} elseif ($kind==='refresh') {
    OfferWatchCapture::refresh();
} else {
    throw new RuntimeException('unknown control');
}
$fired=$hook?did_action($hook):0;
$after=ow_cron_pending($id);
$end=ck_now();
ow_reply(compact('kind','begin','end','target','before','after','job','hook','fired'));
