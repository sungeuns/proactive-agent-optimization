<?php
// Disposable single-item store. No HTTP, webhook, order, or background worker.
if (PHP_SAPI!=='cli' || $role!=='peak_hooks' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type()!=='local' || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
require_once __DIR__.'/woo/fixture.php';
require_once __DIR__.'/woo/hooks.php';
$p=wc_get_product(10);
$manager=get_user_by('login','lead-manager');
if (!$manager || !user_can($manager,'manage_woocommerce') || !$p || !$p->is_type('simple')
    || $p->get_sku('edit')!=='LOC01') exit(1);
$ids=get_option('ow_methods');
$free='woocommerce_free_shipping_'.$ids['free_shipping'].'_settings';
$flat='woocommerce_flat_rate_'.$ids['flat_rate'].'_settings';
$view=static function() use ($free,$flat) {
    return [(int)get_post_meta(10,'_price',true), get_post_meta(10,'_stock_status',true),
        (int)get_option($flat)['cost'], (int)get_option($free)['min_amount']];
};
$events=[];
$track=static function(string $name) use (&$events,$view) {
    $events[]=[$name,$view()];
};
foreach (['woocommerce_before_product_object_save','woocommerce_after_product_object_save',
          'woocommerce_update_product','save_post_product','woocommerce_product_set_stock_status',
          'wc_product_end_scheduled_sale'] as $name) {
    add_action($name,static function($arg) use ($name,$track) {
        if ((int)($arg instanceof WC_Product ? $arg->get_id() : $arg)===10) $track($name);
    },20);
}
add_action('updated_option',static function($key) use ($track,$free,$flat) {
    if ($key===$free || $key===$flat) $track('updated_option/'.($key===$free?'free':'flat'));
},20);
add_action('updated_post_meta',static function($mid,$pid,$key) use ($track) {
    if ((int)$pid===10 && in_array($key,['_regular_price','_sale_price','_price','_stock_status'],true)) {
        $track('updated_post_meta/'.$key);
    }
},20,3);
if ($input['op']==='read') {
    ow_reply(['meta'=>$view(),'view'=>(int)$p->get_price(),'edit'=>(int)$p->get_price('edit'),
        'stock'=>$p->is_in_stock(),'sale'=>$p->is_on_sale(),
        'end'=>$p->get_date_on_sale_to('edit')?->getTimestamp(),'events'=>$events]);
}

// Only eligibility is observed. Detach the real queue and never set a delivery URL.
$topic=new WC_Webhook();
$topic->set_topic('product.updated');
$topic->set_status('active');
$mapping=$topic->get_hooks();
if (!$mapping || $topic->get_id() || $topic->get_delivery_url()
    || !remove_action('woocommerce_webhook_process_delivery','wc_webhook_process_delivery',10)
    || has_action('woocommerce_webhook_process_delivery')) exit(1);
foreach ($mapping as $hook) add_action($hook,[$topic,'process']);
$eligible=[];
add_action('woocommerce_webhook_process_delivery',static function($object,$arg) use ($topic,&$eligible,$view) {
    if ($object!==$topic || (int)$arg!==10) exit(1);
    $eligible[]=$view();
},10,2);
$before=$view();
$op=$input['op'];
$job=null;
if (!in_array($op,['elapsed','expire','baseline'],true)) wp_set_current_user($manager->ID);
switch ($op) {
case 'baseline': break;
case 'free': ow_terms(['cost'=>3000,'threshold'=>100000]); break;
case 'paid': ow_terms(['cost'=>3000,'threshold'=>120000]); break;
case 'zero': ow_terms(['cost'=>0,'threshold'=>120000]); break;
case 'drop': $p->set_regular_price('97000'); $p->save(); break;
case 'restore': $p->set_regular_price('100000'); $p->save(); break;
case 'compound':
    $p->set_regular_price('97000'); $p->save();
    ow_terms(['cost'=>4000,'threshold'=>120000]); break;
case 'unchanged': $p->save(); break;
case 'out': $p->set_stock_status('outofstock'); $p->save(); break;
case 'back': $p->set_stock_status('instock'); $p->save(); break;
case 'sale':
    $end=time()+7;
    $p->set_sale_price('96000');
    $p->set_date_on_sale_to($end);
    $p->save();
    [, $due]=ow_sale_job(10,'end');
    if ($due!==$end || $due<=time()) exit(1);
    $job=['due'=>$due,'now'=>time(),'status'=>'pending'];
    break;
case 'elapsed':
case 'expire':
    [$id,$due]=ow_sale_job(10,'end');
    if ($due>=time()) exit(1);
    if ($op==='expire') ActionScheduler::runner()->process_action($id,'Peak lab');
    $job=['due'=>$due,'now'=>time(),'status'=>ActionScheduler::store()->get_status($id)];
    break;
default: exit(1);
}
$after=$view();
if (!empty($GLOBALS['wc_queued_webhooks']) || did_action('woocommerce_webhook_delivery')
    || as_has_scheduled_action('woocommerce_deliver_webhook_async')) exit(1);
ow_reply(compact('op','before','events','after','job','mapping','eligible'));
