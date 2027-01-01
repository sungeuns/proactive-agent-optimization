<?php
// Temporary local CLI fixture. No changes to front-end handlers or REST prices.
if (PHP_SAPI!=='cli'||!defined('ABSPATH')||WP_HOME!=='http://offerwatch.invalid'
    ||!WP_HTTP_BLOCK_EXTERNAL||!DISABLE_WP_CRON||getcwd()!==getenv('OW_LAB')
    ||ABSPATH!==getcwd().'/wordpress/'||DB_HOST!=='localhost:'.getcwd().'/store.sock'
    ||($GLOBALS['role']??null)!=='cartlink'||($GLOBALS['input']['action']??null)!=='basket') return;

add_action('wp_loaded',static function(){
    $input=$GLOBALS['input'];
    $id=wc_get_product_id_by_sku('CL-02');
    $p=$id?wc_get_product($id):new WC_Product_Simple();
    if (!$id) {
        $p->set_sku('CL-02');
        $p->set_name('Second');
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(4);
    }
    $p->set_status($input['status']);
    $p->set_regular_price((string)$input['amount']);
    $p->set_price((string)$input['amount']);
    if (!$p->save()||get_current_user_id()) exit(2);
    ow_reply([$p->get_id()]);
},500);
