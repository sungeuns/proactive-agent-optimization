<?php
// One disposable shop and synthetic product only.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
if (PHP_SAPI!=='cli' || $role!=='shift_store' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || get_current_user_id() || wp_get_environment_type()!=='local'
    || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/patch.php';
offerwatch_patch_guard();
$actor=get_user_by('login','lead-manager');
if (!$actor || !user_can($actor,'manage_woocommerce') || !user_can($actor,'edit_post',11)) exit(1);
wp_set_current_user($actor->ID);
$mode=$input['mode'];
$start=$input['start'];
if (!is_int($start) || $start<time()+20 || $start>time()+7200 || !is_string($mode)) exit(1);
$file=OFFERWATCH_SHIFT_DIR.'/11.json';
$mapped=0;
$calls=0;
add_filter('pre_http_request',static function($pre) use (&$calls){$calls++;return $pre;},1);
add_filter('woocommerce_gla_product_attribute_values',static function($attrs)use(&$mapped){$mapped++; return $attrs;},1);

function offerwatch_shift_sample(int $time,string $label, bool $touch=true):array {
    global $file,$mapped;
    $r=wc_get_product(11);
    if (!$r || !$r->is_type('simple')) exit(1);
    $r->set_status('publish');
    $r->set_catalog_visibility('visible');
    $r->set_sku('sku'===$label?'LEAD-OTHER':'LEAD-B');
    $r->set_global_unique_id('gtin'===$label?'2000000000015':'');
    $r->set_stock_status('stock'===$label?'outofstock':'instock');
    $r->set_regular_price('111000');
    $r->set_sale_price($label==='cancel'?'':'97500');
    $r->set_date_on_sale_from($label==='cancel'?null:$time);
    $r->set_date_on_sale_to(in_array($label,['cancel','open'],true)?null:$time+120);
    if ('hidden'===$label) $r->set_catalog_visibility('hidden');
    if ('draft'===$label) $r->set_status('draft');
    $before=$mapped;
    $began=(int)floor(microtime(true)*1000);
    $t=hrtime(true);
    if ($touch) {
        $r->save();
    } elseif ('password'===$label) {
        wp_update_post(['ID'=>11,'post_password'=>'lab-only']);
    } elseif ('trash'===$label) {
        wp_trash_post(11);
    } elseif ('delete'===$label) {
        wp_delete_post(11,true);
    } elseif ('unlisted'===$label) {
        $other=wc_get_product(10);
        $other->set_date_on_sale_from($time);
        $other->set_date_on_sale_to($time+120);
        $other->set_sale_price('97500');
        $other->save();
    } else exit(1);
    $elapsed=hrtime(true)-$t;
    $ended=(int)floor(microtime(true)*1000);
    clearstatcache(true,$file);
    $body=file_get_contents($file);
    return ['label'=>$label,'start'=>$time,'mapper'=>$mapped-$before,'began'=>$began,'ended'=>$ended,
        'elapsed_ns'=>$elapsed,'mode'=>fileperms($file)&07777,'bytes'=>strlen($body),
        'record'=>json_decode($body,true,16,JSON_THROW_ON_ERROR)];
}

if ($mode==='paths') { require __DIR__.'/shift_paths.php'; exit(1); }
$rows=[];
if ($mode==='timing') {
    $action='woocommerce_after_product_object_save';
    $targets=[];
    foreach ($GLOBALS['wp_filter'][$action]->callbacks[100] as $fn) {
        $handler=$fn['function'];
        if (!($handler instanceof Closure)) continue;
        if (basename((new ReflectionFunction($handler))->getFileName())==='offerwatch-shift.php') $targets[]=$handler;
    }
    if (count($targets)!==1) exit(1);
    $fn=$targets[0];
    for ($i=0;$i<42;$i++) {
        foreach (($i%2)?['off','on']:['on','off'] as $key) {
            if ($key==='off' && !remove_action($action,$fn,100)) exit(1);
            $rows[]=offerwatch_shift_sample($start+count($rows),$key);
            if ($key==='off') add_action($action,$fn,100);
        }
    }
} elseif ($mode==='batch') {
    foreach (['restore','gtin','sku','draft','hidden','stock','open','cancel','unlisted','password','trash'] as $key) {
        if ($key!=='restore') $rows[]=offerwatch_shift_sample($start++,'restore');
        $touch=!in_array($key,['password','trash','unlisted'],true);
        $rows[]=offerwatch_shift_sample($start++,$key,$touch);
        if ($key==='password') wp_update_post(['ID'=>11,'post_password'=>'']);
        if ($key==='trash') wp_untrash_post(11);
    }
} elseif ($mode==='mapper') {
    foreach (['identity','link','both','price','amount','currency','gtins','group','embargo','end','start','availability','failure'] as $key) {
        $rows[]=offerwatch_shift_sample($start++,'restore');
        $identity=static fn($old)=>in_array($key,['identity','both'],true)?'gla_10':$old;
        $callback=static function($attrs)use($key,$start) {
            $override=match ($key) {
                'link','both'=>['link'=>wc_get_product(10)->get_permalink()],
                'price'=>['price'=>['amountMicros'=>'150000000000','currencyCode'=>'KRW']],
                'amount'=>['salePrice'=>['amountMicros'=>'97500000001','currencyCode'=>'KRW']],
                'currency'=>['salePrice'=>['amountMicros'=>'97500000000','currencyCode'=>'USD']],
                'gtins'=>['gtins'=>['2000000000022']],
                'group'=>['itemGroupId'=>'999'],
                'embargo'=>['disclosureDate'=>gmdate('Y-m-d\TH:i:s\Z',$start-1)],
                'start','end'=>['salePriceEffectiveDate'=>[
                    'startTime'=>gmdate('Y-m-d\TH:i:s\Z',$start+(int)($key==='start')),
                    'endTime'=>gmdate('Y-m-d\TH:i:s\Z',$start+120+(int)($key==='end'))]],
                'availability'=>['availability'=>'out_of_stock'],
                'failure'=>throw new RuntimeException('Synthetic unavailable mapping'),
                default=>[],
            };
            return $override+$attrs;
        };
        add_filter('woocommerce_gla_get_google_product_offer_id',$identity);
        add_filter('woocommerce_gla_product_attribute_values',$callback);
        $rows[]=offerwatch_shift_sample($start,$key);
        $start++;
        remove_filter('woocommerce_gla_product_attribute_values',$callback);
        remove_filter('woocommerce_gla_get_google_product_offer_id',$identity);
    }
} elseif ($mode==='burst') {
    $wait=0.03+ceil(microtime(true))-microtime(true);
    if ($wait>0) usleep((int)($wait*1000000));
    foreach ([0,0,40,10,0,0,3] as $offset) {
        $rows[]=offerwatch_shift_sample($start+$offset,'burst');
    }
} elseif (in_array($mode,['guest','missing','site','origin','delete','restore'],true)) {
    if ($mode==='guest') wp_set_current_user(0);
    if ($mode==='missing' && class_exists(WCProductInputAdapter::class)) exit(1);
    if ($mode==='site') update_option('woocommerce_coming_soon','yes');
    if ($mode==='origin') add_filter('home_url',static fn($value)=>str_replace('offerwatch.invalid','unexpected.invalid',$value));
    $rows[]=offerwatch_shift_sample($start,$mode,$mode!=='delete');
} else exit(1);
ow_reply(compact('mode','rows','calls','mapped'));
