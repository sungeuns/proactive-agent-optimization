<?php
// Local CLI, isolated store only. Never pass an external coupon or create an order.
require_once __DIR__.'/lantern.php';

function ow_timed_coupon() {
    $c = new WC_Coupon(wc_get_coupon_id_by_code('save10'));
    lt_assert($c->get_id() && $c->get_code()==='save10' && $c->get_amount()==10000);
    return $c;
}

function ow_time_fixture(array $msg): array {
    offerwatch_patch_guard();
    $c = ow_timed_coupon();
    $store = $c->get_data_store();
    $op = $msg['op'];
    if ($op === 'read') {
        $request=new WP_REST_Request('GET','/offerwatch-lantern/v1/current');
        $request->set_query_params($_GET);
        if (!empty($msg['auth'])) $request->set_header('Cart-Token','synthetic');
        $r=rest_do_request($request);
        $text=$r->get_headers()['X-OfferWatch-Timing']??null;
        return ['status'=>$r->get_status(),'body'=>$r->get_status()===200?$r->get_data():null,
            'cache'=>$r->get_headers()['Cache-Control']??null, 'json'=>$text,
            'html'=>$text ? OfferWatch\Lantern\timing_span(json_decode($text,true,16,JSON_THROW_ON_ERROR)) : null];
    }
    if ($op==='start') {
        $c->set_date_expires($msg['expires']);
        $c->set_usage_limit($msg['limit']);
        $c->set_usage_count(0);
        $c->set_usage_limit_per_user(0);
        $c->set_product_ids([wc_get_product_id_by_sku('L-BULK006')]);
        $c->set_excluded_product_ids([]);
        $c->set_individual_use(true);
        $c->save();
        $c=ow_timed_coupon();
        lt_assert(($c->get_date_expires() ? $c->get_date_expires()->getTimestamp() : null)===$msg['expires']);
    } elseif ($op==='hold') {
        $key=$store->check_and_hold_coupon($c);
        if (is_string($key) && str_starts_with($key,'_coupon_held_')) {
            lt_assert(add_option('offerwatch_trial_'.$msg['index'],$key));
            return ['ok'=>true];
        }
        lt_assert($key===0);
        return ['ok'=>false];
    } elseif ($op==='release') {
        $name='offerwatch_trial_'.$msg['index'];
        $key=get_option($name);
        lt_assert(is_string($key) && str_starts_with($key,'_coupon_held_'));
        lt_assert(delete_post_meta($c->get_id(),$key) && delete_option($name));
    } elseif ($op==='deplete') {
        lt_assert($c->get_usage_limit() > 0);
        $c->set_usage_count($c->get_usage_limit()-(int)$store->get_tentative_usage_count($c->get_id()));
        $c->save();
    } elseif ($op!=='count') {
        throw new RuntimeException('Missing fixture action');
    }
    $held=$store->get_tentative_usage_count($c->get_id());
    lt_assert(ctype_digit((string)$held));
    return ['used'=>$c->get_usage_count(),'held'=>(int)$held,'limit'=>$c->get_usage_limit()];
}
