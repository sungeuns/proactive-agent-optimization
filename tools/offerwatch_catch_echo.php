<?php
/** Optional Store API probe for one public request. Contains no authentication secret. */
declare(strict_types=1);

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if (!defined('ABSPATH')) return;

final class OfferWatch_Echo {
    public static function register(array $approved): bool {
        if (!$approved || count($approved)>100 || PHP_INT_SIZE<8
            || !function_exists('woocommerce_store_api_register_endpoint_data')
            || !class_exists(ProductSchema::class)) return false;
        $seen=[];
        foreach ($approved as $id=>$sku) {
            if (!is_int($id) || $id<1 || !is_string($sku) || $sku==='0'
                || !preg_match('/^[A-Za-z0-9_.-]{1,64}$/D',$sku) || isset($seen[strtolower($sku)])) return false;
            $seen[strtolower($sku)]=true;
        }
        $is_read=static fn($r)=>$r instanceof WP_REST_Request && $r->get_method()==='GET'
            && $r->get_route()==='/wc/store/v1/products';
        $active=null;
        $ok=woocommerce_store_api_register_endpoint_data([
            'endpoint'=>ProductSchema::IDENTIFIER,'namespace'=>'offerwatch_echo','schema_type'=>ARRAY_A,
            'schema_callback'=>static fn()=>['check'=>['type'=>'string','readonly'=>true,'context'=>['view']]],
            'data_callback'=>static function ($p) use ($approved,&$active): array {
                // Render only with a real product, never stamp a whole stored response.
                if (!$active || get_current_user_id() || $_COOKIE || $_POST
                    || !$p instanceof WC_Product_Simple || $p->get_type()!=='simple'
                    || $p->get_status('edit')!=='publish' || $p->get_catalog_visibility('edit')!=='visible'
                    || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0) return [];
                $id=$p->get_id();
                if (!isset($approved[$id]) || $approved[$id]!==$p->get_sku('edit')
                    || $p->get_sku()!==$approved[$id]) return [];
                $post=get_post($id);
                if (!$post instanceof WP_Post || $post->post_type!=='product'
                    || $post->post_status!=='publish' || $post->post_password!=='') return [];
                return ['check'=>$active];
            }
        ]);
        if ($ok!==true) return false;
        add_filter('rest_request_before_callbacks',static function($data,$handler,$r) use (&$active,$is_read) {
            $active=null;
            if (!$is_read($r) || $data!==null || get_current_user_id() || $_COOKIE || $_POST
                || isset($_SERVER['HTTP_AUTHORIZATION']) || isset($_SERVER['HTTP_CART_TOKEN'])) return $data;
            foreach (['authorization','cart-token','cookie','nonce','x-wp-nonce'] as $field) {
                if ($r->get_header($field)!==null) return $data;
            }
            $value=$r->get_header('x-offerwatch-check');
            if (is_string($value) && preg_match('/^[0-9a-f]{32}$/D',$value)) $active=$value;
            return $data;
        },10,3);
        add_filter('rest_request_after_callbacks',static function($data) use (&$active) {
            $active=null;
            return $data;
        });
        add_filter('rest_post_dispatch',static function($response,$server,$r) use ($is_read) {
            if ($is_read($r) && $r->get_header('x-offerwatch-check')!==null && $response instanceof WP_REST_Response) {
                // A shipping rule can change before the next product edit.
                $headers=$response->get_headers();
                foreach (array_keys($headers) as $name) {
                    if (in_array(strtolower((string)$name),['last-modified','etag','cache-control'],true)) unset($headers[$name]);
                }
                $headers['Cache-Control']='private, no-store';
                $response->set_headers($headers);
            }
            return $response;
        },100,3);
        return true;
    }
}
