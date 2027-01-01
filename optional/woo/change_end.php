<?php
/** Fixed mutations and observations only in bootstrap.php's disposable guest store. */
require_once __DIR__.'/patch.php';
require_once __DIR__.'/start_fields.php';
require_once __DIR__.'/fixture.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() !== 0) exit(1);

function ow_end_products(): array {
    $items = [];
    foreach (['END-EXTEND','END-SHORTEN','END-KEEP','END-CANCEL','END-HIGH'] as $sku) {
        $item = wc_get_product(wc_get_product_id_by_sku($sku));
        if (!$item || !$item->is_type('simple') || $item->get_sku() !== $sku ||
            $item->get_regular_price() !== '150000' || !$item->is_visible()) {
            throw new RuntimeException('Missing synthetic simple product');
        }
        $items[$sku] = $item;
    }
    return $items;
}

function ow_end_read(WC_Product $product, bool $price_audit): array {
    $id = $product->get_id();
    $page = ow_page($id);
    [$status, $store] = ow_sf_route('/wc/store/v1/products/'.$id);
    if ($status !== 200 || $store['id'] !== $id || get_current_user_id() !== 0) {
        throw new RuntimeException('Expected a public Store API item');
    }
    $jobs = as_get_scheduled_actions([
        'hook'=>'wc_product_end_scheduled_sale', 'args'=>['product_id'=>$id],
        'group'=>'woocommerce-sales', 'status'=>ActionScheduler_Store::STATUS_PENDING,
        'per_page'=>-1,
    ]);
    $due = [];
    foreach ($jobs as $job) $due[] = $job->get_schedule()->get_date()->getTimestamp();
    $result = [
        'id'=>$id, 'stored'=>ow_sf_snapshot($product), 'scheduled'=>$due,
        'html'=>$page['html'], 'ld'=>$page['schema'], 'store'=>$store,
    ];
    if ($price_audit) {
        $result['price_audit'] = ['edit'=>(int)$product->get_price('edit'), 'view'=>(int)$product->get_price()];
    }
    return $result;
}

function ow_change_end(array $input): array {
    $op = $input['op'] ?? '';
    $items = ow_end_products();
    if ($op === 'read') {
        $audit = ($input['price_audit'] ?? false) === true;
        return array_map(static fn($p)=>ow_end_read($p, $audit), $items);
    }
    $old = $input['old'] ?? null;
    if (!is_int($old) || abs(time()-$old) > 120 ||
        !in_array($op, ['open','revise','tick','again'], true)) {
        throw new RuntimeException('Invalid stage or cutoff');
    }
    $props = $saves = [];
    add_action('woocommerce_product_object_updated_props',
        static function ($product, $updated) use (&$props) {
            $props[$product->get_sku()][] = array_values($updated);
        }, 10, 2);
    add_action('woocommerce_update_product',
        static function ($id, $product) use (&$saves) {
            $saves[$product->get_sku()][] = ow_sf_snapshot($product);
        }, 10, 2);

    if ($op === 'tick') {
        wc_scheduled_sales();
    } elseif ($op === 'again') {
        $p = $items['END-EXTEND'];
        $p->set_sale_price('100000');
        $p->set_date_on_sale_from(time()-1);
        $p->set_date_on_sale_to(time()+60);
        $p->save();
    } else {
        foreach ($items as $sku=>$p) {
            if ($op === 'open') {
                $p->set_sale_price($sku === 'END-HIGH' ? '120000' : '100000');
                $p->set_date_on_sale_from($old-90);
                $p->set_date_on_sale_to($old);
            } elseif ($sku === 'END-CANCEL') {
                $p->set_sale_price('');
                $p->set_date_on_sale_from(null);
                $p->set_date_on_sale_to(null);
            } else {
                $p->set_date_on_sale_to($old + match ($sku) {
                    'END-KEEP'=>0, 'END-SHORTEN'=>-15, default=>15,
                });
            }
            $p->save();
        }
    }
    return ['updated_props'=>(object)$props, 'update_product'=>(object)$saves];
}
