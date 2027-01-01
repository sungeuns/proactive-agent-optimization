<?php
// Isolated CLI fixture only. No Google account or remote sync.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\WCCouponAdapter;

if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || WP_HOME!=='http://offerwatch.invalid' || wp_get_environment_type()!=='local' ||
    !getenv('OW_LAB') || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock') exit(2);

function fb_need($ok) {
    if (!$ok) throw new RuntimeException('FeedBridge fixture mismatch');
}
$fixture=__DIR__.'/catch_renew_quotepulse_plugin.php';
if (in_array($role,['seed','configure','write'],true)) {require $fixture; return;}
fb_need(!get_current_user_id() && wp_timezone_string()==='Asia/Seoul' && WDR_VERSION==='2.6.18');
fb_need((int)get_option('gmt_offset')===9 && get_woocommerce_currency()==='KRW');
$primary=wc_get_product_id_by_sku('OW-Q');
fb_need($primary>0);
if ($role==='schedule') {
    [$start,$end]=$params;
    $form=new \Wdr\App\Helpers\RuleForm();
    $form->title='QuotePulse local';
    $form->enabled=1;
    $form->discount_type='wdr_bulk_discount';
    $form->edit_rule=(int)get_option('quotepulse_lab_id');
    $form->setFilter('products','in_list',[$primary]);
    $form->setCumulativeOption('product');
    $form->setBulkRange(2,2,10,'percentage','');
    $form->date_from=gmdate('Y-m-d H:i:s',$start+32400);
    $form->date_to=gmdate('Y-m-d H:i:s',$end+32400);
    $id=(new \Wdr\App\Helpers\Rule())->save($form->getForm());
    fb_need((int)$id===(int)get_option('quotepulse_lab_id'));
    echo 'true';
    return;
}
if ($role==='native') {
    $p=wc_get_product($primary);
    $p->set_sale_price($params ? '86400' : '');
    $p->set_date_on_sale_from($params[0]??null);
    $p->set_date_on_sale_to($params[1]??null);
    fb_need($p->save()===$primary);
    echo 'true';
    return;
}
if ($role==='coupon') {
    $c=new WC_Coupon();
    $c->set_code('fixture-only');
    $c->set_discount_type('percent');
    $c->set_amount(10);
    $c->set_product_ids([$primary]);
    $c->set_date_created(strtotime('2026-12-01T00:00:00Z'));
    $c->set_date_expires($params);
    $c->set_status('publish');
    fb_need($c->save()>0);
    echo 'true';
    return;
}
fb_need($role==='read');
require_once getenv('OW_LAB').'/google-listings-and-ads/vendor/autoload.php';
$adapter=static function(){
    $out=[];
    foreach (['OW-Q','OW-S'] as $sku) {
        $p=wc_get_product(wc_get_product_id_by_sku($sku));
        fb_need($p && $p->get_sku()===$sku && $p->is_type('simple'));
        $input=(new WCProductInputAdapter($p,'KR'))->get_product_input()->to_array();
        fb_need($input['offerId']==='gla_'.$p->get_id());
        $out[$sku]=['input'=>$input,'native'=>[
          'price'=>(int)$p->get_price('edit'),'sale'=>$p->get_sale_price('edit'),
          'from'=>$p->get_date_on_sale_from('edit')?->getTimestamp(),
          'to'=>$p->get_date_on_sale_to('edit')?->getTimestamp()
        ]];
    }
    return $out;
};
$first=$adapter();
ob_start();
require $fixture;
$guest=json_decode(ob_get_clean(),true,32,JSON_THROW_ON_ERROR);
fb_need(!get_current_user_id());
$second=$adapter();
fb_need($first===$second);
global $wpdb;
$ruleId=(int)get_option('quotepulse_lab_id');
$dates=$wpdb->get_row($wpdb->prepare(
    "SELECT enabled,date_from,date_to FROM {$wpdb->prefix}wdr_rules WHERE id=%d",$ruleId),ARRAY_N);
fb_need((bool)$dates);
$rule=array_map(static fn($x)=>$x===null ? null : (int)$x,$dates);
// Only the local installation's synthetic manager can list coupons.
$fields=['id','discount_type','amount','product_ids'];
$req=new WP_REST_Request('GET','/wc/v3/coupons');
$req->set_query_params(['status'=>'publish','_fields'=>implode(',',$fields),'per_page'=>100]);
wp_set_current_user(1);
try {
    fb_need(current_user_can('manage_woocommerce'));
    $res=rest_filter_response_fields(rest_do_request($req),rest_get_server(),$req);
    fb_need($res->get_status()===200);
    $coupons=[];
    foreach ($res->get_data() as $item) {
        $known=array_intersect_key((array)$item,array_flip($fields));
        $coupon=new WC_Coupon($known['id']);
        fb_need($coupon->get_code()==='fixture-only');
        $promo=(new WCCouponAdapter(['wc_coupon'=>$coupon,'targetCountry'=>'KR']))->get_promotion();
        $coupons[]=['native'=>$known,'attributes'=>array_intersect_key($promo['attributes'],
            array_flip(['couponValueType','percentOff','itemIdInclusion','productApplicability']))];
    }
    fb_need(count($coupons)===(int)wp_count_posts('shop_coupon')->publish);
} finally {wp_set_current_user(0);}
fb_need(!get_current_user_id() && !wc_get_orders(['limit'=>1,'return'=>'ids']));
echo json_encode(['products'=>$first,'sameAfterCart'=>true,'coupons'=>$coupons,'rule'=>$rule,
    'guest'=>$guest,'versions'=>[get_bloginfo('version'),WC_VERSION,WDR_VERSION,PHP_VERSION]], JSON_THROW_ON_ERROR);
