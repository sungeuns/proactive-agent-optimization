<?php
// Synthetic postcode fixtures. Called only by the private CLI bootstrap.
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || get_option('woocommerce_shipping_hide_rates_when_free') !== 'yes'
    || wc_get_product_id_by_sku('UTC') !== $input['id']
    || (int)wc_get_product($input['id'])->get_price() !== 110000
    || !in_array($input['scenario'], ['base', 'remote', 'blockDE', 'blockAB', 'lower'], true)) {
    throw new RuntimeException('Unexpected lab');
}
$mode = $input['scenario'];
$first = $mode === 'base';
$rules = ow_terms(['cost'=>6000, 'threshold'=>100000, 'before_coupon'=>false]);
$local = WC_Shipping_Zones::get_zone_by('instance_id',get_option('ow_methods')['flat_rate']);
if ($first) {
    if (count(WC_Shipping_Zones::get_zones()) !== 1) throw new RuntimeException('Use a fresh site');
    $local->add_location('04524', 'postcode');
    $local->save();
    $other = new WC_Shipping_Zone();
    $other->set_zone_name('Synthetic remote');
    $other->add_location('KR','country');
    $other->add_location('63122','postcode');
    $other->save();
    foreach (['free_shipping','flat_rate'] as $kind) {
        if (!$other->add_shipping_method($kind)) throw new RuntimeException('Missing method');
    }
    update_option('ow_splitfare_remote', $other->get_id());
} else {
    $other = new WC_Shipping_Zone((int)get_option('ow_splitfare_remote'));
}
$minimum = $mode === 'lower' ? 94000 : 100000;
$methods = $other->get_shipping_methods(true);
if (!$other->get_id() || count($methods)!==2) throw new RuntimeException('Invalid shipping methods');
foreach ($methods as $method) {
    $settings = $method->id === 'flat_rate'
        ? ['title'=>'Paid','cost'=>'12000','tax_status'=>'none','type'=>'order']
        : ['title'=>'Free','requires'=>'min_amount','min_amount'=>(string)$minimum,'ignore_discounts'=>'no'];
    update_option($method->get_instance_option_key(), $settings);
}
WC_Cache_Helper::get_transient_version('shipping',true);
foreach ([['04524',$local], ['63122',$other]] as [$pc,$expected]) {
    $zone = WC_Shipping_Zones::get_zone_matching_package([
        'destination'=>['country'=>'KR','state'=>'','postcode'=>$pc],
    ]);
    if (!$zone->get_id() || $zone->get_id()!==$expected->get_id()) {
        throw new RuntimeException('Unexpected postcode match');
    }
}

$blocked = ['blockDE'=>['D','E'],'blockAB'=>['A','B']][$mode] ?? [];
$start = time();
$offers = [];
foreach (['A'=>18000,'B'=>17000,'C'=>16000,'D'=>10000,'E'=>9000,'F'=>8000] as $id=>$amount) {
    $code = 'sf-'.strtolower($id);
    $c = $first ? new WC_Coupon() : new WC_Coupon($code);
    if (!$first && !$c->get_id()) throw new RuntimeException('Missing lab coupon');
    $c->set_code($code);
    $c->set_discount_type('fixed_cart');
    $c->set_individual_use(true);
    $c->set_amount($amount);
    // WC 11.4.1 rejects when time() > stored seconds. Model [start,start+6).
    $c->set_date_expires($start+5);
    $c->set_email_restrictions(in_array($id,$blocked,true) ? ['test@example.invalid'] : []);
    $c->save();
    $saved = new WC_Coupon($c->get_id());
    if (!$saved->get_individual_use() || !$saved->get_date_expires()
        || $saved->get_discount_type()!=='fixed_cart'
        || (bool)$saved->get_email_restrictions()!==in_array($id,$blocked,true)) {
        throw new RuntimeException('Unconfirmed fixture');
    }
    $offers[] = ['id'=>$id,'start'=>$start,'end'=>$saved->get_date_expires()->getTimestamp()+1,
        'amount'=>(string)$saved->get_amount()];
}
ow_reply(['offers'=>$offers,'rules'=>$rules,'registered'=>$start]);
