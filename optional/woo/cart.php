<?php
/**
 * One quote in a disposable WooCommerce CLI fixture, after wp-load.php.
 * Use a fresh guest process for each call. No checkout or order is created.
 */
function offerwatch_cart(int $product_id, array $input): array {
    $out = [
        'status' => 'unsupported', 'eligible' => false, 'stock' => false, 'count' => 0,
        'currency' => null, 'decimals' => null, 'shipping_method' => null,
        'coupon_applied' => false, 'total' => null, 'subtotal' => null,
        'shipping' => null, 'discount' => null, 'fee' => null, 'tax' => null,
        'shipping_tax' => null, 'discount_tax' => null,
    ];
    $fail = static function (string $status) use (&$out): array {
        return ['status' => $status] + $out;
    };
    if (PHP_SAPI !== 'cli' || !function_exists('wc_load_cart') || !did_action('wp_loaded')
        || get_current_user_id() !== 0 || $product_id < 1) {
        return $out;
    }
    $input += ['country' => 'KR', 'state' => '', 'postcode' => '', 'city' => '',
               'coupon' => '', 'shipping_method' => '', 'variation_id' => 0];
    foreach (['country', 'state', 'postcode', 'city', 'coupon', 'shipping_method'] as $key) {
        if (!is_string($input[$key])) {
            return $out;
        }
    }
    $variation = $input['variation_id'];
    $country = $input['country'];
    if (!is_int($variation) || $variation < 0 || !preg_match('/^[A-Z]{2}$/D', $country)) {
        return $out;
    }
    try {
        wc_load_cart();
        $wc = WC();
        $cart = $wc->cart;
        $customer = $wc->customer;
        if ($customer->get_id() || $cart->get_cart() || $cart->get_applied_coupons()) {
            return $out;
        }
        $out['currency'] = get_woocommerce_currency();
        $dp = $out['decimals'] = wc_get_price_decimals();
        if ($dp < 0 || $dp > 6) {
            return $out;
        }

        $product = wc_get_product($product_id);
        if (!$product) {
            return $fail('unavailable');
        }
        if ($product->is_type('variation')) {
            if ($variation && $variation !== $product_id) {
                return $fail('invalid_variation');
            }
            $variation = $product_id;
            $product_id = $product->get_parent_id();
        } elseif ($variation || $product->is_type('variable')) {
            if (!$variation || !$product->is_type('variable')) {
                return $fail('invalid_variation');
            }
            $product = wc_get_product($variation);
            if (!$product || !$product->is_type('variation') || $product->get_parent_id() !== $product_id) {
                return $fail('invalid_variation');
            }
        } elseif (!$product->is_type('simple')) {
            return $out;
        }
        $attributes = $variation ? $product->get_variation_attributes() : [];
        if (in_array('', $attributes, true)) {
            return $fail('invalid_variation');
        }
        $out['stock'] = $product->is_in_stock() && $product->has_enough_stock(1)
            && !$product->is_on_backorder(1);
        if (!$out['stock'] || !$product->is_purchasable()) {
            return $fail('unavailable');
        }
        $customer->set_billing_location($country, $input['state'], $input['postcode'], $input['city']);
        $customer->set_shipping_location($country, $input['state'], $input['postcode'], $input['city']);
        $customer->set_calculated_shipping(true);
        $item = $cart->add_to_cart($product_id, 1, $variation, $attributes);
        if (!$item || !$cart->check_cart_items()) {
            return $fail('rejected');
        }
        $out['count'] = (int) $cart->get_cart_contents_count();
        $coupon = $input['coupon'];
        if ($coupon !== '') {
            // A guest simulation cannot verify account or email redemption history.
            $promo = new WC_Coupon(wc_format_coupon_code($coupon));
            if ($promo->get_email_restrictions() || $promo->get_usage_limit_per_user()
                || !$cart->apply_coupon($coupon)) {
                return $fail('coupon_rejected');
            }
        }
        $cart->calculate_totals();

        // A missing delivery rate must never silently become a zero-cost quote.
        $requested = $input['shipping_method'];
        if ($product->needs_shipping()) {
            $packages = $wc->shipping()->get_packages();
            if (count($packages) !== 1 || empty($packages[0]['rates'])
                || !isset($wc->countries->get_shipping_countries()[$country])) {
                return $fail('no_shipping');
            }
            if ($requested !== '') {
                if (!isset($packages[0]['rates'][$requested])) {
                    return $fail('no_shipping');
                }
                $wc->session->set('chosen_shipping_methods', [$requested]);
                $cart->calculate_totals();
            }
            $rates = array_values($cart->get_shipping_methods());
            if (count($rates) !== 1 || !in_array($rates[0]->get_method_id(), ['free_shipping', 'flat_rate'], true)
                || ($requested !== '' && $rates[0]->get_id() !== $requested)) {
                return $fail('no_shipping');
            }
            $out['shipping_method'] = $rates[0]->get_id();
        } elseif ($requested !== '') {
            return $fail('no_shipping');
        }
        if ($coupon !== '') {
            if (!$cart->has_discount(wc_format_coupon_code($coupon))) {
                return $fail('coupon_rejected');
            }
            $out['coupon_applied'] = true;
        }
        $lines = $cart->get_cart();
        if (count($lines) !== 1 || !isset($lines[$item]) || $lines[$item]['quantity'] != 1
            || $lines[$item]['data']->get_id() !== ($variation ?: $product_id)
            || wc_notice_count('error')) {
            return $fail('rejected');
        }
        // Let WooCommerce round each field. Its final cart amount is authoritative.
        $minor = static function ($value) use ($dp): int {
            if (!is_numeric($value) || !is_finite((float) $value)) {
                throw new UnexpectedValueException();
            }
            $digits = str_replace('.', '', wc_format_decimal($value, $dp));
            if (abs((float) $digits) > 9007199254740991) {
                throw new UnexpectedValueException();
            }
            return (int) $digits;
        };
        return [
            'status' => 'ready', 'eligible' => true,
            'total' => $minor($cart->get_total('edit')),
            'subtotal' => $minor($cart->get_subtotal()),
            'shipping' => $minor($cart->get_shipping_total()),
            'discount' => $minor($cart->get_discount_total()),
            'fee' => $minor($cart->get_fee_total()),
            'tax' => $minor($cart->get_total_tax()),
            'shipping_tax' => $minor($cart->get_shipping_tax()),
            'discount_tax' => $minor($cart->get_discount_tax()),
        ] + $out;
    } catch (Throwable $e) {
        // The reporter does not need paths, session data, addresses or coupon codes.
        return $fail('error');
    }
}
