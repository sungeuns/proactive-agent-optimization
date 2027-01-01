<?php
// Only the disposable CLI store, no external WordPress site.
require_once __DIR__.'/woo/patch.php';
offerwatch_patch_guard();
if (!WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0 || !get_option('ow_methods')
    || get_woocommerce_currency() !== 'KRW' || wc_get_price_decimals() !== 0
    || count($input['items'])!==5) throw new RuntimeException('Unexpected lab');
$write = $input['write'] === true;
$rows = [];
foreach ($input['items'] as $row) {
    $sku=$row['sku'];
    if (!preg_match('/^[AB][0-4]$/D',$sku) || !is_int($row['price']) ||
        $row['price'] < 94000 || $row['price'] > 110000) throw new RuntimeException('Unexpected row');
    $p=wc_get_product(wc_get_product_id_by_sku($sku));
    if (!$p || !$p->is_type('simple') || $p->get_sku()!==$sku) throw new RuntimeException('Missing item');
    if ($write) {
        $sale=$sku!=='B2' && $row['price']<110000;
        $p->set_regular_price((string)($sale ? 110000 : $row['price']));
        $p->set_sale_price($sale ? (string)$row['price'] : '');
        $p->set_price((string)$row['price']);
        $p->set_stock_status($row['stock']?'instock':'outofstock');
        $p->save();
    } else {
        $response=rest_do_request(new WP_REST_Request('GET','/wc/store/v1/products/'.$p->get_id()));
        if ($response->get_status()!==200) throw new RuntimeException('Missing product');
        $data=json_decode(wp_json_encode($response->get_data()), true, 64, JSON_THROW_ON_ERROR);
        if ($data['sku']!==$sku || $data['prices']['currency_code']!=='KRW' || $data['prices']['currency_minor_unit']!==0)
            throw new RuntimeException('Unexpected store terms');
        $rows[]=['id'=>$data['sku'],'price'=>$data['prices']['price'],'sale'=>$data['on_sale'],
                 'stock'=>$data['is_in_stock'],'html'=>$p->get_price_html()];
    }
}
ow_reply($write?['saved'=>5]:$rows);
