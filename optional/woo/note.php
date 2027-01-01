<?php
/** Round-trip synthetic sale notices through WordPress storage and a guest WooCommerce shortcode. */
require_once __DIR__ . '/patch.php';
offerwatch_patch_guard();

function ow_note_seed(): array {
    if (wc_get_product_id_by_sku('Q') || username_exists('ow-note-manager')) {
        throw new RuntimeException('Use a fresh disposable store');
    }
    $admin = get_user_by('login', 'local-operator');
    wp_set_current_user($admin->ID);
    if (!current_user_can('create_users') || !current_user_can('publish_products')) {
        throw new RuntimeException('Missing fixture administrator');
    }
    $uid = wp_insert_user([
        'user_login' => 'ow-note-manager',
        'user_pass' => bin2hex(random_bytes(32)),
        'role' => 'shop_manager',
    ]);
    if (is_wp_error($uid) || !in_array('shop_manager', get_userdata($uid)->roles, true)) {
        throw new RuntimeException('Could not create test shop manager');
    }
    update_option('woocommerce_currency', 'KRW');
    update_option('woocommerce_price_num_decimals', '0');
    update_option('woocommerce_currency_pos', 'right');
    $product = new WC_Product_Simple();
    $product->set_name('Example Q');
    $product->set_sku('Q');
    $product->set_status('publish');
    $product->set_regular_price('700000');
    $product->set_tax_status('none');
    $id = $product->save();
    if (!$id) {
        throw new RuntimeException('Could not seed product');
    }
    return ['seeded' => true, 'id' => $id, 'sku' => 'Q', 'price' => 700000, 'currency' => 'KRW'];
}

/** Reject other content before the first update. Never rewrite accepted input. */
function ow_note_validate(string $snippet): void {
    if (trim($snippet) === '' || strlen($snippet) > 16384) {
        throw new RuntimeException('Expected a short synthetic note');
    }
    $markup = preg_replace_callback(
        '~<script type="application/ld\+json">([^<]*)</script>~',
        static function ($match) {
            $data = json_decode($match[1], true, 16, JSON_THROW_ON_ERROR);
            if (!is_array($data)) {
                throw new RuntimeException('Expected structured offer data');
            }
            return '';
        },
        $snippet
    );
    // Avoid editor blocks, embedded resources and executable shortcodes in this fixture.
    if ($markup === null || preg_match('~\[|\]|://|<(?!/?(?:main|article|section|div|aside|h[1-6]|p|span|b|strong|em|br|time)\b)|\s(?:on\w+|style|src|href)\s*=~i', $markup)) {
        throw new RuntimeException('Expected synthetic text, inline times or JSON-LD');
    }
}

function ow_note(array $input): array {
    if ($input === ['op' => 'seed']) {
        return ow_note_seed();
    }
    $actor = $input['actor'] ?? '';
    $snippets = $input['snippets'] ?? null;
    $reviews = array_key_exists('reviews', $input) ? $input['reviews'] : true;
    if (!is_bool($reviews)) {
        throw new RuntimeException('Expected a boolean review setting');
    }
    if (($input['op'] ?? '') !== 'render' || !in_array($actor, ['admin', 'manager'], true)
        || !is_array($snippets) || !array_is_list($snippets) || !count($snippets) || count($snippets) > 8) {
        throw new RuntimeException('Expected an author and a small panel of notices');
    }
    foreach ($snippets as $snippet) {
        if (!is_string($snippet)) {
            throw new RuntimeException('Expected a text snippet');
        }
        ow_note_validate($snippet);
    }
    $user = get_user_by('login', $actor === 'admin' ? 'local-operator' : 'ow-note-manager');
    $id = wc_get_product_id_by_sku('Q');
    if (!$user || !$id || !shortcode_exists('product_page') || get_woocommerce_currency() !== 'KRW') {
        throw new RuntimeException('Missing WooCommerce fixture');
    }
    // Use WooCommerce's product-level setting. The store-wide comments support
    // flag was already registered when WordPress initialized this request.
    wp_set_current_user($user->ID);
    if (!current_user_can('edit_post', $id)) {
        throw new RuntimeException('Cannot configure product reviews');
    }
    $product = new WC_Product_Simple($id);
    if ($product->get_reviews_allowed('edit') !== $reviews) {
        $product->set_reviews_allowed($reviews);
        $product->save();
    }
    $rows = [];
    foreach ($snippets as $snippet) {
        // set_current_user runs WordPress's own kses_init for each switch.
        wp_set_current_user($user->ID);
        $unfiltered = current_user_can('unfiltered_html');
        $kses = has_filter('content_save_pre', 'wp_filter_post_kses') !== false;
        if ($unfiltered === $kses || !current_user_can('edit_post', $id)) {
            throw new RuntimeException('Unexpected author filters or product permissions');
        }
        $updated = wp_update_post(wp_slash(['ID' => $id, 'post_content' => $snippet]), true);
        if (is_wp_error($updated) || $updated !== $id) {
            throw new RuntimeException('Product description did not save');
        }
        wp_set_current_user(0);
        clean_post_cache($id);
        $saved = get_post_field('post_content', $id, 'raw');
        $fresh = new WC_Product_Simple($id);
        if ($fresh->get_description('edit') !== $saved || $fresh->get_sku('edit') !== 'Q'
            || $fresh->get_status('edit') !== 'publish' || $fresh->get_price('edit') !== '700000') {
            throw new RuntimeException('Reloaded product differs from post');
        }
        // This shortcode runs content-single-product.php and the description tab.
        // It does not render a theme footer. Do not append a separate JSON-LD block.
        $html = do_shortcode('[product_page id="' . $id . '"]');
        if (!str_contains($html, 'Example Q') || !str_contains($html, 'id="tab-description"')) {
            throw new RuntimeException('Incomplete guest product template');
        }
        if ($fresh->get_reviews_allowed('edit') !== $reviews
            || str_contains($html, 'id="tab-reviews"') !== $reviews
            || str_contains($html, 'id="tab-title-reviews"') !== $reviews) {
            throw new RuntimeException('Review tab differs from product setting');
        }
        $rows[] = compact('saved', 'html');
    }
    return compact('actor', 'unfiltered', 'kses', 'reviews', 'rows') + ['route' => 'product_page'];
}
