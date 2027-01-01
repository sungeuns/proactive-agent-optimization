<?php
// Example for the two explicitly approved products of this disposable store.
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
if (!defined('OW_FIELD_LAB') || !OW_FIELD_LAB || !defined('OFFERWATCH_CHANGES')
    || PHP_SAPI !== 'cli' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || wp_get_environment_type() !== 'local' || WP_HOME !== 'http://offerwatch.invalid'
    || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock') exit(2);

function ow_field_public($p): array {
    if (!$p instanceof WC_Product_Simple || get_current_user_id() || $_COOKIE || $_POST
        || isset($_SERVER['HTTP_AUTHORIZATION']) || OFFERWATCH_CHANGES['until'] <= time()
        || (OFFERWATCH_CHANGES['items'][$p->get_id()] ?? null) !== $p->get_sku()
        || $p->get_status() !== 'publish' || get_post($p->get_id())->post_password !== ''
        || $p->get_catalog_visibility() !== 'visible' || !$p->is_on_sale()
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0) return [];
    $episode = $p->get_meta('_ow_bridge_episode',true);
    $from = $p->get_date_on_sale_from()?->getTimestamp();
    $to = $p->get_date_on_sale_to()?->getTimestamp();
    if (!is_string($episode) || !preg_match('/^[A-Za-z0-9_.-]{1,64}$/D',$episode)
        || !$from || !$to || $from > time() || time() >= $to) return [];
    return ['episode'=>$episode, 'start'=>$from, 'end'=>$to];
}

if (OW_FIELD_META) add_action('wp_head',static function() {
    if (!is_product() || is_404()) return;
    $row = ow_field_public(wc_get_product(get_queried_object_id()));
    if (!$row) return;
    printf('<meta name="offerwatch-sale" content="%s" data-start="%d" data-end="%d">'."\n",
        esc_attr($row['episode']),$row['start'],$row['end']);
});

if (OW_FIELD_API) woocommerce_store_api_register_endpoint_data([
    'endpoint'=>ProductSchema::IDENTIFIER, 'namespace'=>'ow-field',
    'data_callback'=>'ow_field_public',
    'schema_callback'=>static function () {
        $read=['readonly'=>true,'context'=>['view']];
        return [
            'episode'=>$read+['type'=>'string'],
            'start'=>$read+['type'=>'integer'],
            'end'=>$read+['type'=>'integer'],
        ];
    },
    'schema_type'=>ARRAY_A,
]);
