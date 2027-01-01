<?php
/** Only the fixed public codes approved in this offline exercise. */
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\CouponSyncer;
use Automattic\WooCommerce\GoogleListingsAndAds\Coupon\WCCouponAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

require_once __DIR__.'/perk_store.php';

function pm_snapshot($ids) {
    pk_check(WP_HTTP_BLOCK_EXTERNAL && get_current_user_id()===0 && count($ids)===12);
    add_filter('pre_http_request',static function() {
        throw new RuntimeException('No remote calls');
    });
    require_once getcwd().'/google-listings-and-ads/vendor/autoload.php';
    $lamp=wc_get_product_id_by_sku('LAMP');
    $product=wc_get_product($lamp);
    pk_check($product && $product->get_status()==='publish' && $product->is_in_stock());
    $input=(new WCProductInputAdapter($product,'KR'))->get_product_input()->to_array();
    pk_check($input['offerId']==='gla_'.$lamp && $input['feedLabel']==='KR'
        && $input['contentLanguage']==='en' && get_woocommerce_currency()==='KRW');
    $methods=get_option('ow_methods');
    $free=get_option('woocommerce_free_shipping_'.$methods['free_shipping'].'_settings');
    $flat=get_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings');
    pk_check($free['requires']==='either' && $free['ignore_discounts']==='no'
        && $free['min_amount']==='100000' && $flat['cost']==='15000');
    $rows=[];
    foreach ($ids as $i=>$id) {
        $c=new WC_Coupon($id);
        $code=sprintf("perk%02d",$i+1);
        pk_check($id===(int)get_option("ow_lab_".$code) && $c->get_code()===$code
            && $c->get_status()==='publish' && $c->get_product_ids()===[$lamp]
            && $c->get_individual_use() && !$c->get_email_restrictions()
            && !$c->get_usage_limit() && !$c->get_usage_limit_per_user() && !$c->get_limit_usage_to_x_items()
            && !$c->get_maximum_amount() && !$c->get_exclude_sale_items() && !$c->get_excluded_product_ids()
            && !$c->get_product_categories() && !$c->get_excluded_product_categories()
            && $c->get_discount_type()==='fixed_cart' && $c->get_date_expires()
            && $c->get_date_expires()->getTimestamp()>time() && CouponSyncer::is_coupon_supported($c));
        $p=(new WCCouponAdapter(['wc_coupon'=>$c,'targetCountry'=>'KR']))->get_promotion();
        // Compare native values before marking a snapshot eligible. Never use a title to infer terms.
        $a=$p['attributes'];
        pk_check((string)(int)$c->get_amount()===$c->get_amount() && !(float)$c->get_minimum_amount()
            && (int)$a['moneyOffAmount']['amountMicros']===(int)$c->get_amount()*1000000
            && !isset($a['minimumPurchaseAmount'])
            && strtotime($a['promotionEffectiveTimePeriod']['endTime'])===$c->get_date_expires()->getTimestamp());
        $rows[]=['promotion'=>$p,'free'=>$c->get_free_shipping(),'unrestricted'=>true];
    }
    return ['sku'=>$product->get_sku(),'item'=>$input['offerId'],'price'=>(int)$product->get_price(),
            'shipping'=>(int)$flat['cost'],'threshold'=>(int)$free['min_amount'],
            'rule'=>'after_discount_or_coupon','rows'=>$rows];
}
