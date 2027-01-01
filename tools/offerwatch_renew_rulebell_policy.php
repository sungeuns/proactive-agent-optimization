<?php
// Trusted local merchant fixture. Loading this file alone never registers a rule.
final class RuleBellPolicy {
    public const SKUS = ['OW-Q', 'OW-S'];
    public const HOOKS = [
        'woocommerce_store_api_product_quantity_maximum' => ['maximum', 2],
        'woocommerce_store_api_validate_add_to_cart' => ['adding', 2],
        'woocommerce_store_api_cart_item_quantity_validation' => ['changing', 4],
        'woocommerce_store_api_cart_errors' => ['finalCart', 2],
    ];
    private static $mode = null;
    private static $generation = 0;

    public static function activate(string $mode): void {
        if (PHP_SAPI !== 'cli' || wp_get_environment_type() !== 'local'
            || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
            || !in_array($mode, ['two', 'q1', 's1', 'sum3', 'unknown'], true)) {
            throw new InvalidArgumentException('Local RuleBell test only');
        }
        // A long-lived fixture may switch scenes. Never remove a store's own filters.
        if (self::$mode === 'unknown') {
            RuleBellExtraLimit::fixture(false);
        }
        self::$mode = $mode;
        ++self::$generation;
        foreach (self::HOOKS as $hook => [$method, $arity]) {
            add_filter($hook, [self::class, $method], 12, $arity);
        }
        if ($mode === 'unknown') {
            RuleBellExtraLimit::fixture(true);
        }
    }

    public static function stamp(): array {
        return [self::$mode, self::$generation];
    }

    private static function caps(): array {
        return match (self::$mode) {
            'q1' => [1, 2, 3],
            's1' => [2, 1, 3],
            'sum3' => [2, 2, 3],
            'two', 'unknown' => [2, 2, 4],
            default => throw new LogicException('No local rule'),
        };
    }

    // One predicate used by both the store and its public list of combinations.
    public static function allows(int $q, int $s): bool {
        [$a, $b, $sum] = self::caps();
        return $q >= 0 && $s >= 0 && $q <= $a && $s <= $b && $q + $s <= $sum;
    }

    public static function maximum($value, $product) {
        $index = array_search($product->get_sku('edit'), self::SKUS, true);
        return $index === false ? $value : min($value, self::caps()[$index]);
    }

    public static function quantities($cart, $product = null, $delta = 0): array {
        $sum = [0, 0];
        foreach ($cart->get_cart() as $item) {
            $i = array_search($item['data']->get_sku('edit'), self::SKUS, true);
            if ($i !== false) {
                $sum[$i] += wc_stock_amount($item['quantity']);
            }
        }
        if ($product) {
            $i = array_search($product->get_sku('edit'), self::SKUS, true);
            if ($i !== false) {
                $sum[$i] += wc_stock_amount($delta);
            }
        }
        return $sum;
    }

    public static function adding($product, $request): void {
        if (!self::allows(...self::quantities(WC()->cart, $product, $request['quantity']))) {
            throw new Automattic\WooCommerce\StoreApi\Exceptions\RouteException(
                'rulebell_quantity', 'Requested quantities exceed the local limit.', 400
            );
        }
    }

    public static function changing($valid, $quantity, $product, $item) {
        if ($valid !== true) {
            return $valid;
        }
        $next = self::quantities(WC()->cart, $product, $quantity - $item['quantity']);
        return self::allows(...$next) ? true : new WP_Error('rulebell_quantity', 'Quantity limit.');
    }

    public static function finalCart($errors, $cart): void {
        if (!self::allows(...self::quantities($cart))) {
            $errors->add('rulebell_quantity', 'Quantity limit.');
        }
    }
}

// The negative control acts like a separate extension. Its cap is not a public rule.
final class RuleBellExtraLimit {
    public static function fixture(bool $enable): void {
        foreach (RuleBellPolicy::HOOKS as $hook => [$method, $arity]) {
            if ($method === 'maximum') {
                continue;
            }
            if ($enable) {
                add_filter($hook, [self::class, $method], 17, $arity);
            } else {
                remove_filter($hook, [self::class, $method], 17);
            }
        }
    }

    public static function adding($product, $request): void {
        if (RuleBellPolicy::quantities(WC()->cart, $product, $request['quantity'])[0] > 1) {
            throw new Automattic\WooCommerce\StoreApi\Exceptions\RouteException(
                'rulebell_foreign', 'Extra quantity limit.', 400
            );
        }
    }

    public static function changing($valid, $quantity, $product, $item) {
        $next = RuleBellPolicy::quantities(WC()->cart, $product, $quantity - $item['quantity']);
        return $valid === true && $next[0] > 1 ? new WP_Error('rulebell_foreign', 'Extra limit.') : $valid;
    }

    public static function finalCart($errors, $cart): void {
        if (RuleBellPolicy::quantities($cart)[0] > 1) {
            $errors->add('rulebell_foreign', 'Extra limit.');
        }
    }
}

function rulebell_policy(string $mode): void {
    RuleBellPolicy::activate($mode);
}
