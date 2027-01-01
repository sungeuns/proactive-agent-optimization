<?php
if (PHP_SAPI !== 'cli' || $role !== 'next_store' || !defined('ABSPATH') ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || get_current_user_id() ||
    wp_get_environment_type() !== 'local' || get_option('active_plugins') !== ['woocommerce/woocommerce.php']) exit(1);
require_once __DIR__.'/woo/patch.php';
require_once __DIR__.'/woo/fixture.php';
offerwatch_patch_guard();
$before = ow_page(11);
$offer=$before['schema']['offers'][0] ?? [];
$request = new WP_REST_Request('GET', '/wc/store/v1/products/11');
$response = rest_do_request($request);
if ($response->get_status()!==200) exit(1);
$d=json_decode(wp_json_encode(rest_get_server()->response_to_data($response,false)),true);
if (isset($input['api']) && $input['api']===true) ow_reply($d);
ow_reply(['sku'=>$d['sku'],'id'=>$d['id'],'unit'=>(int)$d['prices']['price'],
    'prices'=>array_intersect_key($d['prices'],array_flip(['price','currency_code','currency_minor_unit'])),
    'sale'=>$d['on_sale'],'html'=>$before['html'],'from'=>$offer['validFrom']??null,
    'until'=>$offer['validThrough']??null,'data'=>$d['extensions']['offerwatch-next']??null]);
