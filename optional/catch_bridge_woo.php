<?php
// Only the locked, disposable WP-CLI fixture can include this file.
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if ( PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock'
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || 'local' !== wp_get_environment_type() || get_current_user_id() || $_POST || $_GET || $_COOKIE
    || !preg_match('~^/tmp/ow-wc-[A-Za-z0-9_-]+$~D', getenv('OW_LAB'))
    || getcwd() !== getenv('OW_LAB').'/wordpress' || time() >= OFFERWATCH_CHANGES['until']
    || array_values(OFFERWATCH_CHANGES['items']) !== ['SKU0000','SKU0001']
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || !WC()->cart->is_empty() || WC()->session->has_session() ) exit(2);

function ow_b_check($ok): void {
    if (!$ok) throw new RuntimeException();
}
function ow_b_write(): array {
    [$anchor,$fee,$lines] = json_decode(file_get_contents(getenv('OW_LAB').'/bridge-local.json'),true,8,JSON_THROW_ON_ERROR);
    ow_b_check(abs($anchor-time()) < 300 && in_array($fee,[4000,7000],true) && count($lines) === 2);
    $manager = get_user_by('login','lead-manager');
    ow_b_check($manager && user_can($manager,'manage_woocommerce'));
    wp_set_current_user($manager->ID);
    $methods = get_option('ow_methods');
    update_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings',[
        'title'=>'Fixed','cost'=>(string)$fee,'tax_status'=>'none','type'=>'order'
    ]);
    WC_Cache_Helper::get_transient_version('shipping', true);
    // Separate automatic observer, with no access to the merchant's choice of episode.
    add_action('woocommerce_after_product_object_save', static function ($product) {
        $id = $product->get_id();
        ow_b_check(isset(OFFERWATCH_CHANGES['items'][$id]));
        $key = 'ow_bridge_phase_'.$id;
        [$old,$count] = get_option($key, [false,0]);
        $live = $product->is_on_sale();
        update_option($key,[$live,$count + (int)($live && !$old)],false);
    });
    $result = [];
    foreach (OFFERWATCH_CHANGES['items'] as $id=>$sku) {
        $line = array_shift($lines);
        if ($line === null) continue;
        [$amount,$start,$end,$stock,$episode] = $line;
        ow_b_check(in_array($amount,[95000,96000,120000],true) && in_array($start,[-120,-60],true)
            && in_array($end,[360,600,900],true) && is_bool($stock)
            && in_array($episode,['E1','E2',''],true));
        $p = wc_get_product($id);
        ow_b_check($p instanceof WC_Product_Simple && $sku === $p->get_sku());
        $sale = $amount < 120000;
        $p->set_regular_price('120000');
        $p->set_date_on_sale_from($sale ? $anchor+$start : null);
        $p->set_date_on_sale_to($sale ? $anchor+$end : null);
        $p->set_sale_price($sale ? (string)$amount : '');
        $p->set_price((string)$amount);
        $p->set_stock_status($stock ? 'instock' : 'outofstock');
        $p->update_meta_data('_ow_bridge_episode',$episode);
        ow_b_check($p->save()===$id);
        $result[] = [$sku,$p->get_price(),$p->is_on_sale()];
    }
    return $result;
}
function ow_b_public($extend): array {
    if ($extend) {
        woocommerce_store_api_register_endpoint_data([
            'endpoint'=>ProductSchema::IDENTIFIER, 'namespace'=>'ow-trial',
            'data_callback'=>static function ($p) {
                if (!isset(OFFERWATCH_CHANGES['items'][$p->get_id()])) return [];
                $id = $p->get_meta('_ow_bridge_episode', true);
                return [
                    'episode'=>$id,
                    'start'=>(int)$p->get_date_on_sale_from()?->getTimestamp(),
                    'end'=>(int)$p->get_date_on_sale_to()?->getTimestamp()
                ];
            },
            'schema_callback'=>static function () {
                $read = ['readonly'=>true,'context'=>['view']];
                return ['episode'=>$read+['type'=>'string'], 'start'=>$read+['type'=>'integer'], 'end'=>$read+['type'=>'integer']];
            },
            'schema_type'=>ARRAY_A,
        ]);
    }
    $request = new WP_REST_Request('GET','/wc/store/v1/products');
    $request->set_query_params(['include'=>array_keys(OFFERWATCH_CHANGES['items']),'per_page'=>2,'orderby'=>'id','order'=>'asc']);
    $res = rest_do_request($request);
    ow_b_check($res->get_status()===200 && !get_current_user_id() && count($res->get_data())===2);
    $body = wp_json_encode($res->get_data());
    return ['body'=>$body, 'at'=>time()];
}
function ow_b_pages(): array {
    global $product;
    $r = [];
    foreach (OFFERWATCH_CHANGES['items'] as $id=>$sku) {
        $product = wc_get_product($id);
        $schema = new WC_Structured_Data();
        $schema->generate_product_data($product);
        ob_start();
        woocommerce_template_single_price();
        $r[] = [ob_get_clean(), $schema->get_structured_data(['product']), get_option('ow_bridge_phase_'.$id)];
    }
    return $r;
}
function ow_b_run($op): array {
    return match($op) {
        'write'=>ow_b_write(),
        'native','extended'=>ow_b_public($op==='extended'),
        'pages'=>ow_b_pages(),
    };
}
