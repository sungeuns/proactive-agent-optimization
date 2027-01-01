<?php
// Included only by the guarded, ephemeral CLI store with no customer sessions.
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
shelf_need($role==='shelf' && $input['op']==='native' && empty($_COOKIE) &&
    !get_current_user_id() && wp_get_environment_type()==='local' && WP_HTTP_BLOCK_EXTERNAL);

function finishline_response(int $status,array $body,bool $remove): array {
    if ($remove) return ['cleared'=>$body===[],'status'=>$status];
    if ($status!==201) {
        $error=$body['code']??($body['errors'][0]['code']??'unknown');
        shelf_need(preg_match('/^[a-z_]{1,100}$/D',$error));
        return compact('status','error');
    }
    $items=[]; $t=$body['totals'];
    foreach($body['items'] as $row) {
        $items[]=[$row['sku'],$row['id'],$row['quantity']];
    }
    $s=$body['shipping_rates'][0]['shipping_rates']??[];
    $zone=$body['shipping_address']['postcode'];
    shelf_need($body['errors']===[] && !$body['coupons'] && $t['currency_code']==='KRW' &&
        $body['has_calculated_shipping'] && count($s)===1 && $s[0]['selected'] &&
        $s[0]['method_id']==='flat_rate' && $s[0]['price']===$t['total_shipping'] &&
        (int)$t['total_tax']===0 && (int)$t['currency_minor_unit']===0);
    $costs=array_map(static fn($k)=>(int)$t['total_'.$k],['items','shipping','fees','price']);
    return compact('status','items','zone','costs');
}

function finishline_trial(array $q): array {
    $which=$q['which'];
    $ids=get_option('shelf_ids');
    $skus=$q['skus'];
    $zone=$q['zone'];
    shelf_need(in_array($zone,['04524','63122'],true) &&
        in_array($which,['fresh','loop','plain','reset'],true) &&
        in_array(count($skus),$which==='fresh'?[1]:[4,8],true) &&
        count(array_unique($skus))===count($skus) && !array_diff($skus,array_keys($ids)));
    $started=shelf_now();
    $nonce=null;
    $call=static function($method,$path,$body=null) use (&$nonce) {
        $req=new WP_REST_Request($method,'/wc/store/v1/'.$path);
        if ($method!=='GET') {
            shelf_need($nonce);
            $req->set_header('Nonce',$nonce);
            if ($body!==null) {
                $req->set_header('Content-Type','application/json');
                $req->set_body(wp_json_encode($body));
            }
        }
        $res=rest_do_request($req);
        shelf_need(!get_current_user_id() && WC()->customer->get_id()===0);
        $nonce=$res->get_headers()['Nonce']??$nonce;
        return ['status'=>$res->get_status(),
            'body'=>json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR)];
    };
    try {
        $start=$call('GET','cart');
        shelf_need($start['status']===200 && !$start['body']['items'] && !$start['body']['items_count']);
        $dest=['country'=>'KR','state'=>'','postcode'=>$zone];
        $setup=$call('POST','cart/update-customer',['shipping_address'=>$dest,'billing_address'=>$dest]);
        shelf_need($setup['status']===200 && !$setup['body']['items'] && !$setup['body']['items_count']);
        $requests=[];
        foreach ($skus as $sku) {
            $requests[]=['method'=>'POST','path'=>'/wc/store/v1/cart/add-item','headers'=>['Nonce'=>$nonce],
                'body'=>['id'=>$ids[$sku],'quantity'=>1]];
            if ($which==='loop' || $which==='reset') {
                $requests[]=['method'=>'DELETE','path'=>'/wc/store/v1/cart/items','headers'=>['Nonce'=>$nonce]];
            }
        }
        $outer=null;
        if ($which==='plain' || $which==='reset') {
            $batch=$call('POST','batch',['requests'=>$requests]);
            $outer=$batch['status'];
            $answers=$batch['body']['responses']??[];
        } else {
            $answers=[];
            foreach($requests as $r)$answers[]=$call($r['method'],substr($r['path'],strlen('/wc/store/v1/')),$r['body']??null);
        }
        $rows=[];
        foreach ($answers as $i=>$part) {
            $rows[]=finishline_response($part['status'],$part['body'],$requests[$i]['method']==='DELETE');
        }
        $finished=shelf_now();
        return compact('started','finished','outer','rows');
    } finally {
        if(WC()->session)WC()->session->destroy_session();
    }
}
ow_reply(finishline_trial($input));
