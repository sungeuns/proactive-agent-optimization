<?php
// CLI only. The original guards enforce a disposable WooCommerce database.
require __DIR__.'/nativequeue.php';
require __DIR__.'/saves.php';

const HT_URLS = ['native'=>'http://127.0.0.1:8080/native', 'proof'=>'http://127.0.0.1:8080/proof'];
function ht_arm($hook) {
    $arm = array_search($hook->get_delivery_url(), HT_URLS, true);
    nq_check($arm !== false && $hook->get_topic() === NQ_TOPIC);
    return $arm;
}
function ht_sku($id) {
    $sku = wc_get_product($id)->get_sku();
    nq_check(preg_match('/^WX-10[1-8]$/D', $sku));
    return $sku;
}
function ht_jobs() {
    $jobs=[];
    foreach(nq_pending() as $j) {
        $jobs[]=[ht_arm(new WC_Webhook($j['webhook'])), ht_sku($j['product']), 1000*$j['due']];
    }
    return $jobs;
}

add_filter('woocommerce_webhook_enable_delivery_log', '__return_false', PHP_INT_MAX);
define('WP_ACCESSIBLE_HOSTS','127.0.0.1');
add_filter('http_request_host_is_external', static fn($allowed,$host,$url)=>
    $host==='127.0.0.1' && in_array($url,HT_URLS,true), PHP_INT_MAX, 3);
add_filter('pre_http_request',static function($blocked,$args,$url) {
    nq_check(is_wp_error($blocked) && $blocked->get_error_code()==='offline');
    if ($args['method']!=='POST' || !in_array($url,HT_URLS,true)) return $blocked;
    return false;
},PHP_INT_MAX,3);
add_filter('woocommerce_webhook_payload', static function($body,$resource,$id,$hook) {
    nq_check($resource==='product' && $body['sku']===ht_sku($id));
    if (ht_arm(new WC_Webhook($hook))==='proof') {
        $body['ow_regular']=\OfferWatch\SaveTrial\proof(wc_get_product($id));
    }
    return $body;
},10,4);

$op=$input['op'];
$r=['op'=>$op,'start'=>nq_ms(),'updates'=>[],'eligible'=>[],'jobs'=>[],'responses'=>[]];
add_action('woocommerce_webhook_process_delivery', static function($hook,$id) use (&$r) {
    $r['eligible'][]=[ht_arm($hook),ht_sku($id)];
},11,2);
add_action('woocommerce_update_product', static function($id,$product) use (&$r) {
    $r['updates'][]=[$product->get_sku(),(int)get_post_meta($id,'_price',true),nq_ms()];
},9,2);
add_action('woocommerce_webhook_delivery',static function($args,$response,$elapsed,$arg,$id) use (&$r) {
    $hook=new WC_Webhook($id);
    $r['responses'][]=[ht_arm($hook),ht_sku($arg),wp_remote_retrieve_response_code($response),
        strlen($args['body']),nq_ms(),$hook->get_failure_count()];
},10,5);

if ($op==='run') {
    foreach(nq_pending() as $job) {
        $unused=[];
        $start=nq_ms();
        nq_run($job['id'],$job['due'],$unused);
        $r['jobs'][]=[$start,nq_ms(),$unused['jobs'][0]['us']];
    }
} elseif ($op==='inspect') {
    for($i=101;$i<=108;$i++) {
        $p=wc_get_product(wc_get_product_id_by_sku('WX-'.$i));
        nq_check($p->get_sku()==='WX-'.$i && $p->is_visible() && $p->is_in_stock() &&
            $p->get_price('edit')===get_post_meta($p->get_id(),'_price',true));
        $r['state'][]=[
            $p->get_sku(),(int)$p->get_price(),(int)$p->get_regular_price('edit'),(int)$p->get_sale_price('edit'),
            $p->is_on_sale(),1000*$p->get_date_on_sale_from()?->getTimestamp(),1000*$p->get_date_on_sale_to()?->getTimestamp(),
            1000*$p->get_date_modified()->getTimestamp(),\OfferWatch\SaveTrial\proof($p)
        ];
    }
} else {
    wp_set_current_user(get_user_by('login','local-operator')->ID);
    nq_check(current_user_can('manage_woocommerce'));
    if ($op==='register') {
        foreach(HT_URLS as $arm=>$url) {
            $req=new WP_REST_Request('POST','/wc/v3/webhooks');
            $req->set_param('topic', NQ_TOPIC);
            $req->set_param('delivery_url', $url);
            $req->set_param('secret', $input['keys'][$arm]);
            $result=rest_do_request($req);
            nq_check($result->get_status()===201);
            $hook=new WC_Webhook($result->get_data()['id']);
            nq_check(ht_arm($hook)===$arm && $hook->get_status()==='active' && !$hook->get_pending_delivery());
            $r['registration'][$arm]=[$result->get_status(),$hook->get_api_version()];
        }
    } else {
        nq_check(in_array($op,['seed','normal','again'],true));
        if ($op==='seed') {
            update_option('woocommerce_currency','KRW');
            update_option('woocommerce_price_num_decimals','0');
            update_option('woocommerce_coming_soon','no');
        }
        $start=time()-($op==='seed'?120:1);
        $end=time()+($op==='seed'?300:180);
        for ($i=101;$i<=108;$i++) {
            $sku='WX-'.$i;
            $first=$input['round']===1?103:101;
            if ($op==='normal' && ($i<$first || $i>$first+4)) continue;
            if ($op==='seed') {
                $p=new WC_Product_Simple();
                $p->set_sku($sku);
                $p->set_name($sku);
                $p->set_status('publish');
                $p->set_regular_price('120000');
                $p->set_tax_status('none');
            } else {
                $p=wc_get_product(wc_get_product_id_by_sku($sku));
            }
            $sale=$op!=='normal';
            $p->set_sale_price($sale?'95000':'');
            $p->set_date_on_sale_from($sale?$start:null);
            $p->set_date_on_sale_to($sale?$end:null);
            $p->set_price($sale?'95000':'120000');
            $p->save();
        }
    }
}
add_action('shutdown', static function() use (&$r) {
    $r['pending']=ht_jobs();
    $r['orders']=count(wc_get_orders(['limit'=>1,'return'=>'ids']));
    $r['end']=nq_ms();
    ow_reply($r);
},PHP_INT_MAX);
exit(0);
