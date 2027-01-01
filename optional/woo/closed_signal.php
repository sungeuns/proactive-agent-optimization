<?php
/** Ephemeral WP CLI observer. Reattach on each synthetic request while enabled. */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id()) exit(1);
require_once __DIR__.'/zones.php';
offerwatch_patch_guard();

function ow_closed_signal(array $input): array {
    $op = $input['op'] ?? null;
    if (count($input) !== 1 || !in_array($op, ['start','before','after','near','same','item','stop'], true)) {
        throw new RuntimeException('Expected a fixed synthetic edit');
    }
    $id = wc_get_product_id_by_sku('UTC');
    $key = ow_zone_methods('KR')['free_shipping'];
    $state = get_option('ow_closed', ['enabled'=>false, 'rev'=>0]);
    if ($op === 'start') {
        if ($state['enabled']) throw new RuntimeException('Already enabled');
        $state = ['enabled'=>true, 'rev'=>0];
    } elseif ($op === 'stop') {
        $state['enabled'] = false;
    }
    $item = $shipping = 0;
    if ($state['enabled']) {
        add_action('woocommerce_update_product', static function ($changed) use ($id, &$item) {
            if ((int)$changed === $id) ++$item;
        });
        add_action("update_option_{$key}", static function () use (&$shipping) {
            ++$shipping;
        }, 10, 0);
    }
    $changed = false;
    if ($op === 'item') {
        // Positive control for the scoped product hook without touching the price.
        $p = new WC_Product_Simple($id);
        $p->set_description($p->get_description('edit') === 'A' ? 'B' : 'A');
        $p->save();
    } elseif (in_array($op, ['near','before','after','same'], true)) {
        $old = $next = get_option($key);
        if ($op === 'near' || $op === 'after') {
            $next['min_amount'] = $op === 'near' ? '99000' : '100000';
            $next['ignore_discounts'] = 'no';
        } elseif ($op === 'before') {
            $next['ignore_discounts'] = 'yes';
        }
        $changed = $old !== $next;
        if (update_option($key, $next) !== $changed || get_option($key) !== $next) {
            throw new RuntimeException('The synthetic setting was not saved');
        }
        if ($changed) WC_Cache_Helper::get_transient_version('shipping', true);
    }
    if ($shipping !== (int)($state['enabled'] && $changed)
        || $item !== (int)($state['enabled'] && $op === 'item')) {
        throw new RuntimeException('Unexpected WP callback count');
    }
    if ($item || $shipping) ++$state['rev'];
    update_option('ow_closed', $state, false);
    if (get_option('ow_closed') !== $state) throw new RuntimeException('Lost revision');
    $view = ow_zones(['op'=>'read','id'=>$id]);
    return [
        'rev'=>$state['rev'], 'item'=>(bool)$item, 'shipping'=>(bool)$shipping,
        'terms'=>$view['zones']['KR'], 'price'=>$view['price'], 'stock'=>$view['stock'],
        'price_html'=>(new WC_Product_Simple($id))->get_price_html(),
    ];
}
