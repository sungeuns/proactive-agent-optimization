<?php
/** Query one synthetic guest cart via WordPress REST dispatch within the CLI fixture. */
function offerwatch_rest(int $product_id, array $input): array {
    $out = [
        'sku' => null, 'currency' => null, 'decimals' => null, 'count' => 0,
        'shipping' => null, 'discount' => null, 'tax' => null, 'total' => null,
        'coupon_applied' => false,
    ];
    $fail = static fn(string $status): array => ['status' => $status] + $out;
    $input += ['country' => 'KR', 'postcode' => '04524', 'state' => '', 'coupon' => '', 'variation_id' => 0];
    $variation = $input['variation_id'];
    $coupon = $input['coupon'];
    $location = [$input['country'], $input['postcode'], $input['state']];
    if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
        || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0
        || $product_id < 1 || !is_int($variation) || $variation < 0
        || !in_array($location, [['KR', '04524', ''], ['JP', '1000001', 'JP13']], true)
        || ($input['city'] ?? '') !== ''
        || ($input['shipping_method'] ?? '') !== '' || ($input['quantity'] ?? 1) !== 1
        || !in_array($coupon, ['', 'one', 'save10', 'ended', 'notissued', 'private'], true)) {
        return $fail('unsupported');
    }
    try {
        $nonce = null;
        $call = static function (string $path, ?array $body = null) use (&$nonce): array {
            $request = new WP_REST_Request($body === null ? 'GET' : 'POST', '/wc/store/v1/'.$path);
            if ($body !== null) {
                if (!$nonce) {
                    throw new UnexpectedValueException();
                }
                $request->set_header('Nonce', $nonce);
                $request->set_header('Content-Type', 'application/json');
                $request->set_body(wp_json_encode($body));
            }
            $response = rest_do_request($request);
            $nonce = $response->get_headers()['Nonce'] ?? null;
            if (!in_array($response->get_status(), [200, 201], true)) {
                if ($path === 'cart/apply-coupon'
                    && ($response->get_data()['code'] ?? '') !== 'woocommerce_rest_cart_coupon_error') {
                    throw new UnexpectedValueException();
                }
                throw new UnexpectedValueException('', $response->get_status());
            }
            // Store API schemas mix objects and arrays. Read them as a JSON client would.
            $data = json_decode(wp_json_encode($response->get_data()), true, 64, JSON_THROW_ON_ERROR);
            if (!empty($data['errors'])) {
                throw new UnexpectedValueException();
            }
            return $data;
        };
        $id = $variation ?: $product_id;
        try {
            $product = $call("products/$id");
        } catch (UnexpectedValueException $e) {
            if ($e->getCode() !== 404) {
                return $fail('error');
            }
            return $fail($variation ? 'invalid_variation' : 'unavailable');
        }
        if (($product['id'] ?? null) !== $id || !is_string($product['sku'] ?? null) || $product['sku'] === ''
            || !in_array($product['type'] ?? null, ['simple', 'variation'], true)
            || ($variation && ($product['type'] !== 'variation'
                || ($variation !== $product_id && $product['parent'] !== $product_id)))) {
            return $fail('invalid_variation');
        }
        if (empty($product['is_in_stock']) || empty($product['is_purchasable'])
            || ($product['is_on_backorder'] ?? true)) {
            return $fail('unavailable');
        }
        $cart = $call('cart');
        if ($cart['items'] !== [] || $cart['coupons'] !== []) {
            return $fail('unsupported');
        }
        $address = ['country' => $input['country'], 'postcode' => $input['postcode'], 'state' => $input['state']];
        $call('cart/update-customer', ['billing_address' => $address, 'shipping_address' => $address]);
        $cart = $call('cart/add-item', ['id' => $id, 'quantity' => 1]);
        if ($coupon !== '') {
            try {
                $cart = $call('cart/apply-coupon', ['code' => $coupon]);
            } catch (UnexpectedValueException $e) {
                return $fail($e->getCode() === 400 ? 'coupon_rejected' : 'error');
            }
        }
        if ($cart['items_count'] !== 1 || count($cart['items']) !== 1
            || $cart['items'][0]['id'] !== $id || $cart['items'][0]['quantity'] !== 1
            || $cart['items'][0]['sku'] !== $product['sku']) {
            return $fail('rejected');
        }
        if (array_column($cart['coupons'], 'code') !== ($coupon === '' ? [] : [$coupon])) {
            return $fail('coupon_rejected');
        }
        // Do not quote an unexpected acceptance of a synthetic negative control.
        if (!in_array($coupon, ['', 'one', 'save10'], true)) {
            return $fail('unexpected_acceptance');
        }
        $totals = $cart['totals'];
        if (!is_bool($cart['needs_shipping'] ?? null)) {
            return $fail('error');
        }
        if ($cart['needs_shipping']) {
            $packages = $cart['shipping_rates'];
            $destination = $cart['shipping_address'];
            if ($destination['country'] !== $address['country'] || $destination['state'] !== $address['state']
                || str_replace('-', '', $destination['postcode']) !== $address['postcode']) {
                return $fail('error');
            }
            if (!$cart['has_calculated_shipping'] || count($packages) !== 1
                || count(array_filter($packages[0]['shipping_rates'], static fn($r) => $r['selected'] === true)) !== 1) {
                return $fail('no_shipping');
            }
        } elseif ($totals['total_shipping'] === null) {
            $totals['total_shipping'] = '0';
        }
        if ($totals['currency_code'] !== 'KRW' || $totals['currency_minor_unit'] !== 0) {
            return $fail('unsupported');
        }
        $money = [];
        foreach (['shipping' => 'total_shipping', 'discount' => 'total_discount',
                  'tax' => 'total_tax', 'total' => 'total_price'] as $field => $key) {
            $value = $totals[$key] ?? null;
            if (!is_string($value) || !ctype_digit($value) || (int)$value > 9007199254740991) {
                return $fail('error');
            }
            $money[$field] = (int)$value;
        }
        return [
            'status' => 'ready', 'sku' => $product['sku'], 'currency' => $totals['currency_code'],
            'decimals' => $totals['currency_minor_unit'], 'count' => $cart['items_count'],
            'coupon_applied' => $coupon !== '',
        ] + $money;
    } catch (Throwable $e) {
        // Never forward raw cart data, response headers or exception messages.
        return $fail('error');
    }
}
