<?php
// Prefix probe. Requires the lab-only guard and allowlist in the offer example.
if (!defined('OW_FIELD_LAB') || !OW_FIELD_LAB || PHP_SAPI!=='cli'
    || !function_exists('ow_field_public')) exit(2);
if (in_array($mode,['page-meta','page-extra'],true)) {
    add_action('wp_head',static function() {
        if (!is_product() || is_404()) return;
        $p=wc_get_product(get_queried_object_id());
        $f=ow_field_public($p);
        if (!$f) return;
        printf('<meta name="ow-preview" content="%s" data-sku="%s" data-start="%d" data-end="%d" data-price="%d" data-stock="%d" data-currency="KRW">'."\n",
            esc_attr($f['episode']),esc_attr($p->get_sku()),$f['start'],$f['end'],
            (int)$p->get_price(),(int)$p->is_in_stock());
    }, $mode==='page-extra'?0:10);
}
