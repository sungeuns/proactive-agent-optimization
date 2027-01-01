<?php
// No product changes here. Test the zone in a known, disposable CLI fixture.
if (PHP_SAPI !== 'cli' || $role !== 'parcel_rank' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' ||
    get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__ . '/woo/patch.php';
offerwatch_patch_guard();
$cfg = get_option('rank_fixture');
if (!$cfg || $cfg['ids'] !== [10,11,12] || $input['op']!=='postage') exit(1);
$change = $input['terms'];
if (!is_array($change) || count($change)!==4) exit(1);
foreach ($change as $n) if (!is_int($n) || $n < 0 || $n > 125000) exit(1);
[$a,$b,$c,$minimum]=$change;
$keys=['woocommerce_flat_rate_'.$cfg['flat'].'_settings','woocommerce_free_shipping_'.$cfg['free'].'_settings'];
$paid=get_option($keys[0]);
$free=get_option($keys[1]);
if ($paid['type']!=='class' || $paid['cost']!=='0' || $free['requires']!=='min_amount') exit(1);
$paid['class_cost_'.$cfg['classes'][0]]=(string)$a;
$paid['class_cost_'.$cfg['classes'][1]]=(string)$b;
$paid['no_class_cost']=(string)$c;
$free['min_amount']=(string)$minimum;
$updates=[update_option($keys[0],$paid),update_option($keys[1],$free)];
WC_Cache_Helper::get_transient_version('shipping',true);
ow_reply($updates);
