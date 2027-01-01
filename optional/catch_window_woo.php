<?php
// Restricted test fixture for the disposable local WooCommerce shop only.
if (!defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || PHP_SAPI!=='cli' || WP_HOME!=='http://offerwatch.invalid'
    || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()
    || wp_get_environment_type()!=='local' || time()>=OFFERWATCH_CHANGES['until']) exit(2);
require getenv('OW_LAB').'/windows.php';

function ow_w_id(int $n): int {
    $id=wc_get_product_id_by_sku("WX-$n");
    ow_l_check(is_int($id) && $id>0);
    return $id;
}
function ow_w_select(array $items): array {
    return array_map(static fn($n)=>['id'=>ow_w_id($n),'sku'=>"WX-$n",'approved'=>true],$items);
}
function ow_w_make(int $n,int $start,int $end): array {
    ow_l_check(!wc_get_product_id_by_sku("WX-$n") && time()<$start && $start<$end && $end<=time()+1800);
    $p=new WC_Product_Simple();
    $p->set_name("Sample $n");
    $p->set_sku("WX-$n");
    $p->set_status('publish');
    $p->set_tax_status('none');
    $p->set_regular_price('120000');
    $p->set_price('120000');
    $p->set_sale_price((string)(96000-1000*$n));
    $p->set_date_on_sale_from($start);
    $p->set_date_on_sale_to($end);
    if ($n===7) $p->set_catalog_visibility('hidden');
    if ($n===8) $p->set_status('private');
    if ($n===9) $p->set_stock_status('outofstock');
    if ($n===10) $p->set_date_on_sale_to(null);
    $id=$p->save();
    if ($n===11) ow_l_check(wp_update_post(['ID'=>$id,'post_password'=>'test-only'])===$id);
    if ($n===12) as_unschedule_all_actions('wc_product_start_scheduled_sale',['product_id'=>$id],'woocommerce-sales');
    ow_l_check($id===ow_w_id($n));
    return ['sku'=>"WX-$n",'start_ms'=>$start*1000,'end_ms'=>$end*1000];
}
function ow_w_tick(): array {
    $out=[];
    foreach(range(1,6) as $n) {
        $id=ow_w_id($n);
        foreach(['start','end'] as $edge) {
            $jobs=as_get_scheduled_actions(['hook'=>"wc_product_{$edge}_scheduled_sale",'args'=>['product_id'=>$id],
                'group'=>'woocommerce-sales','status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>2],'ids');
            ow_l_check(count($jobs)<=1);
            if (!$jobs) continue;
            $job=$jobs[0];
            $due=ActionScheduler::store()->fetch_action($job)->get_schedule()->get_date()->getTimestamp();
            if ($due>time()) continue;
            $at=ow_l_now();
            ActionScheduler::runner()->process_action($job,'OfferWatch check windows');
            ow_l_check(ActionScheduler::store()->get_status($job)==='complete');
            $out[]=['sku'=>"WX-$n",'edge'=>$edge,'due_ms'=>$due*1000,'at'=>$at];
        }
    }
    return $out;
}
function ow_w_current(): array {
    $req=new WP_REST_Request('GET','/wc/store/v1/products');
    $req->set_query_params(['include'=>implode(',',array_map('ow_w_id',range(1,6))),'per_page'=>6]);
    $reply=rest_do_request($req);
    ow_l_check($reply->get_status()===200 && !get_current_user_id());
    $values=json_decode(wp_json_encode($reply->get_data()),true,64,JSON_THROW_ON_ERROR);
    $out=[];
    foreach ($values as $v) {
        ow_l_check($v['prices']['currency_code']==='KRW' && $v['prices']['currency_minor_unit']===0
            && $v['type']==='simple' && $v['is_in_stock'] && $v['is_purchasable']);
        $out[]=['sku'=>$v['sku'],'unit'=>(int)$v['prices']['price'],'on_sale'=>$v['on_sale']];
    }
    usort($out,static fn($a,$b)=>strcmp($a['sku'],$b['sku']));
    ow_l_check(array_column($out,'sku')===array_map(static fn($n)=>"WX-$n",range(1,6)));
    return $out;
}
function ow_w_cart(int $n): array {
    $start=ow_l_now();
    $id=ow_w_id($n);
    $p=wc_get_product($id);
    $sku=$p->get_sku();
    $qty=1;
    $unit=(int)$p->get_price();
    $stored=(int)$p->get_price('edit');
    $on_sale=$p->is_on_sale();
    $regular=(int)$p->get_regular_price();
    $nonce=null;
    $call=static function($path,$args=null) use (&$nonce) {
        $req=new WP_REST_Request($args===null?'GET':'POST','/wc/store/v1/cart'.$path);
        if ($args!==null) {
            ow_l_check(is_string($nonce) && $nonce!=='');
            $req->set_header('Nonce',$nonce);
            $req->set_header('Content-Type','application/json');
            $req->set_body(wp_json_encode($args));
        }
        $r=rest_do_request($req);
        $nonce=$r->get_headers()['Nonce']??null;
        ow_l_check(!get_current_user_id() && WC()->customer->get_id()===0);
        $body=json_decode(wp_json_encode($r->get_data()),true,64,JSON_THROW_ON_ERROR);
        ow_l_check(in_array($r->get_status(),[200,201],true) && empty($body['errors']));
        return $body;
    };
    try {
        $empty=$call('');
        ow_l_check($empty['items']===[] && $empty['coupons']===[]);
        $addr=['country'=>'KR','postcode'=>'63122','city'=>'','state'=>''];
        $call('/update-customer',['billing_address'=>$addr,'shipping_address'=>$addr]);
        $basket=$call('/add-item',['id'=>$id,'quantity'=>1]);
        $t=$basket['totals'];
        $item=$basket['items'][0];
        $fee=(int)$t['total_shipping'];
        $total=(int)$t['total_price'];
        ow_l_check($basket['items_count']===1 && count($basket['items'])===1 && $basket['coupons']===[]
            && $item['sku']===$sku && $item['id']===$id && $item['quantity']===1 && $t['currency_code']==='KRW'
            && $t['currency_minor_unit']===0 && $basket['has_calculated_shipping']
            && $fee===4000 && $t['total_tax']==='0' && $t['total_fees']==='0'
            && $item['totals']['line_total']===(string)($total-$fee));
        $end=ow_l_now();
        return compact('sku','qty','start','end','regular','stored','unit','on_sale','fee','total');
    } finally {
        WC()->session->destroy_session();
    }
}
function ow_w_hold(array $items): bool {
    try {
        OfferWatch_Check_Windows::export($items);
    } catch (RuntimeException $e) {
        return $e->getMessage()==='No approved schedule.';
    }
    return false;
}
function ow_w_run(string $op): array {
    if ($op==='current') return ow_w_current();
    if (preg_match('/^window ([1-6])$/D',$op,$m)) return ow_w_cart((int)$m[1]);
    if ($op==='guest') return [ow_w_hold(ow_w_select([1]))];
    $manager=get_user_by('login','lead-manager');
    ow_l_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    if ($op==='seed') {
        $times=json_decode(file_get_contents(getenv('OW_LAB').'/dates.json'),true,8,JSON_THROW_ON_ERROR);
        ow_l_check(count($times)===6);
        $out=[];
        foreach ($times as $i=>[$a,$b]) $out[]=ow_w_make($i+1,$a,$b);
        return $out;
    }
    if ($op==='tick') return ow_w_tick();
    $all=ow_w_select(range(1,6));
    if ($op==='export') {
        $data=OfferWatch_Check_Windows::export(array_reverse($all));
        ow_l_check($data===OfferWatch_Check_Windows::export($all));
        return json_decode($data,true,8,JSON_THROW_ON_ERROR);
    }
    if ($op==='negative') {
        $a=time()+70;
        foreach (range(7,13) as $n) ow_w_make($n,$a,$a+60);
        $bad=$all[0];
        $bad['approved']=false;
        $wrong=$all[0];
        $wrong['id']=$all[1]['id'];
        $result=['unapproved'=>ow_w_hold([$bad]),'mismatch'=>ow_w_hold([$wrong]),'duplicate'=>ow_w_hold([$all[0],$all[0]])];
        foreach (['hidden','private','stock','open','password','job'] as $i=>$k)
            $result[$k]=ow_w_hold(ow_w_select([1,$i+7]));
        return $result;
    }
    if ($op==='revise') {
        $p=wc_get_product(ow_w_id(3));
        $p->set_sale_price('');
        $p->set_date_on_sale_from(null);
        $p->set_date_on_sale_to(null);
        $p->save();
        $p=wc_get_product(ow_w_id(6));
        $p->set_date_on_sale_from($p->get_date_on_sale_from()->getTimestamp()+3);
        $p->set_date_on_sale_to($p->get_date_on_sale_to()->getTimestamp()+3);
        $p->save();
        return [ow_w_hold($all),json_decode(OfferWatch_Check_Windows::export(ow_w_select([6,5,4,2,1])),true,8,JSON_THROW_ON_ERROR)];
    }
    if ($op==='late') return [ow_w_hold(ow_w_select([1]))];
    throw new RuntimeException();
}
