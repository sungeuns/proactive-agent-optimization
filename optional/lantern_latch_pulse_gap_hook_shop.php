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

// These listeners are process-local. Never register them as a shop plugin.
function ow_flat_key(): string {
    $methods = get_option('ow_methods');
    ow_pulse_check($methods['flat_rate'] > 0);
    return 'woocommerce_flat_rate_'.$methods['flat_rate'].'_settings';
}

function ow_capture(string $mode): array {
    $user = get_user_by('login', 'lead-manager');
    ow_pulse_check($user && user_can($user, 'manage_woocommerce'));
    wp_set_current_user($user->ID);
    ow_pulse_check(current_user_can('manage_woocommerce'));
    $flat = ow_flat_key();
    $products = $shipping = [];
    add_action('woocommerce_update_product', static function($id,$product) use (&$products) {
        $sku = $product->get_sku('edit');
        if (!in_array($sku, OW_PULSE_SKUS, true)) return;
        $at = ow_pulse_time();
        ow_pulse_check($product->get_id() === (int)$id && $product->is_in_stock()
            && $product->get_status('edit') === 'publish' && current_user_can('manage_woocommerce'));
        $unit = (int)$product->get_price('edit');
        $reloaded = new WC_Product_Simple($id);
        ow_pulse_check($reloaded->get_sku('edit') === $sku && $reloaded->is_in_stock());
        $stored = (int)$reloaded->get_price('edit');
        $products[] = compact('sku','at','unit','stored');
    },99,2);
    add_action('update_option_'.$flat, static function($old,$new) use (&$shipping) {
        $shipping[] = ['at'=>ow_pulse_time(),'old'=>(int)$old['cost'],'new'=>(int)$new['cost']];
    },99,2);
    $start = ow_pulse_time();
    if ($mode === 'fee_up' || $mode === 'fee_back') {
        $settings = get_option($flat);
        $settings['cost'] = $mode === 'fee_up' ? '7000' : '4000';
        ow_pulse_check(update_option($flat,$settings));
        WC_Cache_Helper::get_transient_version('shipping',true);
    } else {
        ow_pulse_check(in_array($mode,['drop','unchanged','restore','resume'],true));
        $base = time();
        foreach (OW_PULSE_SKUS as $i=>$sku) {
            [$id] = ow_pulse_item($sku);
            $p = wc_get_product($id);
            if ($mode === 'restore') {
                $p->set_sale_price('');
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
                $p->set_price($p->get_regular_price());
            } else {
                $price = $i === 0 ? '95000' : '94000';
                $p->set_sale_price($price);
                $p->set_date_on_sale_from($base);
                $p->set_date_on_sale_to($base+60);
                $p->set_price($price);
            }
            ow_pulse_check($p->save() === $id);
        }
    }
    [, , , $until] = ow_pulse_item(OW_PULSE_SKUS[0]);
    $at = ow_pulse_time();
    return compact('at','until','start','products','shipping');
}

function ow_latest(): array {
    ow_pulse_check(!$_COOKIE && !WC()->session->has_session() && !get_current_user_id());
    $start = ow_pulse_time();
    $units = [];
    foreach (OW_PULSE_SKUS as $sku) {
        [$id, , , $until] = ow_pulse_item($sku);
        $res = rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
        ow_pulse_check($res->get_status() === 200 && !get_current_user_id());
        $item = json_decode(wp_json_encode($res->get_data()),true,64,JSON_THROW_ON_ERROR);
        ow_pulse_check($item['sku'] === $sku && $item['is_in_stock'] === true
            && $item['prices']['currency_code'] === 'KRW' && $item['prices']['currency_minor_unit'] === 0);
        $units[$sku] = (int)$item['prices']['price'];
    }
    $fee = (int)get_option(ow_flat_key())['cost'];
    $at = ow_pulse_time();
    return compact('at','until','start','units','fee');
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
                && in_array($rate['price'],['4000','7000'],true) && $rate['price'] === $summary['total_shipping']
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
    ow_pulse_check(count($args) === 1 || count($args) === 2);
    $reply = match ($args[0]) {
        'quote' => ow_pulse_quote($args),
        'latest' => ow_latest(),
        default => ow_capture($args[0]),
    };
    ow_pulse_check(ob_get_contents() === '');
    ob_end_clean();
    echo json_encode($reply,JSON_THROW_ON_ERROR),"\n";
} catch (Throwable $e) {
    ob_end_clean();
    $line = $e->getTrace()[0]['line'] ?? $e->getLine();
    fwrite(STDERR, 'Local seller verification failed at line '.$line."\n");
    exit(2);
}
