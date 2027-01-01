<?php
// No order or checkout request. This hook runs inside the disposable local guest store.
require_once __DIR__.'/recheck_coupon.php';
require_once __DIR__.'/woo/rest.php';
offerwatch_patch_guard();

function li_require($value): void {
    if (!$value) throw new RuntimeException('Unexpected isolated coupon condition');
}

function li_run(string $stage): array {
    $id=wc_get_coupon_id_by_code('save10');
    $coupon=new WC_Coupon($id);
    $pid=wc_get_product_id_by_sku('L-BULK006');
    $account=get_user_by('login','local-operator');
    li_require($account && $account->user_email==='owner@example.invalid' && $pid && $id &&
        $coupon->get_discount_type()==='fixed_cart' && (string)$coupon->get_amount()==='10000');
    $old='prior@example.invalid';
    $fresh='other@example.invalid';
    $later='late@example.invalid';
    $owner=$account->user_email;
    if ($stage==='init') {
        $coupon->set_usage_limit_per_user(1);
        $coupon->set_individual_use(true);
        $coupon->set_product_ids([$pid]);
        li_require($coupon->save()===$id);
        return ['uses'=>(int)$coupon->get_usage_count()];
    }
    li_require((int)$coupon->get_usage_limit_per_user()===1 && !$coupon->get_usage_limit());
    if ($stage==='record') {
        $coupon->increase_usage_count($old);
        $coupon->increase_usage_count($account->ID);
        return ['uses'=>(int)$coupon->get_usage_count()];
    }
    if ($stage==='end') return ['uses'=>(int)$coupon->get_usage_count(),
        'orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids']))];
    [$address,$posted]=match($stage){
        'blank','blankAfter'=>['',''],
        'before','prior'=>[$old,$old],
        'case'=>[strtoupper($old),strtoupper($old)],
        'fresh'=>[$fresh,$fresh],
        'ownerBefore','owner'=>[$owner,$owner],
        'latePrior'=>['',$old],
        'lateFresh'=>['',$fresh],
        'switched'=>[$fresh,$old],
        'consume','consumed'=>[$later,$later],
        default=>throw new RuntimeException('Unknown identity condition'),
    };
    $requests=0;
    $updates=0;
    add_filter('rest_pre_dispatch', static function($result,$server,$request) use($address,&$updates,&$requests) {
        $path=$request->get_route();
        if (str_starts_with($path,'/wc/store/v1/')) $requests++;
        if ($path==='/wc/store/v1/cart/update-customer' && $address!=='') {
            $data=$request->get_json_params();
            $data['billing_address']['email']=$address;
            $request->set_body(wp_json_encode($data));
            $updates++;
        }
        return $result;
    },10,3);
    $quote=offerwatch_rest($pid,['coupon'=>'save10']);
    $actual=WC()->customer->get_billing_email();
    li_require(strtolower($actual)===strtolower($address) && get_current_user_id()===0);
    li_require($updates===(int)($address!=='') && $requests===5 && $quote['status']==='ready' &&
        $quote['sku']==='L-BULK006' && $quote['discount']===10000 && $quote['coupon_applied'] &&
        $quote['count']===1 && $quote['currency']==='KRW' && $quote['total']===94200);
    li_require(!wc_notice_count('error') && WC()->cart->has_discount('save10'));
    $prior=(int)$coupon->get_usage_count();
    if ($stage==='consume') $coupon->increase_usage_count($later);
    $store=$coupon->get_data_store();
    $by_email=$posted===''?null:(int)$store->get_usage_by_email($coupon,strtolower($posted));
    $by_account=$posted===$owner?(int)$store->get_usage_by_user_id($coupon,$account->ID):0;
    WC()->cart->check_customer_coupons(['billing_email'=>$posted]);
    return ['cartEmail'=>$actual!=='','posted'=>$posted!=='','bound'=>$actual!=='' && strtolower($actual)===strtolower($posted),
        'requests'=>$requests,'total'=>$quote['total'],'prior'=>$prior,'uses'=>(int)$coupon->get_usage_count(),
        'byEmail'=>$by_email,'byAccount'=>$by_account,'errors'=>wc_notice_count('error'),
        'retained'=>WC()->cart->has_discount('save10')];
}
