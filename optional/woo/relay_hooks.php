<?php
/** Disposable WP actions only. No transport, endpoint, persisted webhook or user data. */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id()) exit(1);
require_once __DIR__.'/terms_signal.php';
require_once __DIR__.'/fixture.php';
require_once __DIR__.'/discovery.php';
offerwatch_patch_guard();

// Values are local to this disposable merchant, including dates approved for this fixture.
function relay_view(int $id): array {
    $p = new WC_Product_Simple($id);
    if ($p->get_status() !== 'publish' || $p->get_sku() !== 'UTC' || !$p->is_visible()
        || post_password_required($id) || !$p->is_in_stock()) {
        throw new RuntimeException('Public lab item required');
    }
    $from = $p->get_date_on_sale_from('edit');
    $end = $p->get_date_on_sale_to('edit');
    return [
        'item' => [
            'now'=>(int)$p->get_price(), 'regular'=>(int)$p->get_regular_price('edit'),
            'sale'=>(int)$p->get_sale_price('edit'), 'from'=>$from ? $from->getTimestamp() : null,
            'end'=>$end ? $end->getTimestamp()+1 : null,
        ],
        'shipping' => ow_terms_signal(),
    ];
}

// Drive the installed method's settings parser and save path with synthetic fields.
function relay_method(string $name, array $patch): void {
    $instance = get_option('ow_methods')[$name];
    $method = $name==='free_shipping'
        ? new WC_Shipping_Free_Shipping($instance) : new WC_Shipping_Flat_Rate($instance);
    $values = $patch + get_option($method->get_instance_option_key());
    $post = [];
    foreach ($values as $key=>$v) {
        if ($key === 'ignore_discounts' && $v !== 'yes') continue;
        $post[$method->get_field_key($key)] = $v;
    }
    $_REQUEST['instance_id'] = $instance;
    $method->set_post_data($post);
    $method->process_admin_options();
    unset($_REQUEST['instance_id']);
    WC_Cache_Helper::get_transient_version('shipping', true);
    foreach ($patch as $key=>$v) {
        $saved = get_option($method->get_instance_option_key())[$key];
        if (is_numeric($v) ? $saved != $v : $saved !== $v) throw new RuntimeException('Setting mismatch');
    }
}

function relay_edit(string $op, int $id): void {
    $p = new WC_Product_Simple($id);
    switch ($op) {
        case 'open': case 'close': case 'tick': return;
        case 'other':
            $other = new WC_Product_Simple(wc_get_product_id_by_sku('BASE'));
            $other->set_regular_price('120000'); $other->save(); return;
        case 'description':
            foreach (['A','B'] as $text) { $p->set_description($text); $p->save(); } return;
        case 'schedule': case 'move': case 'short':
            $from = time() + ['schedule'=>60, 'move'=>90, 'short'=>4][$op];
            ow_discovery(['op'=>'schedule','first'=>$from,'end'=>$from+5,'price'=>100000]); return;
        case 'cancel': ow_discovery(['op'=>'cancel']); return;
        case 'cut': case 'reset':
            $p->set_regular_price($op==='cut' ? '100000' : '150000'); $p->save(); return;
        case 'caption':
            relay_method('free_shipping', ['title'=>'Example']); return;
        case 'lower':
            relay_method('free_shipping', ['min_amount'=>'95000']); return;
        case 'free':
            relay_method('free_shipping', ['min_amount'=>'90000']); return;
        case 'flip':
            relay_method('free_shipping', ['min_amount'=>'110000']);
            relay_method('free_shipping', ['min_amount'=>'90000']); return;
        case 'raise':
            relay_method('flat_rate', ['cost'=>'18000']); return;
        case 'both':
            relay_method('free_shipping', ['min_amount'=>'100000']);
            relay_method('flat_rate', ['cost'=>'15000']); return;
        case 'before': case 'after':
            relay_method('free_shipping', ['ignore_discounts'=>$op==='before' ? 'yes':'no']); return;
        case 'cheap':
            relay_method('flat_rate', ['cost'=>'5000']); return;
        case 'coupon': case 'restore':
            $coupon = new WC_Coupon('save10');
            if (!$coupon->get_id()) throw new RuntimeException('Missing guest coupon');
            $coupon->set_amount($op==='coupon' ? '3000' : '10000');
            $coupon->save(); return;
        default: throw new RuntimeException('Unsupported lab operation');
    }
}

function relay_observe(string $op, bool $extra): array {
    $id = (int)wc_get_product_id_by_sku('UTC');
    $state = get_option('ow_lab_relay', false);
    $enabled = is_array($state) && $state['id'] === $id;
    $hooks = [];
    $event = null;
    $start = time();
    if ($op === 'close') {
        if (!$enabled || !delete_option('ow_lab_relay')) throw new RuntimeException('Already closed');
        $enabled = false;
    }
    if ($enabled) {
        add_action('woocommerce_update_product', static function ($arg) use (&$hooks, $id) {
            if ((int)$arg === $id) $hooks[] = 'item';
        });
        foreach (['free_shipping','flat_rate'] as $method) {
            $key = 'woocommerce_'.$method.'_'.get_option('ow_methods')[$method].'_settings';
            add_action("update_option_{$key}", static function () use (&$hooks, $method) {
                $hooks[] = $method;
            }, 10, 0);
        }
    }
    $hint = false;
    $control = false;
    if ($extra) {
        if ($enabled) {
            // Deliberately separate opt-in. A coupon code or ID never leaves this observer.
            $allowed = (new WC_Coupon('save10'))->get_id();
            if (!$allowed) throw new RuntimeException('Missing approved test coupon');
            add_action('woocommerce_update_coupon', static function ($arg) use ($allowed, &$hint, &$control) {
                if ((int)$arg === $allowed) $hint = true;
                else $control = true;
            });
        }
        if ($op === 'other') {
            $other = new WC_Coupon('private');
            if (!$other->get_id()) throw new RuntimeException('Missing control coupon');
            $other->set_amount('8000');
            $other->save();
        }
    }
    relay_edit($op, $id);
    // Read every time for the reference lane. The callback lane sees only dirty scopes.
    $view = relay_view($id);
    if ($op === 'open') {
        if ($enabled || !add_option('ow_lab_relay', ['id'=>$id, 'rev'=>0, 'last'=>$view], '', false)) {
            throw new RuntimeException('Expected explicit single enrollment');
        }
        $enabled = true;
    } elseif ($enabled && $hooks) {
        $affected = [];
        foreach (array_unique($hooks) as $hook) {
            $scope = $hook === 'item' ? 'item' : 'shipping';
            if ($state['last'][$scope] !== $view[$scope]) {
                $state['last'][$scope] = $view[$scope];
                $affected[] = $scope === 'item' ? 'UTC' : 'shipping';
            }
        }
        if ($affected) {
            $event = ['revision'=>++$state['rev'], 'refresh'=>$affected];
            if (!update_option('ow_lab_relay', $state, false)) throw new RuntimeException('Lost revision');
        }
    }
    return compact('enabled','hooks','event','view','start') + ['stop'=>time()] + ($extra ? compact('hint','control') : []);
}
