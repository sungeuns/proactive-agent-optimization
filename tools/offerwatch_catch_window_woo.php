<?php
/** Local WP-CLI helper, no endpoint, scheduler, file or output side effects. */
declare(strict_types=1);
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')) {
    return;
}

final class OfferWatch_Check_Windows {
    private static function check(bool $ok): void {
        if (!$ok) {
            throw new RuntimeException('No approved schedule.');
        }
    }

    private static function pending(int $id, string $edge, int $at): void {
        $jobs = as_get_scheduled_actions([
            'hook' => "wc_product_{$edge}_scheduled_sale",
            'group' => 'woocommerce-sales',
            'args' => ['product_id' => $id],
            'status' => ActionScheduler_Store::STATUS_PENDING,
            'per_page' => 2,
        ], 'ids');
        self::check(count($jobs) === 1);
        $job = ActionScheduler::store()->fetch_action($jobs[0]);
        self::check($job->get_schedule()->get_date()->getTimestamp() === $at);
    }

    public static function export(array $selection): string {
        self::check(PHP_SAPI === 'cli' && defined('WP_CLI') && WP_CLI === true
            && PHP_INT_SIZE === 8 && current_user_can('manage_woocommerce')
            && array_is_list($selection) && count($selection) >= 1 && count($selection) <= 100);
        $out = [];
        $seen = [];
        $first = PHP_INT_MAX;
        foreach ($selection as $item) {
            self::check(is_array($item) && count($item) === 3 && ($item['approved'] ?? null) === true
                && is_int($item['id'] ?? null) && $item['id'] > 0
                && is_string($item['sku'] ?? null) && preg_match('/^[A-Za-z0-9_.-]{1,64}$/D', $item['sku']) === 1);
            $id = $item['id'];
            $sku = $item['sku'];
            self::check(!isset($seen[strtolower($sku)]) && current_user_can('edit_post', $id));
            $seen[strtolower($sku)] = true;
            $post = get_post($id);
            self::check($post instanceof WP_Post && $post->post_type === 'product'
                && $post->post_status === 'publish' && $post->post_password === ''
                && wc_get_product_id_by_sku($sku) === $id);
            $p = wc_get_product($id);
            self::check($p instanceof WC_Product_Simple && $p->get_type() === 'simple'
                && $p->get_sku('edit') === $sku && $p->get_status('edit') === 'publish'
                && $p->get_catalog_visibility('edit') === 'visible' && $p->get_stock_status('edit') === 'instock'
                && $p->has_enough_stock(1) && !$p->is_on_backorder(1));
            $sale = $p->get_sale_price('edit');
            $regular = $p->get_regular_price('edit');
            self::check(is_numeric($sale) && is_numeric($regular)
                && (float)$sale > 0 && (float)$sale < (float)$regular);
            $start = $p->get_date_on_sale_from('edit')?->getTimestamp();
            $end = $p->get_date_on_sale_to('edit')?->getTimestamp();
            self::check(is_int($start) && is_int($end) && $start > time()
                && $end > $start && $end <= 9007199254740);
            self::pending($id, 'start', $start);
            self::pending($id, 'end', $end);
            $first = min($first, $start);
            $out[] = ['sku'=>$sku, 'start_ms'=>$start * 1000, 'end_ms'=>$end * 1000];
        }
        usort($out, static fn($a, $b) => strcmp($a['sku'], $b['sku']));
        self::check(time() < $first);
        return json_encode($out, JSON_THROW_ON_ERROR);
    }
}
