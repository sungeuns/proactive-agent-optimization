<?php
// Deterministic, reversible changes to the disposable BOARD catalog.
if (PHP_SAPI!=='cli' || $role!=='pulse_sql' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id()) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
// Separate experimental arm. Warm only posts in the private test fixture,
// immediately before the existing Pulse callback. No plugin file is edited.
if (($input['prime'] ?? false)===true) {
    add_action('shutdown',static function() {
        if (false===has_action('shutdown','OfferWatch\\Pulse\\write')) exit(1);
        _prime_post_caches(array_keys(OFFERWATCH_DELIVERY['items']),false,false);
    },PHP_INT_MAX-1);
}
$n=$input['width'];
$forward=$input['forward'];
if (!is_bool($forward) || !in_array($n,[0,1,5,20,100],true)) exit(1);
if (!$n) ow_reply(ow_terms(['threshold'=>100000,'cost'=>$forward?3000:4000]));
foreach (range(1,$n) as $i) {
    $p=wc_get_product($i+9);
    $offset=111000+$i;
    if (!$p || !$p->is_type('simple') || $p->get_sku()!==sprintf('BOARD-%03d',$i)
        || $p->get_regular_price()!==(string)($offset-($forward?0:1))) exit(1);
    $p->set_regular_price((string)($offset-($forward?1:0)));
    $p->save();
}
ow_reply(['saves'=>$n]);
