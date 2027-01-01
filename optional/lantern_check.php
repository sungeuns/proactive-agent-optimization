<?php
require_once __DIR__.'/lantern_timing.php';
require_once __DIR__.'/../examples/lantern/check.php';

function ow_signal_observer(int $id, array &$signals): void {
    $base = WC_Webhook::get_default_topic_hooks()['coupon.updated'];
    lt_assert($base === ['woocommerce_process_shop_coupon_meta','woocommerce_update_coupon']);
    foreach ($base as $action) {
        add_action($action, static function ($target) use ($id, &$signals) {
            if ((int)$target === $id) $signals[] = 'update';
        });
    }
    foreach (['increase'=>'up','decrease'=>'down'] as $key=>$label) {
        add_action("woocommerce_{$key}_coupon_usage_count", static function ($c) use ($id,$label,&$signals) {
            if ($c->get_id() === $id) $signals[] = $label;
        });
    }
    foreach (['added_post_meta','updated_post_meta','deleted_post_meta'] as $action) {
        add_action($action, static function ($unused,$target,$key) use ($id,&$signals) {
            if ((int)$target === $id && (str_starts_with($key,'_coupon_held_')
                || in_array($key,['usage_limit','usage_count','product_ids','exclude_product_ids','coupon_amount','date_expires'],true))) {
                $signals[] = 'meta';
            }
        },10,3);
    }
}

function ow_check_change(string $key): array {
    $signals = [];
    $c = ow_timed_coupon();
    ow_signal_observer($c->get_id(),$signals);
    switch ($key) {
        case 'same': $c->save(); break;
        case 'increment': $c->increase_usage_count(); break;
        case 'decrement': $c->decrease_usage_count(); break;
        case 'corrected': case 'spent':
            $c->set_usage_count($key==='spent'?2:0);
            $c->save();
            break;
        case 'exclude':
            $c->set_excluded_product_ids([wc_get_product_id_by_sku('L-BULK006')]);
            $c->save();
            break;
        case 'hold': case 'minute':
            if ($key==='minute') add_filter('woocommerce_coupon_hold_minutes',static fn()=>1);
            lt_assert(ow_time_fixture(['op'=>'hold','index'=>0])['ok']);
            if ($key==='minute') {
                lt_assert(preg_match('/^_coupon_held_(\d+)_/',get_option('offerwatch_trial_0'),$m));
                return ['expires'=>(int)$m[1]];
            }
            break;
        case 'release': case 'converted':
            lt_assert(ow_time_fixture(['op'=>'release','index'=>0])['held']===0);
            if ($key==='converted') $c->increase_usage_count();
            break;
        case 'other': case 'price':
            $p = wc_get_product(wc_get_product_id_by_sku($key==='other'?'L-BULK005':'L-BULK006'));
            $p->set_regular_price('114200');
            $p->set_price('114200');
            $p->save();
            break;
        default: throw new RuntimeException('Unknown lab transition');
    }
    return ['hooks'=>$signals];
}

function ow_check_now(): ?array {
    $q = new WP_REST_Request('GET', OfferWatch\Lantern\ROUTE);
    $q->set_query_params($_GET);
    $r = rest_do_request($q);
    $h = $r->get_headers();
    lt_assert(in_array($r->get_status(),[200,404],true) && $h['Cache-Control']==='private, no-store');
    if ($r->get_status()===404) return null;
    return ['body'=>$r->get_data(),'header'=>$h['X-OfferWatch-Timing']];
}

function ow_check_trial(array $m): array {
    offerwatch_patch_guard();
    if ($m['op']==='change') return ow_check_change($m['event']);
    lt_assert($m['op']==='read' && !wp_using_ext_object_cache());
    $first = ow_check_now();
    $mode = $m['mode'];
    if ($mode==='cold') return ['reply'=>$first];
    lt_assert(in_array($mode,['reset','warm'],true) && $first !== null);
    $prev = $_GET['offerwatch_check'];
    $dir = getenv('OW_LAB').'/'.$mode;
    $out = fopen($dir.'.ready','wb');
    fwrite($out,json_encode($first,JSON_THROW_ON_ERROR)."\n");
    fclose($out);
    $input = fopen($dir.'.next','r+');
    $read = [$input];
    $w = $x = null;
    lt_assert(stream_select($read,$w,$x,8)===1);
    $check = rtrim(fgets($input,40),"\n");
    fclose($input);
    if ($check === 'stop') return ['stopped'=>true];
    lt_assert(preg_match('/^[0-9a-f]{32}$/D',$check) && $prev!==$check);
    if ($mode==='reset') {
        $reply = OfferWatch\Lantern\Trial\reread($prev,$check);
        lt_assert(OfferWatch\Lantern\Trial\reread($prev,bin2hex(random_bytes(16)))===null);
    } else {
        $_SERVER['QUERY_STRING']='offerwatch_check='.$check;
        $_SERVER['REQUEST_URI']='/wp-json'.OfferWatch\Lantern\ROUTE.'?'.$_SERVER['QUERY_STRING'];
        $_GET = $_REQUEST = ['offerwatch_check'=>$check];
        $reply = ow_check_now();
    }
    return ['reply'=>$reply];
}
