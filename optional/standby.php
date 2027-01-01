<?php
// Synthetic store only. No sockets, browser traffic, orders or customer identifiers.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !isset($ids, $edited, $role) ||
    $role !== 'rung_edit' || !function_exists('patrol_cart')) exit(1);
offerwatch_patch_guard();
require_once dirname(__DIR__).'/tools/standby.php';
require_once dirname(__DIR__).'/tools/switch.php';

function standby_reset(): void {
    offerwatch_meter_check(function_exists('wp_cache_flush_runtime') && function_exists('wp_cache_supports')
        && !wp_using_ext_object_cache() && wp_cache_supports('flush_runtime')
        && wp_cache_flush_runtime());
}
function standby_emit(array $data): void {
    $line = json_encode($data, JSON_THROW_ON_ERROR)."\n";
    offerwatch_meter_check(fwrite(STDOUT, $line) === strlen($line) && fflush(STDOUT));
}

$now = static fn() => (int)floor(microtime(true)*1000);
$marker = getcwd().'/standby-edition';
$current = static fn() => file_get_contents($marker);
$edition = $current();
offerwatch_meter_check(is_string($edition) && preg_match('/^e[0-9]+$/D', $edition));
$seen = [];
add_action('woocommerce_add_to_cart', static function() use (&$seen) {
    $guest = WC()->session->get_customer_id();
    offerwatch_meter_check(!get_current_user_id() && $guest && !isset($seen[$guest]));
    $seen[$guest] = true;
}, PHP_INT_MAX, 0);
$serve = offerwatch_standby(array_keys($ids), $edition, $edited + 3000, $now, $current,
    static function (string $sku) use ($ids): array {
        standby_reset();
        return patrol_cart([$sku=>$ids[$sku]], '63122');
    });
standby_reset();
$raw = offerwatch_switch_read(array_values($ids));
offerwatch_meter_check($current() === $edition);
standby_emit([$edited, $now(), $raw]);
for ($i = 0; $i < 8; $i++) {
    $seconds = ($edited+3000-$now())/1000;
    $r = [STDIN];
    $w = $e = null;
    if ($seconds <= 0 || stream_select($r, $w, $e, 0, (int)($seconds*1000000)) !== 1) break;
    $line = fgets(STDIN, 100);
    if ($line === false) break;
    offerwatch_meter_check(preg_match('/^(e[0-9]+) (X3[4-9]|X4[01])\n$/D', $line, $m) === 1);
    standby_emit(['result'=>$serve($m[1],$m[2])]);
}
ow_reply(['guests'=>count($seen),'closed'=>$now()]);
