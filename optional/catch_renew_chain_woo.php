<?php
// Appended to the private, CLI-only Clerk fixture in an ephemeral lab.
ck_need(ABSPATH === getenv('OW_LAB').'/wordpress/' && getcwd() === getenv('OW_LAB'));
function chain_read() {
    global $product, $post;
    $product = ck_product();
    $post = get_post($product->get_id());
    ck_need($product->is_visible() && $product->is_in_stock() && $product->is_purchasable());
    ob_start();
    woocommerce_template_single_title();
    woocommerce_template_single_price();
    echo wc_get_stock_html($product);
    $html = ob_get_clean();
    $builder = new WC_Structured_Data();
    $builder->generate_product_data($product);
    $offer = $builder->get_structured_data(['product']);
    $unit = (int)$product->get_price();
    $rate = get_option(get_option('ck_rates')[0]);
    ck_need($rate['type'] === 'order' && $rate['tax_status'] === 'none' && ctype_digit($rate['cost']));
    $shipping = (int)$rate['cost'];
    ck_need($offer['sku'] === 'Mug' && count($offer['offers']) === 1 &&
        $offer['offers'][0]['priceCurrency'] === 'KRW' &&
        (int)$offer['offers'][0]['price'] === $unit);
    return compact('html','offer','unit','shipping') + ['at'=>ck_now()];
}
ow_reply(match($input['op']){
    'setup' => ck_setup(),
    'change' => ck_change($input),
    'read' => chain_read(),
    'guest' => ck_guest('63122'),
    'close' => ck_close(),
});
