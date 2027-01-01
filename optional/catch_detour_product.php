<?php
// Single-product fixture, loaded only inside the isolated WP-CLI guest.
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if ( PHP_SAPI !== 'cli' || !defined('WP_CLI') || !WP_CLI || !defined('OFFERWATCH_CHANGES')
    || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || 'local' !== wp_get_environment_type() || get_current_user_id()
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getenv('OW_LAB').'/store.sock' ) {
    exit(2);
}

function ow_detour_product(string $op, string $lab): array {
    $sku = 'SKU0000';
    $id = wc_get_product_id_by_sku($sku);
    $p = wc_get_product($id);
    $post = get_post($id);
    $file = $lab.'/observations.json';
    $rows = json_decode(file_get_contents($file),true,8,JSON_THROW_ON_ERROR);
    $methods = get_option('ow_methods');
    $cost = get_option('woocommerce_flat_rate_'.$methods['flat_rate'].'_settings')['cost'];
    $last = end($rows);
    if ( !($p instanceof WC_Product_Simple) || ($id !== array_search($sku,OFFERWATCH_CHANGES['items'],true))
        || $p->get_sku() !== $sku || !$post || $post->post_password !== '' || $post->post_status !== 'publish'
        || $p->get_catalog_visibility() !== 'visible' || !$p->is_in_stock() || !$p->is_purchasable()
        || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
        || (string)$last[2] !== $p->get_price() || (string)$last[3] !== $cost
        || $last[1] !== $p->get_date_on_sale_to()?->getTimestamp()*1000
        || $last[1] <= microtime(true)*1000 || !$rows || count($rows)>2 ) {
        return ['hold'];
    }
    $rows = array_slice($rows,str_ends_with($op,'pair') ? -2 : -1);
    $data = ['v'=>1,'sku'=>$sku,'scope'=>'KR-63122-1-KRW','rows'=>$rows];
    if ( str_starts_with($op,'html') ) {
        $html = $p->get_price_html().'<table data-offerwatch="1"><caption>SKU0000 · KR-63122-1-KRW</caption>';
        $html .= '<thead><tr><th>구분</th><th>저장 ms</th><th>종료 ms</th><th>상품가</th><th>배송비</th><th>총액</th></tr></thead><tbody>';
        foreach ($rows as $row) {
            $html .= '<tr><th>'.($row === $last ? '현재' : '직전').'</th>';
            foreach ([...$row,$row[2]+$row[3]] as $value) {
                if ( !is_int($value) ) throw new RuntimeException();
                $html .= '<td>'.$value.'</td>';
            }
            $html .= '</tr>';
        }
        return ['html',$html.'</tbody></table>'];
    }
    woocommerce_store_api_register_endpoint_data([
        'endpoint'=>ProductSchema::IDENTIFIER, 'namespace'=>'offerwatch-detour',
        'data_callback'=>static fn($product)=>$product->get_id() === $id ? $data : [],
        'schema_callback'=>static fn()=>[
            'v'=>['type'=>'integer','readonly'=>true,'context'=>['view']],
            'sku'=>['type'=>'string','readonly'=>true,'context'=>['view']],
            'scope'=>['type'=>'string','readonly'=>true,'context'=>['view']],
            'rows'=>['type'=>'array','readonly'=>true,'context'=>['view'],'items'=>['type'=>'array','items'=>['type'=>'integer']]],
        ],
        'schema_type'=>ARRAY_A
    ]);
    $res = rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$id));
    if ($res->get_status() !== 200) throw new RuntimeException();
    $body = wp_json_encode($res->get_data());
    $product = json_decode($body,true,64,JSON_THROW_ON_ERROR);
    if ($product['sku'] !== $sku || ($product['extensions']['offerwatch-detour'] ?? null) !== $data)
        throw new RuntimeException('Missing extension');
    return ['api',$body];
}
