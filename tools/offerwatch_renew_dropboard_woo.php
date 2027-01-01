<?php
/**
 * Local, anonymous, single-currency rehearsal only. No HTTP route or publication.
 * Require this file in the isolated writer before saving approved products.
 * Run "wp eval-file ... read YYYY-MM-DD" separately for each batch or timer tick.
 */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) exit(1);

final class OfferWatchDropBoard {
    // The operator approves this fixed set in advance. No caller-selected SKU.
    public const SKUS = ['OW-A','OW-B','OW-C','OW-D','OW-E','OW-F','OW-G','OW-H'];

    private static function scope(): void {
        global $wp_filter;
        if (wp_get_environment_type() !== 'local' || !defined('WP_HTTP_BLOCK_EXTERNAL')
            || !WP_HTTP_BLOCK_EXTERNAL || !defined('DISABLE_WP_CRON') || !DISABLE_WP_CRON
            || !defined('WP_HOME') || WP_HOME !== 'http://offerwatch.invalid'
            || is_multisite() || get_current_user_id() || !did_action('woocommerce_init')
            || !defined('WC_VERSION') || WC_VERSION !== '11.4.1' || wp_get_mu_plugins()
            || get_option('active_plugins') !== ['woocommerce/woocommerce.php']
            || get_option('woocommerce_coming_soon') !== 'no' || get_woocommerce_currency() !== 'KRW'
            || wc_get_price_decimals() !== 0 || wc_tax_enabled() || wc_shipping_enabled()
            || wc_coupons_enabled() || get_option('woocommerce_manage_stock') !== 'yes'
            || !isset(WC()->countries->get_allowed_countries()['KR'])) {
            throw new RuntimeException('Unsupported test market');
        }
        foreach (['woocommerce_cart_calculate_fees','woocommerce_before_calculate_totals',
            'woocommerce_product_get_price','woocommerce_product_get_stock_quantity',
            'woocommerce_is_purchasable','woocommerce_product_is_in_stock',
            'woocommerce_add_to_cart_validation','woocommerce_add_cart_item_data'] as $tag) {
            foreach (($wp_filter[$tag]->callbacks ?? []) as $entries) {
                foreach ($entries as $entry) {
                    $file = (new ReflectionFunction(Closure::fromCallable($entry['function'])))->getFileName();
                    if (!$file || (!str_starts_with($file, rtrim(WC_ABSPATH,'/').'/')
                        && !str_starts_with($file, ABSPATH.WPINC.'/'))) {
                        throw new RuntimeException('Unsupported custom rule');
                    }
                }
            }
        }
    }

    // The callback receives no product, order, price or customer information.
    public static function observe(Closure $wake): void {
        self::scope();
        $ids = array_filter(array_map('wc_get_product_id_by_sku', self::SKUS));
        add_action('woocommerce_update_product', static function ($id, $p) use ($ids, $wake) {
            if (in_array((int)$id, $ids, true)
                || ($p instanceof WC_Product && in_array($p->get_sku('edit'), self::SKUS, true))) {
                $wake();
            }
        }, 1000, 2);
    }

    private static function amount(string $sku): ?int {
        $id = wc_get_product_id_by_sku($sku);
        if (!$id) return null;
        $p = wc_get_product($id);
        if (!$p || get_class($p) !== 'WC_Product_Simple' || $p->get_sku() !== $sku
            || $p->get_status() !== 'publish' || $p->get_catalog_visibility() !== 'visible'
            || post_password_required($id) || !$p->is_virtual() || $p->needs_shipping()
            || $p->get_tax_status() !== 'none' || !$p->is_purchasable()
            || !$p->managing_stock() || $p->backorders_allowed() || !$p->is_in_stock()
            || $p->get_min_purchase_quantity() !== 1 || $p->get_max_purchase_quantity() < 1
            || $p->get_date_on_sale_from() || $p->get_date_on_sale_to()) return null;
        $stock = $p->get_stock_quantity();
        $held = wc_get_held_stock_quantity($p);
        $price = $p->get_price();
        if (!is_int($stock) || !is_numeric($held) || (int)$held < 0
            || (float)(int)$held !== (float)$held || $stock <= (int)$held
            || !is_string($price) || !preg_match('/^[1-9][0-9]{0,8}$/D', $price)
            || $price !== $p->get_price('edit')
            || $price !== ($p->is_on_sale() ? $p->get_sale_price() : $p->get_regular_price())) return null;
        return (int)$price;
    }

    public static function read(string $day): string {
        self::scope();
        if (!preg_match('/^20[0-9]{2}-[0-9]{2}-[0-9]{2}$/D', $day)
            || !checkdate((int)substr($day,5,2), (int)substr($day,8,2), (int)substr($day,0,4))) {
            throw new InvalidArgumentException('Invalid day');
        }
        $rows = [];
        foreach (self::SKUS as $sku) {
            if (!preg_match('/^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/D', $sku)
                || isset($seen[strtolower($sku)])) throw new RuntimeException('Invalid allowlist');
            $seen[strtolower($sku)] = true;
            $price = self::amount($sku);
            if ($price !== null) $rows[] = "$day,Lab,$sku,$price\n";
        }
        if (!$rows) throw new RuntimeException('No verified row');
        return "day,shop,sku,price_minor\n".implode('', $rows);
    }
}

if (defined('WP_CLI') && WP_CLI && isset($args)) {
    try {
        if (count($args) !== 2 || $args[0] !== 'read') throw new InvalidArgumentException();
        echo OfferWatchDropBoard::read($args[1]);
    } catch (Throwable $e) {
        WP_CLI::error('DropBoard: no verified market snapshot');
    }
}
