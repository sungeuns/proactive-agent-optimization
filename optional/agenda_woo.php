<?php
// Loaded after wp_loaded in the disposable Unix-socket-only fixture.
if (PHP_SAPI!=='cli' || $role!=='agenda_woo' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local' ||
    get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/store_return.php';
require_once __DIR__.'/woo/hooks.php';
offerwatch_patch_guard();
function ag_ms(): int {return (int)floor(microtime(true)*1000);}
function ag_raw(int $id): array {
    global $wpdb;
    $fields=$wpdb->get_results($wpdb->prepare("SELECT meta_key,meta_value FROM {$wpdb->postmeta}
        WHERE post_id=%d AND meta_key IN ('_price','_regular_price','_sku','_sale_price','_sale_price_dates_from','_sale_price_dates_to')",$id),ARRAY_A);
    $m=array_column($fields,'meta_value','meta_key');
    if (count($fields)!==count($m) || !preg_match('/^AGENDA-[A-H]$/D',$m['_sku']??'') ||
        ($m['_regular_price']??'')!=='111000') exit(1);
    $l=$wpdb->get_row($wpdb->prepare("SELECT min_price,onsale FROM {$wpdb->prefix}wc_product_meta_lookup WHERE product_id=%d",$id),ARRAY_A);
    if (!$l) exit(1);
    return ['unit'=>(int)$m['_price'],'index'=>(int)$l['min_price'],'on'=>(bool)$l['onsale'],
        'sale'=>(int)($m['_sale_price']??0),'from'=>(int)($m['_sale_price_dates_from']??0),
        'to'=>(int)($m['_sale_price_dates_to']??0)];
}
function ag_jobs(int $id): array {
    foreach (['start','end'] as $edge) {
        $matches=as_get_scheduled_actions(['hook'=>"wc_product_{$edge}_scheduled_sale",
            'args'=>['product_id'=>$id],'group'=>'woocommerce-sales',
            'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>2],'ids');
        $out[$edge]=$matches ? ow_sale_job($id,$edge) : null;
    }
    return $out;
}
if ($input['op']==='plan') {
    $manager=get_user_by('login','lead-manager');
    if (!$manager || !user_can($manager,'manage_woocommerce')) exit(1);
    wp_set_current_user($manager->ID);
    $out=[];
    foreach ($input['items'] as $key=>[$id,$start,$end]) {
        $before=ag_raw($id);
        $old=ag_jobs($id);
        $params=['sale_price'=>'','date_on_sale_from_gmt'=>$start,'date_on_sale_to_gmt'=>$end];
        if (is_int($start) && is_int($end) && $start>time() && $end>$start && $end<=time()+90) {
            $params=['sale_price'=>'97500','date_on_sale_from_gmt'=>gmdate('Y-m-d\TH:i:s',$start),
                  'date_on_sale_to_gmt'=>gmdate('Y-m-d\TH:i:s',$end)];
        } elseif ($start!==$end || !in_array($start,['',null],true)) exit(1);
        $p=wc_get_product($id);
        if (!$p || !$p->is_type('simple')) exit(1);
        $r=sr_write($p,$params);
        if ($r['status']!==200 || !$r['can_edit']) exit(1);
        $prior=array_map(static fn($pair)=>$pair ? ActionScheduler::store()->get_status($pair[0]) : null,$old);
        $out[$key]=['id'=>$id,'at'=>ag_ms(),'prior'=>$prior,'jobs'=>ag_jobs($id),'raw'=>ag_raw($id)];
    }
    ow_reply($out);
}
if ($input['op']!=='probe') exit(1);
$id=$input['id'];
$mode=$input['mode'];
if (!is_int($id) || !in_array($mode,['plain','early','late'],true)) exit(1);
ag_raw($id);
$events=[];
$track=static function(string $name,?int $object=null) use ($id,&$events) {
    $events[]=['at'=>ag_ms(),'name'=>$name,'object'=>$object,'raw'=>ag_raw($id)];
};
foreach (['start','end'] as $edge) {
    foreach ([2,98] as $priority) {
        add_action("wc_product_{$edge}_scheduled_sale",static function($k) use ($id,$edge,$priority,$track) {
            if ((int)$k!==$id) exit(1);
            $track($edge.($priority===2?'-before':'-after'));
        },$priority);
    }
}
add_action('woocommerce_update_product',static function($k,$p) use ($id,$track) {
    if ((int)$k===$id) $track('update',(int)$p->get_price('edit'));
},9,2);
add_action('updated_post_meta',static function($meta,$k,$field,$value) use ($id,$track) {
    if ((int)$k===$id && $field==='_price') $track('meta',(int)$value);
},9,4);
$trace=[];$stack=[];
if ($mode!=='plain') {
    add_filter('woocommerce_product_get_price',static function($price,$p) use ($id) {
        return $p->get_id()===$id ? number_format((float)$price,2,'.','') : $price;
    },$mode==='early'?97:101,2);
}
add_filter('woocommerce_product_get_price',static function($price,$p) use ($id,&$stack) {
    if ($p->get_id()===$id) $stack[]=(string)$price;
    return $price;
},98,2);
add_filter('woocommerce_product_get_price',static function($price,$p) use ($id,&$trace,&$stack) {
    if ($p->get_id()===$id) {
        if (!$stack) exit(1);
        $key=array_pop($stack).'->'.(string)$price;
        $trace[$key]=($trace[$key]??0)+1;
    }
    return $price;
},100,2);
$nonce=null;
// Optional independent crossing experiment. This filter only waits and returns its input.
$barrier=null;
if (isset($input['barrier'])) {
    $target=$input['barrier'];
    if (!is_int($target) || $mode!=='plain' || $input['steps']!==['cart','public']) exit(1);
    add_filter('woocommerce_cart_item_permalink',static function($url,$item) use ($id,$target,&$barrier) {
        if ($item['data']->get_id()!==$id || $barrier!==null) exit(1);
        $began=ag_ms();
        $line=(int)$item['line_total'];
        $wait=$target-$began;
        if ($wait>3000) exit(1);
        if ($wait>0) usleep($wait*1000);
        $barrier=compact('began','line')+['left'=>ag_ms()];
        return $url;
    },10,2);
}
$rest=static function(string $path,?array $body=null) use (&$nonce) {
    $r=new WP_REST_Request($body===null?'GET':'POST','/wc/store/v1/'.$path);
    if ($body!==null) {
        if (!$nonce) exit(1);
        $r->set_header('Nonce',$nonce);
        $r->set_header('Content-Type','application/json');
        $r->set_body(wp_json_encode($body));
    }
    $res=rest_do_request($r);
    $nonce=$res->get_headers()['Nonce']??null;
    $data=json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
    if (!in_array($res->get_status(),[200,201],true) || !empty($data['errors'])) exit(1);
    return $data;
};
$ready=ag_ms();
$wait=$input['gate']-$ready;
if ($wait>5000) exit(1);
if ($wait>0) usleep($wait*1000);
$began=ag_ms();
$before=ag_raw($id);
$items=[];
foreach ($input['steps'] as $step) {
    $trace=[];
    $at=ag_ms();
    if ($step==='public') {
        $row=$rest('products/'.$id);
        if ($row['id']!==$id || $row['prices']['currency_code']!=='KRW' || !$row['is_purchasable'] ||
            !$row['is_in_stock'] || $row['prices']['currency_minor_unit']!==0) exit(1);
        $data=['unit'=>(int)$row['prices']['price'],'active'=>$row['on_sale']];
    } elseif ($step==='cart') {
        $empty=$rest('cart');
        if ($empty['items']!==[] || $empty['coupons']!==[]) exit(1);
        $address=['country'=>'KR','postcode'=>'04524','state'=>'','city'=>''];
        $rest('cart/update-customer',['shipping_address'=>$address,'billing_address'=>$address]);
        $q=$rest('cart/add-item',['id'=>$id,'quantity'=>1]);
        $totals=$q['totals'];
        if (count($q['items'])!==1 || $q['items'][0]['id']!==$id || $q['items'][0]['quantity']!==1 ||
            $totals['currency_code']!=='KRW' || $totals['currency_minor_unit']!==0 ||
            $totals['total_tax']!=='0'||$totals['total_fees']!=='0'||$totals['total_discount']!=='0') exit(1);
        $data=['unit'=>(int)$q['items'][0]['totals']['line_total'],'shipping'=>(int)$totals['total_shipping'],
              'total'=>(int)$totals['total_price']];
        if (isset($input['barrier'])) {
            $data['barrier']=$barrier;
            $data['display']=(int)$q['items'][0]['prices']['price'];
        }
    } elseif (in_array($step,['start','end'],true)) {
        [$job,$due]=ow_sale_job($id,$step);
        if (time()<$due) exit(1);
        ActionScheduler::runner()->process_action($job,'Local offline lab');
        $status=ActionScheduler::store()->get_status($job);
        $data=compact('job','due','status');
    } else exit(1);
    if ($stack || get_current_user_id()) exit(1);
    $items[]=['step'=>$step,'at'=>$at,'data'=>$data,'trace'=>(object)$trace,'after'=>ag_raw($id),'done'=>ag_ms()];
}
$done=ag_ms();
ow_reply(compact('id','mode','ready','began','before','items','events','done')+['pending'=>ag_jobs($id)]);
