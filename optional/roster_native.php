<?php
// The CLI is bound to a disposable synthetic shop. No remote calls or accounts.
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\CouponSyncer;
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\WCCouponAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Google\GoogleHelper;
use Automattic\WooCommerce\GoogleListingsAndAds\Proxies\WC as WCProxy;

require_once __DIR__.'/recheck_coupon.php';
offerwatch_patch_guard();
add_filter('pre_http_request',static function() {
    throw new RuntimeException('No remote calls');
});
require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';

function roster_require($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected synthetic campaign');
}

function roster_snapshot(): array {
    $id=(int)(get_option('roster_id') ?: wc_get_coupon_id_by_code('save10'));
    $c=new WC_Coupon($id);
    roster_require($id>0 && $c->get_code()==='save10' && get_woocommerce_currency()==='KRW');
    $raw=(new WCCouponAdapter(['wc_coupon'=>$c,'targetCountry'=>'KR']))->get_promotion();
    $a=$raw['attributes'];
    roster_require($raw['promotionId']==='gla_'.$id && $a['genericRedemptionCode']===$c->get_code());
    $allow=$a['itemIdInclusion']??[];
    $deny=$a['itemIdExclusion']??[];
    $offers=$mapped=$native=[];
    for ($i=1;$i<=12;$i++) {
        $sku=sprintf('L-BULK%03d',$i);
        $pid=wc_get_product_id_by_sku($sku);
        $p=wc_get_product($pid);
        roster_require($pid && $p->is_type('simple') && $p->get_status()==='publish'
            && $p->get_sku()===$sku && $p->is_in_stock());
        $input=(new WCProductInputAdapter($p,'KR'))->get_product_input()->to_array();
        $offer=$input['offerId'];
        roster_require($offer==='gla_'.$pid && $input['feedLabel']==='KR' && $input['contentLanguage']==='en');
        $offers[$sku]=array_intersect_key($input,array_flip(['offerId','feedLabel','contentLanguage']));
        $mapped[]=(!$allow || in_array($offer,$allow,true)) && !in_array($offer,$deny,true);
        $native[]=(!$c->get_product_ids() || in_array($pid,$c->get_product_ids(),true))
            && !in_array($pid,$c->get_excluded_product_ids(),true);
    }
    $outside=(bool)array_diff(array_merge($allow,$deny),array_column($offers,'offerId'));
    $stamp=static fn($date)=>$date?gmdate('Y-m-d\TH:i:s\Z',$date->getTimestamp()):null;
    $source=[
        'include'=>$outside?null:array_map('intval',$c->get_product_ids()),
        'exclude'=>$outside?null:array_map('intval',$c->get_excluded_product_ids()),
        'published'=>$c->get_status()==='publish','kind'=>$c->get_discount_type(),
        'amount'=>(string)$c->get_amount(),'free'=>$c->get_free_shipping(),
        'individual'=>$c->get_individual_use(),'limited'=>(bool)$c->get_usage_limit(),
        'spent'=>(bool)$c->get_usage_limit() && $c->get_usage_count()>=$c->get_usage_limit(),
        'perUser'=>(bool)$c->get_usage_limit_per_user(),'email'=>(bool)$c->get_email_restrictions(),
        'other'=>(bool)($c->get_product_categories() || $c->get_excluded_product_categories()
            || $c->get_exclude_sale_items() || $c->get_virtual() || $c->get_limit_usage_to_x_items()
            || $c->get_minimum_amount() || $c->get_maximum_amount()
            || get_post_meta($id,'product_brands',true) || get_post_meta($id,'exclude_product_brands',true)),
        'created'=>$stamp($c->get_date_created()),'expires'=>$stamp($c->get_date_expires()),
    ];
    $same=get_option('roster_reference')===$raw;
    if (get_option('roster_stage')==='both') {
        update_option('roster_reference',$raw);
        update_option('roster_id',$id);
        $same=true;
    }
    $known=get_option('roster_id');
    roster_require(!$known || (int)$known===$id);
    $raw['promotionId']='gla_16';
    $raw['attributes']['genericRedemptionCode']='EXAMPLE-ONLY';
    return [
        'support'=>CouponSyncer::is_coupon_supported($c),
        'country_supported'=>in_array('KR',(new GoogleHelper(new WCProxy()))->get_mc_promotion_supported_countries(),true),
        'offers'=>$offers,'promo'=>$outside?null:$raw,'source'=>$source,'same'=>$same,
        'outside'=>$outside,'native'=>$native,'mapped'=>$mapped,
    ];
}

function roster_change(string $stage): void {
    $id=(int)(get_option('roster_id') ?: wc_get_coupon_id_by_code('save10'));
    $c=new WC_Coupon($id);
    roster_require($id && $c->get_code()==='save10');
    $i=static fn($n)=>wc_get_product_id_by_sku(sprintf('L-BULK%03d',$n));
    $private=wc_get_product_id_by_sku('L-ASCII');
    roster_require($private && $i(6) && $i(7) && $i(12));
    [$include,$exclude]=match($stage) {
        'all'=>[[],[]],
        'last'=>[[$i(12)],[]],
        'deny'=>[[],[$i(6),$i(7)]],
        'mixed'=>[[$i(6),$i(12)],[$i(7)]],
        'overlap'=>[[$i(6),$i(12)],[$i(6)]],
        'plus'=>[[$i(12),$private],[]],
        'unlisted'=>[[$private],[]],
        'both','email','cap','spent','person','draft','expired','unset','withdrawn','restored'=>[[$i(6),$i(12)],[]],
        default=>throw new RuntimeException('Unknown roster stage'),
    };
    $c->set_status($stage==='draft'?'draft':'publish');
    $c->set_date_created(strtotime('2026-12-01T10:02:03Z'));
    $c->set_date_expires(match($stage){
        'expired'=>strtotime('2026-12-02T10:02:03Z'),
        'unset'=>null,
        default=>strtotime('2030-01-02T10:02:03Z'),
    });
    $c->set_discount_type('fixed_cart');
    $c->set_amount(10000);
    $c->set_individual_use(true);
    $c->set_product_ids($include);
    $c->set_excluded_product_ids($exclude);
    $c->set_email_restrictions($stage==='email'?['member@example.invalid']:[]);
    $c->set_usage_limit(in_array($stage,['cap','spent'],true)?1:0);
    $c->set_usage_count($stage==='spent'?1:0);
    $c->set_usage_limit_per_user($stage==='person'?1:0);
    roster_require($c->save()===$id);
    update_option('roster_stage',$stage);
}
