<?php
// Run only inside the private WooCommerce fixture. Never installed or served.
$lab = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')
    || !$lab || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $lab)
    || !is_dir($lab) || realpath($lab) !== $lab || (fileperms($lab) & 0777) !== 0700
    || getcwd() !== $lab.'/wordpress' || ABSPATH !== $lab.'/wordpress/'
    || DB_HOST !== "localhost:$lab/store.sock" || WP_HOME !== 'http://offerwatch.invalid'
    || wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || get_current_user_id() || !did_action('wp_loaded') || (OFFERWATCH_TAG['route'] ?? null) !== true
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0) exit(2);

add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);
const OW_PULSE_SKUS = ['SKU0000', 'SKU0001'];

function ow_pulse_check($ok): void {
    if (!$ok) throw new RuntimeException('Invalid isolated shop state');
}

function ow_pulse_time(): int {
    return (int)floor(microtime(true) * 1000);
}

function ow_pulse_item(string $sku): array {
    $id = wc_get_product_id_by_sku($sku);
    ow_pulse_check($id && $id !== 10);
    $item = wc_get_product($id);
    ow_pulse_check($item instanceof WC_Product_Simple && $item->get_sku() === $sku
        && $item->get_status() === 'publish' && $item->needs_shipping() && $item->is_purchasable()
        && !$item->get_manage_stock() && $item->get_backorders() === 'no'
        && $item->get_tax_status() === 'none'
        && in_array($item->get_regular_price(), ['120000', '96000'], true)
        && preg_match('/^[1-9][0-9]{0,8}$/D', $item->get_price())
        && in_array($item->get_stock_status(), ['instock', 'outofstock'], true));
    $begin = (int)$item->get_date_on_sale_from()?->getTimestamp() * 1000;
    $until = (int)$item->get_date_on_sale_to()?->getTimestamp() * 1000;
    $regular = (int)$item->get_regular_price();
    return [$id, (int)$item->get_price(), $item->is_in_stock(), $until, $begin, $regular];
}

function ow_pulse_edit(array $args): array {
    ow_pulse_check(count($args) === 6 && $args[0] === 'edit');
    $mode = $args[1];
    ow_pulse_check(in_array($mode, ['first','new','extend','restore','stock'], true));
    $user = get_user_by('login', 'lead-manager');
    ow_pulse_check($user && user_can($user, 'manage_woocommerce'));
    wp_set_current_user($user->ID);
    ow_pulse_check(current_user_can('manage_woocommerce'));

    foreach ([2,3] as $i) {
        ow_pulse_check(in_array($args[$i], ['99000','98000','102000'], true));
        ow_pulse_check(in_array($args[$i+2], ['100000','124000'], true));
        ow_pulse_check((int)$args[$i] < (int)$args[$i+2]);
    }
    $ids = get_option('ow_methods');
    ow_pulse_check($ids['flat_rate'] > 0 && $ids['free_shipping'] > 0);
    $flat = 'woocommerce_flat_rate_'.$ids['flat_rate'].'_settings';
    update_option($flat, ['title'=>'Fixed', 'cost'=>'4000', 'tax_status'=>'none', 'type'=>'order']);
    update_option('woocommerce_free_shipping_'.$ids['free_shipping'].'_settings', [
        'title'=>'Minimum', 'requires'=>'min_amount', 'min_amount'=>'1000000000', 'ignore_discounts'=>'no'
    ]);
    WC_Cache_Helper::get_transient_version('shipping', true);

    $base = time() * 1000;
    $regular = $items = [];
    foreach (OW_PULSE_SKUS as $i=>$sku) {
        $id = wc_get_product_id_by_sku($sku);
        $p = $id ? wc_get_product($id) : new WC_Product_Simple();
        ow_pulse_check($id !== 10 && $p instanceof WC_Product_Simple);
        if (!$id) {
            $p->set_name('Synthetic '.$sku);
            $p->set_sku($sku);
            $p->set_status('publish');
            $p->set_tax_status('none');
        }

        $price = (string)((int)$args[$i+2] - 4000);
        $normal = (string)((int)$args[$i+4] - 4000);
        $from = $base;
        $to = $base + ($mode === 'first' ? 2000 : 5000);
        if (in_array($mode, ['extend','restore','stock'], true)) {
            [, $old, $stock, $end, $start, $normalBefore] = ow_pulse_item($sku);
            ow_pulse_check($stock && $start && $end && $normalBefore === (int)$normal);
            if ($mode === 'restore') {
                ow_pulse_check(ow_pulse_time() > $end);
                $from = $to = 0;
            } else {
                ow_pulse_check($old === (int)$price && $end > ow_pulse_time());
                $from = $start;
                if ($mode === 'stock') $to = $end;
            }
        }
        if ($mode === 'restore') {
            $p->set_sale_price('');
            $p->set_date_on_sale_from(null);
            $p->set_date_on_sale_to(null);
            $p->set_price($normal);
        } elseif ($mode !== 'stock') {
            $p->set_regular_price($normal);
            $p->set_sale_price($price);
            $p->set_date_on_sale_from(intdiv($from,1000));
            $p->set_date_on_sale_to(intdiv($to,1000));
            $p->set_price($price);
        }
        $p->set_stock_status($mode === 'stock' && $i === 0 ? 'outofstock' : 'instock');
        ow_pulse_check($p->save() > 0);
    }
    foreach (OW_PULSE_SKUS as $i=>$sku) {
        [, $unit, $stock, $until, $begin, $normal] = ow_pulse_item($sku);
        $regular[$sku] = $normal + 4000;
        ow_pulse_check($begin === $from && $until === $to && $regular[$sku] === (int)$args[$i+4]
            && $unit + 4000 === (int)$args[$i+($mode === 'restore' ? 4 : 2)]
            && $stock === ($mode !== 'stock' || $i !== 0));
        $items[$sku] = [$unit, (int)get_option($flat)['cost'], $stock];
    }
    $at = ow_pulse_time();
    ow_pulse_check($mode === 'restore' || ($begin <= $at && $at < $until));
    return compact('at','items','until','begin','regular');
}

function ow_pulse_quote(array $args): array {
    ow_pulse_check(count($args) === 2 && in_array($args[1], OW_PULSE_SKUS, true)
        && !$_COOKIE && !$_POST && !$_GET && !WC()->session->has_session()
        && WC()->customer->get_id() === 0 && WC()->cart->is_empty());
    $sku = $args[1];
    $currency = get_woocommerce_currency();
    $nonce = null;
    $call = static function (string $suffix, int $expected, ?array $data=null) use (&$nonce) {
        $request = new WP_REST_Request($data ? 'POST' : 'GET', '/wc/store/v1/cart'.$suffix);
        if ($data) {
            ow_pulse_check(is_string($nonce) && $nonce !== '');
            $request->set_header('Nonce', $nonce);
            $request->set_header('Content-Type','application/json');
            $request->set_body(wp_json_encode($data));
        }
        $response = rest_do_request($request);
        $nonce = $response->get_headers()['Nonce'] ?? null;
        ow_pulse_check($response->get_status() === $expected
            && !get_current_user_id() && WC()->customer->get_id() === 0);
        return json_decode(wp_json_encode($response->get_data()), true, 64, JSON_THROW_ON_ERROR);
    };
    $at = ow_pulse_time();
    [$id,$unit,$stock,$until,$begin,$normal] = ow_pulse_item($sku);
    try {
        $empty = $call('',200);
        ow_pulse_check($empty['items'] === [] && $empty['errors'] === []);
        $address = ['country'=>'KR', 'postcode'=>'63122', 'city'=>'', 'state'=>''];
        $located = $call('/update-customer',200, ['shipping_address'=>$address,'billing_address'=>$address]);
        ow_pulse_check($located['items'] === [] && $located['errors'] === []
            && $located['shipping_address']['postcode'] === '63122');
        $body = $call('/add-item', $stock ? 201 : 400, ['id'=>$id,'quantity'=>1]);
        if (!$stock) {
            ow_pulse_check($body['code'] === 'woocommerce_rest_product_out_of_stock' && WC()->cart->is_empty());
            $quantity = 0;
            $fee = $total = null;
        } else {
            ow_pulse_check($body['items_count'] === 1 && count($body['items']) === 1
                && $body['errors'] === [] && $body['coupons'] === [] && $body['fees'] === []
                && $body['needs_shipping'] && $body['has_calculated_shipping'] && count($body['shipping_rates']) === 1);
            $item = $body['items'][0];
            $quantity = $item['quantity'];
            // The product can still show a sale when the request starts,
            // then revert at checkout. Use the cart itself as the price.
            $line = $item['totals']['line_total'];
            ow_pulse_check($line === (string)$unit ||
                ($line === (string)$normal && ow_pulse_time() > $until));
            $unit = (int)$line;
            $package = $body['shipping_rates'][0];
            ow_pulse_check($item['id'] === $id && $item['sku'] === $sku && $quantity === 1
                && $item['totals']['line_total'] === (string)$unit && $item['totals']['line_subtotal'] === (string)$unit
                && $package['destination']['country'] === 'KR' && $package['destination']['postcode'] === '63122'
                && count($package['shipping_rates']) === 1);
            $rate = $package['shipping_rates'][0];
            $summary = $body['totals'];
            $fee = (int)$summary['total_shipping'];
            $total = (int)$summary['total_price'];
            ow_pulse_check($rate['method_id'] === 'flat_rate' && $rate['selected'] === true
                && $rate['price'] === '4000' && $rate['price'] === $summary['total_shipping']
                && $summary['currency_code'] === $currency && $summary['currency_minor_unit'] === 0
                && $summary['total_items'] === (string)$unit && $summary['total_tax'] === '0'
                && $summary['total_discount'] === '0' && $summary['total_price'] === (string)($unit + $fee));
        }
    } finally {
        if (!get_current_user_id() && WC()->customer->get_id() === 0) WC()->session->destroy_session();
    }
    $end = ow_pulse_time();
    return compact('at','end','sku','stock','unit','fee','total','quantity','currency','until');
}

ob_start();
try {
    ow_pulse_check(in_array($args[0] ?? null, ['edit','quote'],true));
    $reply = $args[0] === 'edit' ? ow_pulse_edit($args) : ow_pulse_quote($args);
    ow_pulse_check(ob_get_contents() === '');
    ob_end_clean();
    echo json_encode($reply,JSON_THROW_ON_ERROR),"\n";
} catch (Throwable $e) {
    ob_end_clean();
    $line = $e->getTrace()[0]['line'] ?? $e->getLine();
    fwrite(STDERR, 'Local seller verification failed at line '.$line."\n");
    exit(2);
}
