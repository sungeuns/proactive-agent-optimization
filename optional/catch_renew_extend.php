<?php
// Only loaded by our private, disposable Store API router after its key and route checks.
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;
if (PHP_SAPI!=='cli-server' || !defined('ABSPATH') || ABSPATH!==getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() || WC_VERSION!=='11.4.1'
    || wp_get_environment_type()!=='local' || ($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1'
    || !getenv('OW_LAB_KEY') || !hash_equals(getenv('OW_LAB_KEY'),$_SERVER['HTTP_X_OW_LAB']??'')
    || ($_SERVER['REQUEST_METHOD']??'')!=='GET' || !preg_match('~^products(/[1-9][0-9]*)?$~D',$path)
    || !preg_match('~^/tmp/ow-wc-[a-z0-9_]+$~D',getenv('OW_LAB'))) exit(1);
if (woocommerce_store_api_register_endpoint_data([
    'endpoint'=>ProductSchema::IDENTIFIER,
    'namespace'=>'ow_lab',
    'schema_type'=>ARRAY_A,
    'schema_callback'=>static fn()=>['can_add_one'=>['type'=>'boolean','readonly'=>true,'description'=>'One simple stock unit after other holds.']],
    'data_callback'=>static function($p) {
        if (!$p instanceof WC_Product_Simple || !preg_match('/^WX-1(0[1-9]|1[0-6])$/D',$p->get_sku())
            || !$p->is_type('simple') || $p->get_status()!=='publish' || !$p->managing_stock()
            || $p->get_stock_quantity()!==1 || $p->backorders_allowed() || $p->is_sold_individually()) return [];
        return ['can_add_one'=>$p->is_purchasable() && $p->is_in_stock() && $p->get_stock_quantity()>wc_get_held_stock_quantity($p)];
    }
])!==true) throw new RuntimeException('No lab extension');
