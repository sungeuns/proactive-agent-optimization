<?php
/** Only the local, verified archive is loaded. Never register the plugin or connect a merchant. */
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\CouponSyncer;
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\WCCouponAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

use Automattic\WooCommerce\GoogleListingsAndAds\Google\GoogleHelper;
use Automattic\WooCommerce\GoogleListingsAndAds\Proxies\WC as WCProxy;

require_once __DIR__.'/patch.php';
offerwatch_patch_guard();

function pr_test($ok) {
    if (!$ok) throw new RuntimeException('Unexpected synthetic promotion setting');
}

function pr_run($op) {
    pr_test(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0);
    add_filter('pre_http_request',static function() {
        throw new RuntimeException('No remote requests in the isolated mapper');
    });
    require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
    $coupon=new WC_Coupon($op==='base'?'save10':(int)get_option('pr_known'));
    $id=$coupon->get_id();
    $lamp=wc_get_product_id_by_sku('LAMP');
    $other=wc_get_product_id_by_sku('OTHER');
    pr_test($id>0 && $lamp>0 && $other>0);
    $methods=get_option('ow_methods');
    $method='woocommerce_free_shipping_'.$methods['free_shipping'].'_settings';
    $free=get_option($method);
    if ($op==='base') {
        update_option('pr_known',$id);
        update_option('pr_product',$lamp);
        $free['requires']='either';
        update_option($method,$free);
        WC_Cache_Helper::get_transient_version('shipping',true);
    }
    if ($op==='rule_changed' || $op==='rule_restored') {
        $free['requires']=$op==='rule_changed'?'min_amount':'either';
        update_option($method,$free);
        WC_Cache_Helper::get_transient_version('shipping',true);
    }
    pr_test($free['ignore_discounts']==='no');
    $country='KR';
    $coupon->set_status('publish');
    $coupon->set_date_created(strtotime('2026-12-01T10:02:03Z'));
    $coupon->set_date_expires(strtotime('2030-01-02T10:02:03Z'));
    $coupon->set_discount_type('fixed_cart');
    $coupon->set_amount(15000);
    $coupon->set_maximum_amount(0);
    $coupon->set_minimum_amount(100000);
    $coupon->set_product_ids([$lamp]);
    $coupon->set_excluded_product_ids([]);
    $coupon->set_email_restrictions([]);
    $coupon->set_free_shipping(false);
    $coupon->set_individual_use(true);
    $coupon->set_usage_limit(0);
    $coupon->set_usage_count(0);
    $coupon->set_usage_limit_per_user(0);
    $coupon->set_limit_usage_to_x_items(0);
    $coupon->set_exclude_sale_items(false);
    switch ($op) {
        case 'base': break;
        case 'fraction_cross': $coupon->set_discount_type('percent'); $coupon->set_amount('22.5'); break;
        case 'whole_cross': $coupon->set_discount_type('percent'); $coupon->set_amount(23); break;
        case 'max_cross': $coupon->set_maximum_amount(150000); break;
        case 'rule_changed': case 'rule_restored':
        case 'free': $coupon->set_free_shipping(true); break;
        case 'edited': $coupon->set_amount(25000); break;
        case 'minimum': $coupon->set_minimum_amount(110001); break;
        case 'maximum': $coupon->set_maximum_amount(109999); break;
        case 'no_min': $coupon->set_minimum_amount(0); break;
        case 'all': $coupon->set_product_ids([]); break;
        case 'other': $coupon->set_product_ids([$other]); break;
        case 'excluded': $coupon->set_product_ids([]); $coupon->set_excluded_product_ids([$lamp]); break;
        case 'mixed': $coupon->set_excluded_product_ids([$other]); break;
        case 'fixed_product': $coupon->set_discount_type('fixed_product'); break;
        case 'qty_limit': $coupon->set_discount_type('fixed_product'); $coupon->set_limit_usage_to_x_items(1); break;
        case 'percent': $coupon->set_discount_type('percent'); $coupon->set_amount(25); break;
        case 'fraction': $coupon->set_discount_type('percent'); $coupon->set_amount('12.5'); break;
        case 'nearest': $coupon->set_discount_type('percent'); $coupon->set_amount(13); break;
        case 'global_cap': $coupon->set_usage_limit(1); break;
        case 'spent': $coupon->set_usage_limit(1); $coupon->set_usage_count(1); break;
        case 'person': $coupon->set_usage_limit_per_user(1); break;
        case 'account': $coupon->set_email_restrictions(['lab@example.invalid']); break;
        case 'sale': $coupon->set_exclude_sale_items(true); break;
        case 'stackable': $coupon->set_individual_use(false); break;
        case 'unset': $coupon->set_date_expires(null); break;
        case 'derived': $coupon->set_date_expires(strtotime('2026-12-01T10:02:03Z +183 days')); break;
        case 'ended': $coupon->set_date_expires(strtotime('2026-11-01T10:02:03Z')); break;
        case 'one_second': $coupon->set_date_expires(strtotime('2026-12-01T10:02:04Z')); break;
        case 'deadline': $coupon->set_date_expires(strtotime('2030-01-02T10:02:04Z')); break;
        case 'withdrawn': break;
        case 'draft': $coupon->set_status('draft'); break;
        case 'republish': break;
        case 'us': $country='US'; break;
        case 'gb': $country='GB'; break;
        case 'sg': $country='SG'; break;
        default: throw new RuntimeException('Invalid case');
    }
    $coupon->save();
    $c=new WC_Coupon($id);
    $args=['wc_coupon'=>$c,'targetCountry'=>$country];
    $promo=(new WCCouponAdapter($args))->get_promotion();
    $offers=[];
    foreach ([$lamp,$other] as $product_id) {
        $p=wc_get_product($product_id);
        $input=(new WCProductInputAdapter($p,$country))->get_product_input()->to_array();
        $offers[$p->get_sku()]=array_intersect_key($input,array_flip(['offerId','contentLanguage','feedLabel']));
    }
    pr_test($c->get_code()==='save10' && $c->get_id()===(int)get_option('pr_known'));
    $stamp=static fn($date)=>$date?gmdate('Y-m-d\TH:i:s\Z',$date->getTimestamp()):null;
    $flat=get_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings');
    $product=wc_get_product($lamp);
    $original=[
        'price'=>(int)$product->get_price(),'shipping'=>(int)$flat['cost'],'threshold'=>(int)$free['min_amount'],
        'method'=>$free['requires'],'after_discount'=>$free['ignore_discounts']==='no',
        'approved'=>$op!=='withdrawn' && $lamp===(int)get_option('pr_product'),
        'published'=>$c->get_status()==='publish',
        'single_item'=>$c->get_product_ids()===[$lamp] && !$c->get_excluded_product_ids()
            && !$c->get_product_categories() && !$c->get_excluded_product_categories(),
        'kind'=>$c->get_discount_type(),'amount'=>(string)$c->get_amount(),
        'minimum'=>(int)$c->get_minimum_amount(),'maximum'=>(int)$c->get_maximum_amount(),
        'single_code'=>$c->get_individual_use(),'free'=>$c->get_free_shipping(),
        'usage_limit'=>(bool)$c->get_usage_limit(),'per_user'=>(bool)$c->get_usage_limit_per_user(),
        'quantity_limit'=>(bool)$c->get_limit_usage_to_x_items(),
        'created'=>$stamp($c->get_date_created()),'expires'=>$stamp($c->get_date_expires()),
    ];
    return ['promo'=>$promo,'offers'=>$offers,'support'=>CouponSyncer::is_coupon_supported($c),
            'country_supported'=>in_array($country,(new GoogleHelper(new WCProxy()))->get_mc_promotion_supported_countries(),true),
            'source'=>$original];
}
