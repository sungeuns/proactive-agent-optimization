<?php
// Local research only. Observe normal scheduler jobs, never send the captured messages.
(static function () {
    $dir = getenv('OW_LAB');
    if (PHP_SAPI !== 'cli' || !$dir || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $dir)
        || getcwd() !== $dir || !defined('ABSPATH') || ABSPATH !== "$dir/wordpress/"
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
        || WP_ENVIRONMENT_TYPE !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
        || DB_HOST !== "localhost:$dir/store.sock" || ($GLOBALS['role'] ?? null) !== 'versions') return;
    $op = $GLOBALS['input']['flare'] ?? null;
    $editing = ($GLOBALS['input']['blend']['op'] ?? null) === 'edit';
    if (!$editing && !$op) return;
    $now = static fn() => (int)floor(microtime(true)*1000);
    $url = 'https://offerwatch.invalid/flare';
    $events = [];
    $topics = ['coupon.updated','action.woocommerce_update_coupon'];
    $write = static function ($v) use ($dir) {
        $s = json_encode($v,JSON_THROW_ON_ERROR);
        if (file_put_contents("$dir/flare.json",$s)!==strlen($s)) throw new RuntimeException('Recorder');
    };
    $must = static function ($ok, $where) {
        if (!$ok) throw new RuntimeException('Isolated signal: '.$where);
    };
    $target = static function () use ($must) {
        $grant = get_option('ow_blend_grant');
        $id = $grant['identity']['cid'] ?? null;
        $must(is_int($id) && $id>0 && get_post_type($id)==='shop_coupon', 'unapproved');
        return $id;
    };
    $pending = static function () use ($target,$must) {
        $id = $target();
        $map = get_option('ow_flare_webhooks');
        $jobs = as_get_scheduled_actions(['hook'=>'woocommerce_deliver_webhook_async','group'=>'woocommerce-webhooks',
            'status'=>ActionScheduler_Store::STATUS_PENDING,'per_page'=>30],'ids');
        $out = [];
        foreach ($jobs as $job) {
            $args = ActionScheduler::store()->fetch_action($job)->get_args();
            $which = array_search((int)$args['webhook_id'],$map,true);
            $must($which!==false && (int)$args['arg']===$id && !isset($out[$which]), 'unrelated job');
            $out[$which]=(int)$job;
        }
        ksort($out);
        return $out;
    };
    add_filter('woocommerce_webhook_enable_delivery_log','__return_false');
    add_filter('pre_http_request',static function ($prior,$args,$destination) use ($url,&$events,$topics,$target,$must,$op,$now) {
        if ($destination!==$url || !in_array($op,['send','fail'],true)) return new WP_Error('offline','Local only');
        $must($args['method']==='POST' && $args['redirection']===0, 'transport');
        $which = array_search($args['headers']['X-WC-Webhook-Topic']??null,$topics,true);
        $must($which!==false,'topic');
        $body = json_decode($args['body'],true,32,JSON_THROW_ON_ERROR);
        $dto=['topic'=>$topics[$which], 'bytes'=>strlen($args['body']), 'at'=>$now()];
        if ($which===0) {
            $must(($body['id']??0)===$target() && array_key_exists('limit_usage_to_x_items',$body), 'coupon');
            $dto['limit']=$body['limit_usage_to_x_items'];
            $dto['fields']=array_values(array_intersect(['code','email_restrictions','used_by','meta_data'],array_keys($body)));
        } else {
            $must($body===['action'=>'woocommerce_update_coupon','arg'=>$target()],'hint');
        }
        $events[]=$dto;
        $code=$op==='fail'?503:200;
        return ['headers'=>[],'body'=>'','response'=>['code'=>$code,'message'=>'Lab'],'cookies'=>[]];
    },PHP_INT_MAX,3);

    if ($editing) {
        $updates=[];
        add_action('woocommerce_coupon_updated_props',static function ($coupon,$props) use ($now,$target,&$updates) {
            if ($coupon->get_id()!==$target()) return;
            $updates[]=['at'=>$now(),'changed'=>in_array('limit_usage_to_x_items',$props,true),
                'limit'=>(int)$coupon->get_limit_usage_to_x_items()];
        },15,2);
        add_action('shutdown',static function () use ($pending,$write,$now,&$updates) {
            $write(['updates'=>$updates,'queued'=>did_action('woocommerce_webhook_process_delivery'),
                'jobs'=>$pending(),'at'=>$now()]);
        },99);
        return;
    }
    add_action('wp_loaded',static function () use ($op,$url,$topics,$pending,$write,$now,$must,&$events) {
        $start=$now();
        if ($op==='setup') {
            $user=get_user_by('login','local-operator');
            $must($user && user_can($user,'manage_woocommerce') && !get_option('ow_flare_webhooks'), 'operator');
            $ids=[];
            foreach ($topics as $topic) {
                $hook=new WC_Webhook();
                $hook->set_user_id($user->ID);
                $hook->set_delivery_url($url);
                $hook->set_name('Local coupon study');
                $hook->set_status('active');
                $hook->set_secret(bin2hex(random_bytes(32)));
                $hook->set_topic($topic);
                $hook->set_api_version('wp_api_v3');
                $ids[]=$hook->save();
                $must($hook->get_topic()===$topic && $hook->get_id()>0,'save');
            }
            $must(add_option('ow_flare_webhooks',$ids,'',false), 'existing');
            $write(['topics'=>$topics,'scheduler'=>ActionScheduler_Versions::instance()->latest_version()]);
            return;
        }
        $must(in_array($op,['send','fail','count'],true),'operation');
        $jobs=$pending();
        $states=[];
        if ($op!=='count') foreach ($jobs as $job) {
            ActionScheduler::runner()->process_action($job,'Local coupon lab');
            $states[]=ActionScheduler::store()->get_status($job);
        }
        $fails=[];
        foreach (get_option('ow_flare_webhooks') as $id) {
            $hook=new WC_Webhook($id);
            $must($hook->get_status()==='active','status');
            $fails[]=(int)$hook->get_failure_count();
        }
        $after=$pending();
        $finish=$now();
        $write(compact('op','start','jobs','states','events','fails','after','finish'));
    },48);
})();
