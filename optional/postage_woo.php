<?php
// Isolate two mapping steps in the pinned plugin. No WordPress bootstrap.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;
use Automattic\WooCommerce\GoogleListingsAndAds\Shipping\ZoneMethodsParser;

if (PHP_SAPI !== 'cli' || defined('ABSPATH') || ini_get('allow_url_fopen')
    || !preg_match('~^/tmp/ow-postage-[A-Za-z0-9_-]+$~D', getcwd())) exit(1);
define('ABSPATH', getcwd() . '/');
foreach (['PluginHelper', 'Service', 'ShippingRate', 'ZoneMethodsParser', 'WCProductInputAdapter'] as $file) {
    require ABSPATH . $file . '.php';
}
function apply_filters($key, $value, ...$args) {
    return $key === 'woocommerce_gla_product_attribute_values' ? $GLOBALS['override'] : $value;
}
function get_option($key) { return 'cm'; }
function wc_get_dimension($length, $units) { return $length; }
function get_woocommerce_currency() { return 'KRW'; }
function wc_get_price_decimals() { return 0; }
function wc_get_price_decimal_separator() { return '.'; }
function wc_get_price_thousand_separator() { return ','; }

class WC_Product {
    function __construct(private bool $virtual, private string $label) {}
    function is_virtual() { return $this->virtual; }
    function get_shipping_class() { return $this->label; }
    function get_length() { return 0; }
    function get_width() { return 0; }
    function get_height() { return 0; }
    function get_weight() { return 0; }
}
class ShippingProbe extends WCProductInputAdapter {
    function __construct(bool $virtual, string $label, array $other = []) {
        $this->wc_product = new WC_Product($virtual, $label);
        $this->target_country = 'KR';
        $this->shipping_countries = $other;
        $this->map_shipping();
        $this->override_attributes();
    }
    function attributes() { return $this->attributes; }
}
class ClassesProbe {
    function get_shipping_classes() { return [(object)['slug'=>'boxed', 'term_id'=>1]]; }
}
class_alias(ClassesProbe::class,'Automattic\WooCommerce\GoogleListingsAndAds\Proxies\WC');
class WC_Shipping_Zone {
    function __construct(private array $methods) {}
    function get_shipping_methods($enabled) { return $this->methods; }
}
class MethodProbe {
    function __construct(public string $id, private array $settings) {}
    function get_option($key) { return $this->settings[$key] ?? ''; }
}
$override = [];
$items = [
    'physical'=>(new ShippingProbe(false, ''))->attributes(),
    'label'=>(new ShippingProbe(false, 'boxed'))->attributes(),
    'virtual'=>(new ShippingProbe(true, 'boxed', ['KR','JP']))->attributes(),
];
$override = [
    'shipping'=>[['country'=>'KR','price'=>['currencyCode'=>'KRW','amountMicros'=>'3000000000']]],
    'freeShippingThreshold'=>[['country'=>'KR','priceThreshold'=>['currencyCode'=>'KRW','amountMicros'=>'99500000000']]],
];
$items['custom'] = (new ShippingProbe(false, ''))->attributes();
$parser = new ZoneMethodsParser(new ClassesProbe());
$zones = [];
foreach (['999','1000','2500','3000','3000 * [qty]'] as $cost) {
    $methods['flat_' . $cost] = new MethodProbe('flat_rate', ['cost'=>$cost]);
}
$methods['class'] = new MethodProbe('flat_rate',['cost'=>'2500','class_cost_1'=>'1']);
foreach (['','min_amount','either','coupon','both'] as $kind) {
    $methods['free_' . $kind] = new MethodProbe('free_shipping',['requires'=>$kind,'min_amount'=>'99500']);
}
foreach ($methods as $id=>$method) {
    $rates = $parser->parse(new WC_Shipping_Zone([$method]));
    $zones[$id] = array_map(fn($r)=>[$r->get_rate(),$r->get_min_order_amount(),$r->get_applicable_classes()],$rates);
}
echo json_encode(['php'=>PHP_VERSION, 'items'=>$items, 'zones'=>$zones],JSON_THROW_ON_ERROR);
