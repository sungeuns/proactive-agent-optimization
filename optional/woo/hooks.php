<?php
/** Inspect real scheduled-sale handlers and product.updated eligibility offline. */

function ow_sale_job(int $id, string $edge): array {
    $hook = "wc_product_{$edge}_scheduled_sale";
    $ids = as_get_scheduled_actions([
        'hook' => $hook, 'args' => ['product_id' => $id], 'group' => 'woocommerce-sales',
        'status' => ActionScheduler_Store::STATUS_PENDING, 'per_page' => 2,
    ], 'ids');
    if (count($ids) !== 1) {
        throw new RuntimeException('Expected exactly one pending sale job');
    }
    $action = ActionScheduler::store()->fetch_action($ids[0]);
    return [$ids[0], $action->get_schedule()->get_date()->getTimestamp()];
}

function ow_sale_seed(): array {
    update_option('woocommerce_currency', 'KRW');
    $start = time() + 7;
    $duration = 12;
    $scheduled = [];
    foreach (['prompt', 'late', 'missed'] as $key) {
        $sku = 'OW-HOOK-' . strtoupper($key);
        if (wc_get_product_id_by_sku($sku)) {
            throw new RuntimeException('Expected a fresh lab');
        }
        $p = new WC_Product_Simple();
        $p->set_sku($sku);
        $p->set_name($sku);
        $p->set_status('publish');
        $p->set_virtual(true);
        $p->set_tax_status('none');
        $p->set_regular_price('150000');
        $p->set_sale_price('85000');
        $p->set_price('150000');
        $p->set_date_on_sale_from($start);
        $p->set_date_on_sale_to($start + $duration);
        $id = $p->save();
        foreach (['start', 'end'] as $edge) {
            [, $due] = ow_sale_job($id, $edge);
            $scheduled[$key][$edge] = $due - $start;
        }
    }
    return compact('start', 'duration', 'scheduled');
}

function ow_sale_view(int $id, int $start): array {
    $p = new WC_Product_Simple($id);
    return [
        'elapsed' => time() - $start,
        'price' => (int) $p->get_price('edit'),
        'on_sale' => $p->is_on_sale(),
    ];
}

function offerwatch_hooks(array $input): array {
    require_once __DIR__ . '/patch.php';
    offerwatch_patch_guard();
    $phase = $input['phase'] ?? '';
    if ($phase === 'seed') {
        return ow_sale_seed();
    }
    $plan = [
        'unrelated' => ['prompt', []],
        'early' => ['prompt', []],
        'prompt_start' => ['prompt', ['start']],
        'duplicate' => ['prompt', []],
        'late_start' => ['late', ['start']],
        'prompt_end' => ['prompt', ['end']],
        'late_end' => ['late', ['end']],
        'missed' => ['missed', ['start', 'end']],
    ];
    if (!isset($plan[$phase])) {
        throw new RuntimeException('Unknown sale control');
    }
    [$key, $edges] = $plan[$phase];
    $id = (int) wc_get_product_id_by_sku('OW-HOOK-' . strtoupper($key));
    $p = wc_get_product($id);
    if (!$id || !$p || !$p->get_date_on_sale_from('edit') || !$p->get_date_on_sale_to('edit')) {
        throw new RuntimeException('Missing scheduled test item');
    }
    $start = $p->get_date_on_sale_from('edit')->getTimestamp();
    $before = ow_sale_view($id, $start);
    $updates = [];
    $eligible = [];
    $callbacks = [];
    $completed = [];

    // Use native topic mapping and process() checks, with no persisted webhook,
    // URL, enqueue(), delivery worker, or call to deliver().
    $topic = new WC_Webhook();
    $topic->set_topic('product.updated');
    $topic->set_status('active');
    $mapping = $topic->get_hooks();
    if ($topic->get_id() || $topic->get_delivery_url() || !$mapping
        || !remove_action('woocommerce_webhook_process_delivery', 'wc_webhook_process_delivery', 10)
        || has_action('woocommerce_webhook_process_delivery')) {
        throw new RuntimeException('Expected a detached delivery handler');
    }
    foreach ($mapping as $hook) {
        add_action($hook, [$topic, 'process']);
    }
    add_action('woocommerce_webhook_process_delivery', static function ($object, $arg) use ($topic, $id, $start, &$eligible) {
        if ($object !== $topic || (int) $arg !== $id) {
            throw new RuntimeException('Unexpected webhook observation');
        }
        $eligible[] = [
            'elapsed' => time() - $start,
            'stored_price' => (int) get_post_meta($id, '_price', true),
        ];
    }, 10, 2);
    add_action('woocommerce_update_product', static function ($product_id, $product) use ($id, $start, &$updates) {
        if ((int) $product_id === $id) {
            $updates[] = [
                'elapsed' => time() - $start,
                'object_price' => (int) $product->get_price('edit'),
                'stored_price' => (int) get_post_meta($id, '_price', true),
            ];
        }
    }, 9, 2);
    foreach (['start', 'end'] as $edge) {
        add_action("wc_product_{$edge}_scheduled_sale", static function ($arg) use ($edge, $id, $start, &$callbacks) {
            if ((int) $arg !== $id) {
                throw new RuntimeException('Unexpected sale item');
            }
            $callbacks[] = ['edge' => $edge] + ow_sale_view($id, $start);
        }, 100);
    }
    if ($phase === 'unrelated') {
        foreach (['first text edit', 'second text edit'] as $description) {
            $p->set_description($description);
            $p->save();
        }
    } elseif ($phase === 'early' || $phase === 'duplicate') {
        // Explicit safety controls. Do not consume pending scheduler jobs.
        do_action('wc_product_start_scheduled_sale', $id);
        do_action('wc_product_end_scheduled_sale', $id);
    }
    foreach ($edges as $edge) {
        [$action_id, $due] = ow_sale_job($id, $edge);
        if (time() < $due) {
            throw new RuntimeException('Too early to run a pending job');
        }
        ActionScheduler::runner()->process_action($action_id, 'Offline lab');
        if (ActionScheduler::store()->get_status($action_id) !== ActionScheduler_Store::STATUS_COMPLETE) {
            throw new RuntimeException('Sale job did not complete');
        }
        $completed[] = $edge;
    }
    if (!empty($GLOBALS['wc_queued_webhooks']) || did_action('woocommerce_webhook_delivery')
        || as_has_scheduled_action('woocommerce_deliver_webhook_async')) {
        throw new RuntimeException('Unexpected delivery path');
    }
    wp_cache_flush();
    $after = ow_sale_view($id, $start);
    return compact('mapping', 'before', 'callbacks', 'updates', 'eligible', 'completed', 'after');
}
