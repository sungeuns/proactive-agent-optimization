<?php
// This adapter only runs inside the isolated, anonymous WP-CLI worker.
if (!defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || PHP_SAPI!=='cli' || WP_HOME!=='http://offerwatch.invalid'
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local' || time()>=OFFERWATCH_CHANGES['until']
    || !class_exists('OfferWatch_Public_Beacon')) exit(2);

function ow_b_spec(): array {
    $c=ow_l_coupon();
    $base=['consent'=>true,'store'=>'demo','sku'=>'OW-LEDGER-01','active'=>$c->get_status()==='publish'];
    if (!$base['active']) return $base;
    return $base+[
        'coupon_id'=>$c->get_id(),'product_id'=>ow_l_pid(),
        'code'=>$c->get_code(),'campaign'=>$c->get_meta('_ow_ledger_campaign',true),
        'end_ms'=>(int)file_get_contents(getenv('OW_LAB').'/beacon-expiry'),
        'flat_rate_id'=>(int)get_option('ow_methods')['flat_rate'],
    ];
}
function ow_b_run(string $op) {
    if (in_array($op,['head','offer','query','post'],true)) {
        $kind=$op==='head'?'head':'offer';
        $r=new WP_REST_Request($op==='post'?'POST':'GET','/offerwatch-beacon/v1/'.$kind);
        if ($op==='query') $r->set_query_params(['sku'=>'arbitrary']);
        $t=ow_l_now();
        $reply=rest_do_request($r);
        $body=$reply->get_data();
        ow_l_check(!get_current_user_id());
        return [
            'start'=>$t,'end'=>ow_l_now(),'status'=>$reply->get_status(),
            'cache'=>$reply->get_headers()['Cache-Control']??'',
            'bytes'=>strlen(wp_json_encode($body)),
            'data'=>$op==='post'?[]:$body,
        ];
    }
    if ($op==='edit'||str_starts_with($op,'cart ')) return ow_l_run($op);
    if ($op!=='guest') {
        $m=get_user_by('login','lead-manager');
        ow_l_check($m && user_can($m,'manage_woocommerce'));
        wp_set_current_user($m->ID);
    }
    if (in_array($op,['unrelated','private','block','enable','clear','out','back','cheaper','normal'],true)) {
        if ($op==='unrelated') update_option('ow_beacon_ignore','held',false);
        elseif (in_array($op,['cheaper','normal'],true)) {
            $p=wc_get_product(ow_l_pid());
            $price=$op==='cheaper'?'119000':'120000';
            $p->set_regular_price($price);
            $p->set_price($price);
            $p->save();
        }
        elseif (in_array($op,['out','back'],true)) {
            $p=wc_get_product(ow_l_pid());
            $p->set_stock_status($op==='out'?'outofstock':'instock');
            $p->save();
        } else {
            $coupon=ow_l_coupon();
            if ($op==='private') $coupon->set_email_restrictions(['fixture@example.invalid']);
            if ($op==='clear') $coupon->set_email_restrictions([]);
            if ($op==='block'||$op==='enable') $coupon->set_status($op==='block'?'draft':'publish');
            $coupon->save();
        }
        return true;
    }
    $spec=ow_b_spec();
    if ($op==='scope') $spec['store']='wrong';
    if ($op==='off') $spec['consent']=false;
    if ($op==='expired') $spec['end_ms']=ow_l_now()-1;
    if ($op==='extra') $spec['internal']='private';
    try {
        return OfferWatch_Public_Beacon::publish($spec);
    } catch (RuntimeException $e) {
        if ($op==='publish') throw $e;
        return false;
    }
}
