<?php
// Bound to the existing CLI test fixture and synthetic checkout.
require_once __DIR__.'/lantern_timing.php';
require_once __DIR__.'/../examples/lantern/reason.php';

function ow_reason(array $msg): array {
    offerwatch_patch_guard();
    $coupon=ow_timed_coupon();
    if ($msg['op']==='set') {
        lt_assert(in_array($msg['used'],[0,1,2],true) && $msg['used'] <= $coupon->get_usage_limit());
        $coupon->set_usage_count($msg['used']);
        $coupon->save();
        return ['used'=>ow_timed_coupon()->get_usage_count()];
    }
    lt_assert($msg['op']==='read');
    add_filter('rest_request_after_callbacks',static function ($res,$handler,$req) use ($msg) {
        if ($req->get_route()!=='/offerwatch-lantern/v1/current' || $req->get_method()!=='GET'
            || !($res instanceof WP_REST_Response) || $res->get_status()!==200
            || ($res->get_headers()['Cache-Control']??'')!=='private, no-store') return $res;
        $header=$res->get_headers()['X-OfferWatch-Timing']??null;
        if (!$header || !isset($msg['reason'])) return $res;
        try {
            $reason=OfferWatch\Lantern\reason_for_last($res->get_data(),$header,$msg['reason']);
            if ($reason!==null) $res->header('X-OfferWatch-Held',$reason);
        } catch (Throwable $e) {}
        return $res;
    },20,3);
    $request=new WP_REST_Request('GET','/offerwatch-lantern/v1/current');
    $request->set_query_params($_GET);
    $r=rest_do_request($request);
    $h=$r->get_headers();
    return ['status'=>$r->get_status(),'body'=>$r->get_status()===200?$r->get_data():null,
        'cache'=>$h['Cache-Control']??null,'header'=>$h['X-OfferWatch-Timing']??null,
        'reason'=>$h['X-OfferWatch-Held']??null];
}
