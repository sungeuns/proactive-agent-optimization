<?php
// Copied only into the transient lab's mu-plugins directory after local installation.
use Automattic\WooCommerce\GoogleListingsAndAds\Product\WCProductInputAdapter;

if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || !defined('WP_HTTP_BLOCK_EXTERNAL')
    || !WP_HTTP_BLOCK_EXTERNAL || !defined('WP_HOME') || WP_HOME !== 'http://offerwatch.invalid'
    || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', getcwd())
    || getenv('OW_LAB') !== getcwd() || DB_HOST !== 'localhost:' . getcwd() . '/store.sock'
    || ABSPATH !== getcwd() . '/wordpress/' || __DIR__ !== ABSPATH . 'wp-content/mu-plugins'
    || is_file(ABSPATH . 'wp-config.php') || getenv('OW_OFFLINE_MAPPING') !== '1') {
    exit(1);
}

add_action('wp_loaded', static function () {
    if (!did_action('woocommerce_init') || !defined('WC_VERSION') || WC_VERSION !== '11.4.1'
        || get_bloginfo('version') !== '7.2' || get_current_user_id() !== 0) {
        throw new RuntimeException('Unexpected test installation');
    }
    $dir = getcwd();
    require_once $dir . '/google-listings-and-ads/vendor/autoload.php';
    $cases = json_decode(file_get_contents($dir . '/schedule.json'), true, 8, JSON_THROW_ON_ERROR);
    update_option('woocommerce_currency', 'KRW');
    $new = static function ($product, $sku) {
        $product->set_name($sku);
        $product->set_sku($sku);
        $product->set_date_created(strtotime('2020-01-12T09:17:23Z'));
        $product->set_status('publish');
        return $product;
    };
    $parent = $new(new WC_Product_Variable(), 'OW-V');
    $parent->save();
    $records = [];
    $identities = [];
    $bySku = [];
    $previous = [];
    foreach ($cases as $label => [$sku, $from, $until, $sale]) {
        $variant = str_starts_with($sku, 'OW-V-');
        if (isset($bySku[$sku])) {
            $item = wc_get_product($bySku[$sku]);
        } elseif ($variant) {
            $item = $new(new WC_Product_Variation(), $sku);
            $item->set_parent_id($parent->get_id());
            $item->set_attributes(['size' => substr($sku, 5)]);
        } else {
            $item = $new(new WC_Product_Simple(), $sku);
        }
        $item->set_regular_price('900000');
        $item->set_sale_price($sale ? '700000' : '');
        $item->set_date_on_sale_from($from ? strtotime($from) : null);
        $item->set_date_on_sale_to($until ? strtotime($until) : null);
        $id = $item->save();
        $bySku[$sku] = $id;
        $item = wc_get_product($id);
        if ($item->get_sku() !== $sku || $item->is_type('variation') !== $variant) {
            throw new RuntimeException('Wrong product saved');
        }
        // The test host always stays offline. Only this control uses a different synthetic
        // permalink host for each merchant so the real mapper receives a unique HTTPS URL.
        if ($label === 'cross_store') {
            $filter = static fn($url) => str_replace(
                WP_HOME, 'https://store-' . substr($sku, -1) . '.example.invalid', $url
            );
            add_filter('home_url', $filter);
        }
        $adapter = new WCProductInputAdapter($item, 'KR', $variant ? wc_get_product($parent->get_id()) : null);
        $output = $adapter->get_product_input()->to_array();
        $attrs = $output['productAttributes'];
        if ($attrs['link'] !== $item->get_permalink()) {
            throw new RuntimeException('Unexpected mapped product URL');
        }
        if ($label === 'cross_store') {
            remove_filter('home_url', $filter);
        }
        $identity = $output['offerId'];
        if ($variant && ($attrs['itemGroupId'] ?? null) !== (string) $parent->get_id()) {
            throw new RuntimeException('Wrong item group');
        }
        if (!$identity || (isset($identities[$sku]) && $identity !== $identities[$sku])) {
            throw new RuntimeException('Offer identity changed');
        }
        $identities[$sku] = $identity;
        $stamp = static fn($d) => $d ? gmdate('Y-m-d\TH:i:s\Z', $d->getTimestamp()) : null;
        $records[$label] = [
            'created' => $stamp($item->get_date_created()),
            'start' => $stamp($item->get_date_on_sale_from()),
            'end' => $stamp($item->get_date_on_sale_to()),
            'active' => $item->is_on_sale(),
            'variation' => $variant,
            'raw' => $output,
            'sku' => $sku,
            'same_payload_as_previous_for_this_sku' => isset($previous[$sku])
                ? $previous[$sku] === $output : null,
        ];
        $previous[$sku] = $output;
    }
    if (count(array_unique($identities)) !== count($identities)) {
        throw new RuntimeException('Unexpected duplicate offer ID');
    }
    $payload = ['unique_offers' => count($identities), 'cases' => $records];
    file_put_contents($dir . '/mapping.json', json_encode($payload, JSON_THROW_ON_ERROR));
}, 100);
