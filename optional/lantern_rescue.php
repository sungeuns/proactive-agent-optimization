<?php
// Synthetic local campaigns only. No public API, callback URL or network delivery.
(static function () {
    $dir = getenv('OW_LAB');
    if (!$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $dir)
        || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock") return;
    $option = 'ow_rescue_schedule';
    $hook = 'ow_rescue_confirm';
    $group = 'ow-rescue-local';
    if (PHP_SAPI === 'cli-server' && ($_SERVER['REMOTE_ADDR'] ?? '') === '127.0.0.1'
        && getenv('OW_LAB_KEY') && hash_equals(getenv('OW_LAB_KEY'), $_SERVER['HTTP_X_OW_LAB'] ?? '')
        && ($_SERVER['HTTP_X_OW_ADVICE'] ?? '') === '1') {
        add_filter('rest_prepare_page', static function ($response, $post, $request) use ($option) {
            $plan = get_option($option);
            $grant = get_option('ow_blend_grant');
            if (!$grant || !$plan || $plan['grant'] !== $grant || !is_int($plan['at'])
                || $grant['identity']['end'] <= time() || $request->get_method() !== 'GET'
                || !$response instanceof WP_REST_Response || $response->get_status() !== 200
                || !in_array($post->ID, $grant['pages'], true)) return $response;
            $data = $response->get_data();
            $html = $data['content']['rendered'] ?? '';
            if (!str_starts_with($html, "<h2>공개 쿠폰 안내</h2>\n")) return $response;
            $at = $plan['at'];
            $data['content']['rendered'] .= $post->ID === $grant['pages'][1]
                ? '<pre>'.json_encode(['revisit_ms'=>$at], JSON_THROW_ON_ERROR)."</pre>\n"
                : "<p>다시 확인할 시각 {$at}밀리초 (Unix) · 할인 미확정</p>\n";
            $response->set_data($data);
            return $response;
        }, 26, 3);
        return;
    }
    if (PHP_SAPI !== 'cli' || getcwd() !== $dir || ($GLOBALS['role'] ?? null) !== 'versions') return;
    $args = $GLOBALS['input']['rescue'] ?? null;
    if (!is_array($args)) return;
    $now = static fn() => (int)floor(microtime(true)*1000);
    $check = static function ($ok) {
        if (!$ok) throw new RuntimeException('Private coupon recovery fixture');
    };
    $write = static function ($record) use ($check,$dir) {
        $raw = json_encode($record,JSON_THROW_ON_ERROR);
        $check(file_put_contents("$dir/rescue.json",$raw) === strlen($raw));
    };
    $pending = static function () use ($hook,$group) {
        return array_map('intval', array_values(as_get_scheduled_actions([
            'hook'=>$hook,'group'=>$group,'status'=>ActionScheduler_Store::STATUS_PENDING,
            'per_page'=>10
        ], 'ids')));
    };
    if ($args['op'] === 'edit') {
        $check(($GLOBALS['input']['blend']['op'] ?? null)==='edit' && is_bool($args['ack']));
        add_action('woocommerce_coupon_updated_props', static function ($c, $props)
            use ($now,$check,$args,$hook,$group,$option,$write,$pending) {
            $grant = get_option('ow_blend_grant');
            $check($grant === get_option($option)['grant'] && $c->get_id() === $grant['identity']['cid']
                && in_array('limit_usage_to_x_items',$props,true));
            $stamp = $now();
            $open = $c->get_limit_usage_to_x_items() === 0;
            $ack = $open ? $args['ack'] : null;
            $job = null;
            if ($open && !$ack) {
                $job = as_enqueue_async_action($hook, [$c->get_id(),$stamp], $group);
                $check(is_int($job) && $job > 0);
            }
            $write(compact('stamp','open','ack','job') + ['pending'=>$pending()]);
        }, 15, 2);
        return;
    }
    add_action('wp_loaded',static function () use ($args,$option,$check,$hook,$now,$write,$pending) {
        $start = $now();
        $grant = get_option('ow_blend_grant');
        $check($grant && $grant['identity']['end'] > time() && $args['code'] === $grant['identity']['code']);
        if ($args['op']==='plan') {
            $at = $args['at'];
            $check($pending()===[] && ($at===null || (is_int($at) && $at > $start && $at < $grant['identity']['end']*1000)));
            $check(update_option($option,compact('grant','at'),false));
            $check(get_option($option)===compact('grant','at'));
            $finish = $now();
            $write(compact('start','finish','at')+['scheduler'=>ActionScheduler_Versions::instance()->latest_version()]);
            return;
        }
        $check($args['op']==='retry' && is_bool($args['up']) && $grant === get_option($option)['grant']);
        $jobs = $pending();
        $check(count($jobs) === 1);
        $job = $jobs[0];
        $events = [];
        add_action($hook, static function ($id,$stamp) use (&$events,$grant,$check,$now,$args,$option) {
            $at = $now();
            $check(is_int($stamp) && $stamp < $at && $id === $grant['identity']['cid']);
            $c = new WC_Coupon($id);
            $fresh = get_option('ow_blend_grant') === $grant && get_option($option)['grant'] === $grant
                && $grant['identity']['end']*1000 > $at && $c->get_status() === 'publish'
                && $c->get_code() === strtolower($grant['identity']['code'])
                && (int)$c->get_limit_usage_to_x_items() === 0;
            $status = !$fresh ? 'suppressed' : ($args['up'] ? 'delivered' : 'lost');
            $events[] = compact('at','stamp','status');
        }, 10, 2);
        ActionScheduler::runner()->process_action($job, 'Local recovery experiment');
        $state = ActionScheduler::store()->get_status($job);
        $check($state === 'complete' && count($events)===1 && !$pending());
        $finish = $now();
        $write(compact('start','finish','job','state','events'));
    }, 48);
})();
