<?php
// Read-only fixture for a local WooCommerce copy. No web route or persistent settings.
defined('ABSPATH') || exit;

function ow_outbid_mark($offer, $product) {
    if (PHP_SAPI!=='cli' || wp_get_environment_type()!=='local' ||
        !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL ||
        WC_VERSION!=='11.4.1' || get_current_user_id() ||
        get_option('active_plugins')!==['woocommerce/woocommerce.php'] ||
        !is_array($offer) || ($offer['@type']??null)!=='Offer' ||
        ($offer['priceCurrency']??null)!=='KRW' || wc_tax_enabled() ||
        !$product->is_type('simple') || !$product->needs_shipping() ||
        $product->get_shipping_class_id() || !is_array($offer['shippingDetails']??null)) return $offer;

    $zip='04524';
    $dest=[['@type'=>'DefinedRegion','addressCountry'=>'KR','postalCode'=>[$zip]]];
    $keys=[];
    foreach ($offer['shippingDetails'] as $n=>$item) {
        if (($item['shippingDestination']??null)===$dest) $keys[]=$n;
    }
    if (count($keys)!==1) return $offer;
    $n=$keys[0];
    $slot=$offer['shippingDetails'][$n];
    if (($slot['@type']??null)!=='OfferShippingDetails' || array_key_exists('shippingRate',$slot)) return $offer;
    // Only an exact two-location zone with one simple flat rate is in scope.
    $zone=WC_Shipping_Zones::get_zone_matching_package(['destination'=>[
        'country'=>'KR','postcode'=>$zip,'state'=>'','city'=>'','address'=>'','address_2'=>''
    ]]);
    $locations=[];
    foreach ($zone->get_zone_locations() as $location) $locations[]=$location->type.':'.$location->code;
    sort($locations);
    if ($locations!==['country:KR','postcode:'.$zip]) return $offer;
    $methods=array_values($zone->get_shipping_methods(true));
    if (count($methods)!==1 || get_class($methods[0])!=='WC_Shipping_Flat_Rate') return $offer;
    $m=$methods[0];
    $cost=$m->get_option('cost');
    if (!is_string($cost) || !preg_match('/^(?:0|[1-9][0-9]{0,7})$/D',$cost) ||
        $m->get_option('no_class_cost','')!=='' || $m->get_option('tax_status')!=='none') return $offer;
    $offer['shippingDetails'][$n]['shippingRate']=[
        '@type'=>'MonetaryAmount','currency'=>'KRW','value'=>(int)$cost
    ];
    return $offer;
}
