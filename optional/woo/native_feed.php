<?php
/** Measure native WordPress feeds on the disposable local catalogue. */
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || !WP_HTTP_BLOCK_EXTERNAL || get_current_user_id() !== 0) exit(1);

function ow_native_feed(array $input): array {
    global $wp_query;
    $product = wc_get_product(wc_get_product_id_by_sku('UTC'));
    if (!$product || !$product->is_type('simple')) throw new RuntimeException('Missing lab product');
    $op = $input['op'];
    if (in_array($op, ['sale', 'restore'], true)) {
        $product->set_sale_price($op === 'sale' ? '100000' : '');
        $product->set_price($op === 'sale' ? '100000' : $product->get_regular_price());
        return ['id'=>$product->save()];
    }
    if ($op === 'description') {
        $product->set_description('Visible description revised for this example.');
        return ['id'=>$product->save()];
    }
    if ($op === 'bury') {
        require_once __DIR__.'/fixture.php';
        $ids = [];
        for ($i = 0; $i < 12; ++$i) {
            $ids[] = ow_item(new WC_Product_Simple(), ['sku'=>'NEW-'.$i, 'price'=>160000+$i]);
        }
        return ['count'=>count(array_unique($ids))];
    }
    if ($op === 'article') {
        $id = wp_insert_post(['post_type'=>'post', 'post_title'=>'Example editorial note',
            'post_status'=>'publish', 'post_content'=>'Example article unrelated to the product.'], true);
        if (is_wp_error($id)) throw new RuntimeException('Could not add control article');
        return ['id'=>$id];
    }
    if ($op !== 'read' || !in_array($input['kind'], ['rss2', 'atom'], true)) {
        throw new RuntimeException('Unsupported feed');
    }
    $route = match ($input['scope']) {
        'site' => [],
        'head' => ['post_type'=>'product'],
        'second' => ['post_type'=>'product', 'paged'=>'2'],
        'modified' => ['post_type'=>'product', 'orderby'=>'modified'],
        default => throw new RuntimeException('Unsupported fixture route'),
    };
    $_GET = $_REQUEST = ['feed'=>$input['kind']] + $route;
    $_SERVER['QUERY_STRING'] = http_build_query($_GET);
    $_SERVER['REQUEST_URI'] = '/?'.$_SERVER['QUERY_STRING'];
    if (isset($input['etag'])) {
        if (!preg_match('/^"[0-9a-f]{32}"$/D', $input['etag'])) throw new RuntimeException('Invalid fixture validator');
        $_SERVER['HTTP_IF_NONE_MATCH'] = $input['etag'];
    }
    $headers = [];
    add_filter('wp_headers', static function ($source) use (&$headers) {
        $headers = array_intersect_key($source, array_flip(['Last-Modified', 'ETag', 'Content-Type']));
        return $source;
    }, PHP_INT_MAX);
    // WP stops the process after a conditional match. Capture that status in the CLI.
    add_filter('status_header', static function ($header, $status) {
        if ($status === 304) ow_reply(['status'=>304]);
        if ($status !== 200) throw new RuntimeException('Unexpected feed status');
        return $header;
    }, PHP_INT_MAX, 2);
    wp();
    if (!is_feed() || is_comment_feed() || get_query_var('feed') !== $input['kind'] || count($headers) !== 3) {
        throw new RuntimeException('Expected WordPress feed');
    }
    $entries = wp_list_pluck($wp_query->posts, 'ID');
    ob_start();
    do_feed();
    $body = ob_get_clean();
    return ['status'=>200, 'body'=>$body, 'headers'=>$headers, 'ids'=>$entries,
        'limit'=>(int)get_option('posts_per_rss'), 'price'=>(int)$product->get_price(),
        'stock'=>$product->is_in_stock(), 'sale'=>$product->is_on_sale(),
        'guid'=>get_the_guid($product->get_id()),
        'permalink'=>get_permalink($product->get_id()),
        'modified'=>(int)$product->get_date_modified()->getTimestamp()];
}
