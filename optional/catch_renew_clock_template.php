<?php
// Invoked only after the disposable WooCommerce shelf guard.
if ($input['op']==='template') {
    global $product;
    $id=get_option('shelf_ids')[$input['sku']];
    $GLOBALS['wp_query']=new WP_Query(['post_type'=>'product','p'=>$id]);
    shelf_need(have_posts());
    the_post();
    shelf_need($product->get_id()===$id);
    if ($input['time']) {
        add_filter('woocommerce_get_price_html',static function($s,$p) use($id) {
            if ($p->get_id()!==$id) return $s;
            $iso=wp_date(DATE_ATOM,$p->get_date_on_sale_to()->getTimestamp(),wp_timezone());
            return $s.' <time datetime="'.esc_attr($iso).'">'.esc_html($iso).'</time>';
        },100,2);
    }
    ob_start();
    wc_get_template_part('content','single-product');
    $body=ob_get_clean();
    $gen=new WC_Structured_Data();
    $gen->generate_product_data($product);
    ob_start();
    $gen->output_structured_data();
    $structured=ob_get_clean();
    shelf_need(str_contains($body,'class="cart"') && str_contains($structured,'application/ld+json'));
    ow_reply(['body'=>$body,'structured'=>$structured,'until'=>$product->get_date_on_sale_to()->getTimestamp()]);
}
