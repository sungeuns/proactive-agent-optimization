<?php
require_once __DIR__.'/recheck_coupon.php';
require_once __DIR__.'/woo/rest.php';
offerwatch_patch_guard();

function lt_assert($value) {
    if (!$value) throw new RuntimeException('Unexpected Lantern lab state');
}
function lt_request(array $msg): array {
    $op=$msg['op'];
    if ($op==='install') {
        require_once ABSPATH.'wp-admin/includes/plugin.php';
        $file='offerwatch-lantern/offerwatch-lantern.php';
        $res=activate_plugin($file);
        lt_assert(!is_wp_error($res) && is_plugin_active($file));
        $coupon=wc_get_coupon_id_by_code('save10');
        lt_assert((bool)$coupon);
        return ['id'=>$coupon,'only'=>!is_plugin_active('offerwatch-delivery/offerwatch-delivery.php') &&
            !is_plugin_active('offerwatch-allowance/offerwatch-allowance.php')];
    }
    if ($op==='read') {
        $request=new WP_REST_Request('GET','/offerwatch-lantern/v1/current');
        $request->set_query_params($_GET);
        if (!empty($msg['auth'])) $request->set_header('Cart-Token','synthetic-token');
        $r=rest_do_request($request);
        return ['status'=>$r->get_status(),'body'=>$r->get_status()===200?$r->get_data():null,
            'cache'=>$r->get_headers()['Cache-Control']??null];
    }
    if ($op==='used') {
        $coupon=new WC_Coupon(wc_get_coupon_id_by_code('save10'));
        lt_assert($coupon->get_usage_limit_per_user()===1);
        $coupon->increase_usage_count('used@example.invalid');
        return ['ok'=>true];
    }
    if ($op==='orders') return ['orders'=>count(wc_get_orders(['limit'=>-1,'return'=>'ids']))];
    if ($op!=='quote') throw new RuntimeException('Unknown operation');
    $pid=$msg['id'];
    lt_assert(is_int($pid) && isset(OFFERWATCH_LANTERN['items'][$pid]));
    $email=match($msg['context']) {
        'used'=>'used@example.invalid', 'fresh'=>'fresh@example.invalid', 'anonymous'=>'',
        default=>throw new RuntimeException('Unexpected identity'),
    };
    $count=0;
    add_filter('rest_pre_dispatch',static function($result,$server,$request) use($email,&$count) {
        $path=$request->get_route();
        if (str_starts_with($path,'/wc/store/v1/')) $count++;
        if ($email!=='' && $path==='/wc/store/v1/cart/update-customer') {
            $data=$request->get_json_params();
            $data['billing_address']['email']=$email;
            $request->set_body(wp_json_encode($data));
        }
        return $result;
    },10,3);
    $q=offerwatch_rest($pid,['coupon'=>'save10']);
    $proof=null;
    if ($email!=='') {
        lt_assert(WC()->customer->get_billing_email()===$email);
        $proof=OfferWatch\Lantern\verify_customer($email,true);
    }
    return ['cart'=>$q,'proof'=>$proof,'requests'=>$count];
}
