<?php
/** Disposable WooCommerce CLI only. Capture approved fields just before HTTP. */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL || WP_DEBUG
    || !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type() !== 'local'
    || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
require_once __DIR__.'/hooks.php';
offerwatch_patch_guard();

const NQ_URL = 'https://queue.example.invalid/probe';
const NQ_TOPIC = 'product.updated';
const NQ_JOB = 'woocommerce_deliver_webhook_async';
const NQ_PRODUCTS = ['A','B','C','D'];

function nq_check($ok) {
    if (!$ok) throw new RuntimeException('Invalid local queue observation');
}

function nq_ms() {
    return (int)floor(microtime(true)*1000);
}

function nq_product($key) {
    nq_check(in_array($key, NQ_PRODUCTS, true));
    $p = new WC_Product_Simple(wc_get_product_id_by_sku("NQ-$key"));
    nq_check($p->get_id() && $p->get_sku()==="NQ-$key" && $p->get_virtual());
    return $p;
}

function nq_seed() {
    update_option('woocommerce_currency', 'KRW');
    update_option('woocommerce_price_num_decimals', '0');
    update_option('woocommerce_coming_soon', 'no');
    $ids=[];
    foreach (NQ_PRODUCTS as $key) {
        nq_check(!wc_get_product_id_by_sku("NQ-$key"));
        $p = new WC_Product_Simple();
        $p->set_name("NQ-$key");
        $p->set_sku("NQ-$key");
        $p->set_status('publish');
        $p->set_regular_price('150000');
        $p->set_virtual(true);
        $p->set_tax_status('none');
        $ids[$key]=$p->save();
    }
    return $ids;
}

function nq_setup() {
    $req = new WP_REST_Request('POST', '/wc/v3/webhooks');
    $req->set_param('topic', NQ_TOPIC);
    $req->set_param('delivery_url', NQ_URL);
    $result=rest_do_request($req);
    nq_check($result->get_status()===201);
    $hook=new WC_Webhook($result->get_data()['id']);
    nq_check($hook->get_delivery_url()===NQ_URL && $hook->get_topic()===NQ_TOPIC
        && $hook->get_status()==='active' && !$hook->get_pending_delivery());
    return ['status'=>$result->get_status(), 'id'=>$hook->get_id(), 'api'=>$hook->get_api_version(),
        'hooks'=>$hook->get_hooks()];
}

function nq_pending() {
    $ids=as_get_scheduled_actions([
        'hook'=>NQ_JOB, 'group'=>'woocommerce-webhooks',
        'status'=>ActionScheduler_Store::STATUS_PENDING, 'per_page'=>20,
    ], 'ids');
    sort($ids, SORT_NUMERIC);
    $jobs=[];
    foreach ($ids as $id) {
        $job=ActionScheduler::store()->fetch_action($id);
        $args=$job->get_args();
        nq_check(array_keys($args)===['webhook_id','arg'] && is_int($args['arg']));
        $jobs[]=['id'=>(int)$id, 'due'=>$job->get_schedule()->get_date()->getTimestamp(),
            'webhook'=>$args['webhook_id'], 'product'=>$args['arg']];
    }
    return $jobs;
}

function nq_data($item) {
    $p=nq_product($item);
    return [
        'product'=>$p->get_id(), 'regular'=>(int)$p->get_regular_price('edit'),
        'price'=>(int)$p->get_price('edit'), 'on_sale'=>$p->is_on_sale(),
        'sale'=>(int)$p->get_sale_price('edit'),
        'from'=>$p->get_date_on_sale_from('edit')?->getTimestamp(),
        'to'=>$p->get_date_on_sale_to('edit')?->getTimestamp(),
        'modified'=>$p->get_date_modified('edit')?->getTimestamp(),
    ];
}

function nq_edges() {
    $jobs=[];
    foreach (['start','end'] as $edge) {
        $ids=as_get_scheduled_actions(['hook'=>"wc_product_{$edge}_scheduled_sale",
            'group'=>'woocommerce-sales', 'status'=>ActionScheduler_Store::STATUS_PENDING,
            'per_page'=>20], 'ids');
        sort($ids, SORT_NUMERIC);
        foreach ($ids as $id) {
            $job=ActionScheduler::store()->fetch_action($id);
            $jobs[]=['edge'=>$edge,'product'=>$job->get_args()['product_id'],
                'due'=>$job->get_schedule()->get_date()->getTimestamp(),'id'=>(int)$id];
        }
    }
    return $jobs;
}

function nq_edit($p, $op, $input) {
    switch ($op) {
        case 'description':
            $p->set_description('First text');
            $p->save();
            $p->set_description('Second text');
            break;
        case 'regular': $p->set_regular_price('140000'); break;
        case 'schedule':
            $at=$input['at'];
            nq_check(is_int($at) && $at>time() && $at<=time()+300);
            $p->set_date_on_sale_from($at);
            $p->set_date_on_sale_to($at+7);
            $p->set_sale_price((string)$input['unit']);
            break;
        case 'immediate': case 'cancel':
            $p->set_date_on_sale_from(null);
            $p->set_date_on_sale_to(null);
            $p->set_sale_price($op==='cancel' ? '' : (string)$input['unit']);
            break;
        case 'resave': break;
        default: nq_check(false);
    }
    $p->save();
}

function nq_http(&$r) {
    // Disable the default Woo delivery logger, which otherwise includes headers.
    add_filter('woocommerce_webhook_enable_delivery_log', '__return_false', PHP_INT_MAX);
    $ids=[];
    add_filter('pre_http_request', static function($blocked,$args,$url) use (&$r,&$ids) {
        // The bootstrap unconditionally blocked transport at this same priority.
        nq_check(is_wp_error($blocked) && $blocked->get_error_code()==='offline');
        if ($url!==NQ_URL) return $blocked;
        nq_check($args['method']==='POST');
        if (preg_match('/^webhook_id=[1-9][0-9]*$/D', $args['body'])) {
            $r['ping']++;
        } else {
            $now=nq_ms();
            $h=$args['headers'];
            nq_check($h['X-WC-Webhook-Topic']===NQ_TOPIC && $h['Content-Type']==='application/json'
                && !empty($h['X-WC-Webhook-Signature']) && !empty($h['X-WC-Webhook-Delivery-ID']));
            // Keep only a request-local equality class. Never export headers or raw body.
            $id=$h['X-WC-Webhook-Delivery-ID'];
            $ids[$id] ??= count($ids)+1;
            $d=json_decode($args['body'],true,32,JSON_THROW_ON_ERROR);
            nq_check(in_array($d['sku'],['NQ-A','NQ-B','NQ-C','NQ-D'],true));
            $utc=static fn($stamp)=>$stamp===null ? null : strtotime($stamp.'Z');
            $r['wire'][]=[
                'ms'=>$now, 'id_class'=>$ids[$id], 'bytes'=>strlen($args['body']),
                'product'=>$d['id'], 'regular'=>(int)$d['regular_price'], 'price'=>(int)$d['price'],
                'on_sale'=>$d['on_sale'], 'sale'=>(int)$d['sale_price'],
                'from'=>$utc($d['date_on_sale_from_gmt']), 'to'=>$utc($d['date_on_sale_to_gmt']),
                'modified'=>$utc($d['date_modified_gmt']),
            ];
        }
        return ['response'=>['code'=>$r['op']==='fail' ? 503 : 204,'message'=>'Local stub'],
            'headers'=>[],'body'=>'','cookies'=>[]];
    }, PHP_INT_MAX, 3);
}

function nq_run($job,$due,&$r) {
    nq_check(time()>=$due);
    $start=hrtime(true);
    ActionScheduler::runner()->process_action($job, 'Local CLI');
    $us=(int)((hrtime(true)-$start)/1000);
    nq_check(ActionScheduler::store()->get_status($job)===ActionScheduler_Store::STATUS_COMPLETE);
    $r['jobs'][]=['id'=>$job,'due'=>$due,'us'=>$us];
}

function nq_request($input) {
    $op=$input['op'];
    $keys=str_split($input['items']);
    $r=['op'=>$op,'items'=>$input['items'],'before'=>nq_pending(),'ping'=>0,'wire'=>[],'jobs'=>[],
        'updates'=>[],'eligible'=>[],'ignored'=>[],'responses'=>[]];
    nq_http($r);
    add_action('woocommerce_update_product', static function($id,$product) use (&$r) {
        $r['updates'][]=['product'=>(int)$id,'stored'=>(int)get_post_meta($id,'_price',true),
            'object'=>(int)$product->get_price('edit')];
    }, 9, 2);
    add_action('woocommerce_webhook_delivery', static function($_args,$response,$elapsed,$arg,$hook) use (&$r) {
        $r['responses'][]=['code'=>wp_remote_retrieve_response_code($response),
            'failures'=>(new WC_Webhook($hook))->get_failure_count(),'product'=>$arg];
    }, 10, 5);
    add_action('woocommerce_webhook_process_delivery', static function($hook,$id) use (&$r) {
        nq_check($hook->get_topic()===NQ_TOPIC && $hook->get_delivery_url()===NQ_URL);
        $r['eligible'][]=$id;
    }, 11, 2);
    add_action('action_scheduler_execution_ignored', static function($id) use (&$r) {
        $r['ignored'][]=$id;
    });
    $r['start_ms']=nq_ms();
    $start=hrtime(true);
    if (in_array($op,['worker','duplicate','fail'],true)) {
        foreach ($r['before'] as $job) {
            foreach ($keys as $key) {
                if (nq_product($key)->get_id()!==$job['product']) continue;
                nq_run($job['id'],$job['due'],$r);
                if ($op==='duplicate') nq_run($job['id'],$job['due'],$r);
            }
        }
    } elseif (in_array($op,['start','end'],true)) {
        foreach ($keys as $key) {
            [$job,$due]=ow_sale_job(nq_product($key)->get_id(),$op);
            nq_run((int)$job,$due,$r);
        }
    } else {
        wp_set_current_user(get_user_by('login','local-operator')->ID);
        nq_check(current_user_can('manage_woocommerce'));
        if ($op==='seed') $r['products']=nq_seed();
        elseif ($op==='register') $r['registration']=nq_setup();
        else foreach ($keys as $key) nq_edit(nq_product($key),$op,$input);
    }
    $r['operation_us']=(int)((hrtime(true)-$start)/1000);
    $r['state']=array_map('nq_data',$keys);
    $r['shutdown_ms']=nq_ms();
    // Observe after WooCommerce's real priority-10 shutdown callback, before process exit.
    add_action('shutdown', static function() use (&$r) {
        $r['pending']=nq_pending();
        $r['sale_jobs']=nq_edges();
        $r['finished_ms']=nq_ms();
        $r['orders']=count(wc_get_orders(['limit'=>1,'return'=>'ids']));
        ow_reply($r);
    }, PHP_INT_MAX);
    exit(0);
}
