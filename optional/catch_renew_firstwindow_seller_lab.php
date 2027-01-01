<?php
// Only appended to the guarded firstinbox fixture in a disposable CLI store.
if (PHP_SAPI!=='cli' || !defined('OW_FIRSTWINDOW_LAB') || !OW_FIRSTWINDOW_LAB
    || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || WP_HOME!=='http://offerwatch.invalid' || $role!=='firstinbox') exit(1);

if ($op==='edge') {
    $before=WC_Cache_Helper::get_transient_version('shipping');
    if ($input['refresh']) {
        WC_Cache_Helper::get_transient_version('shipping',true);
        $row=[];
    } else {
        // Deliberate fault injection in a disposable store. The normal fixture
        // also refreshes the shipping cache after this direct settings edit.
        [$flat]=get_option('ow_ib_methods');
        ib_ok(update_option("woocommerce_flat_rate_{$flat}_settings",[
            'cost'=>(string)$input['fee'],'tax_status'=>'none','type'=>'order']));
        $row=ow_firstwindow_publish(get_option('ow_ib_ids')[0],time()+900);
    }
    ow_reply([$before,WC_Cache_Helper::get_transient_version('shipping'),$row]);
}

if ($op==='batch') {
    global $wpdb;
    $id=get_option('ow_ib_ids')[0];
    $rows=$stored=$peaks=[];
    $start=hrtime(true);
    foreach ($input['fees'] as $fee) {
        ib_shipping(110000,$fee);
        $rows[]=ow_firstwindow_publish($id,time()+900);
    }
    $write_us=intdiv(hrtime(true)-$start,1000);
    $table=$wpdb->prefix.'ow_firstwindow';
    foreach ($wpdb->get_results("SELECT seq,total FROM $table ORDER BY seq",ARRAY_N) as $r) {
        $stored[]=array_map('intval',$r);
    }
    $last=end($rows);
    ib_ok(count($last)===5);
    $before=$wpdb->num_queries;
    $start=hrtime(true);
    for ($i=0;$i<=$last[0];$i++) {
        $answer=ow_firstwindow_lookup($id,$i);
        ib_ok($answer['now']===$last && $answer['after']===$i
            && $answer['currency']==='KRW' && $answer['sku']==='INBOX-0');
        $peaks[]=$answer['peak'];
    }
    $query_us=intdiv(hrtime(true)-$start,1000);
    $queries=$wpdb->num_queries-$before;
    ow_reply(compact('rows','stored','peaks','write_us','query_us','queries'));
}
if ($op==='headers') {
    $token=file_get_contents(getcwd().'/guest-0');
    $_SERVER['HTTP_CART_TOKEN']=$token;
    $results=[];
    foreach ($input['cases'] as [$wp,$server]) {
        $req=new WP_REST_Request('GET','/wc/store/v1/cart');
        $req->set_header('Cart-Token',$token);
        foreach ($wp as $value) $req->add_header('OfferWatch-After',$value);
        unset($_SERVER['HTTP_OFFERWATCH_AFTER']);
        if ($server!==null) $_SERVER['HTTP_OFFERWATCH_AFTER']=$server;
        $res=apply_filters('rest_post_dispatch',rest_do_request($req),rest_get_server(),$req);
        $d=json_decode(wp_json_encode($res->get_data(),JSON_THROW_ON_ERROR),true,64,JSON_THROW_ON_ERROR);
        $h=$res->get_headers();
        $results[]=[
            $res->get_status(),(int)$d['totals']['total_price'],
            $d['extensions']['offerwatch-firstwindow']??null,
            $h['Cache-Control']??null,$h['Vary']??null,
            count($GLOBALS['ow_firstwindow_requests']??[]),
        ];
    }
    ow_reply($results);
}
