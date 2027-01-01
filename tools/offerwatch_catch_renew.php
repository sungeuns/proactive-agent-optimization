<?php
/** Optional, public regular-price observations for approved simple products only. */
declare(strict_types=1);

use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if (!defined('ABSPATH')) return;

final class OfferWatch_Renew {
    public static function register(array $approved, array $regular): bool {
        if (!$approved || count($approved)>100 || count($regular)>count($approved)
            || PHP_INT_SIZE<8 || !function_exists('woocommerce_store_api_register_endpoint_data')
            || !class_exists(ProductSchema::class)) return false;
        $seen=[];
        foreach ($approved as $id=>$sku) {
            if (!is_int($id) || $id<1 || $id>9007199254740991 || !is_string($sku)
                || $sku==='0' || !preg_match('/^[a-zA-Z0-9_.-]{1,64}$/D',$sku)
                || isset($seen[strtolower($sku)])) return false;
            $seen[strtolower($sku)]=true;
        }
        $public=[];
        foreach ($regular as $sku=>$row) {
            if (!is_array($row) || count($row)!==4) return false;
            foreach (['id','unit','from_ms','to_ms'] as $k)
                if (!isset($row[$k]) || !is_int($row[$k]) || $row[$k]<1) return false;
            $a=$row['from_ms'];
            $b=$row['to_ms'];
            $unit=$row['unit'];
            $id=$row['id'];
            if (($approved[$id]??null)!==(string)$sku || $b<$a || $b>4102444800000
                || $b>$a+1000 || $unit>99999999999) return false;
            $public[$id]=['id'=>$id,'unit'=>$unit,'from_ms'=>$a,'to_ms'=>$b];
        }
        $active=null;
        $ok=woocommerce_store_api_register_endpoint_data([
            'endpoint'=>ProductSchema::IDENTIFIER,'namespace'=>'offerwatch_renew','schema_type'=>ARRAY_A,
            'schema_callback'=>static function (): array {
                $field=['type'=>'integer','readonly'=>true,'context'=>['view']];
                return array_fill_keys(['id','unit','from_ms','to_ms'],$field);
            },
            'data_callback'=>static function ($p) use ($approved,$public,&$active): array {
                if (!$active || get_current_user_id() || $_COOKIE || $_POST
                    || !$p instanceof WC_Product_Simple || $p->get_type()!=='simple'
                    || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0) return [];
                $id=$p->get_id();
                $r=$public[$id]??null;
                if (!$r || $approved[$id]!==$p->get_sku('edit') || $approved[$id]!==$p->get_sku()
                    || $r['to_ms']>=floor(microtime(true)*1000)) return [];
                $post=get_post($id);
                if (!$post instanceof WP_Post || $post->post_type!=='product'
                    || $post->post_status!=='publish' || $post->post_password!==''
                    || $p->get_status('edit')!=='publish'
                    || $p->get_catalog_visibility('edit')!=='visible'
                    || $p->get_stock_status('edit')!=='instock'
                    || !$p->is_in_stock() || !$p->is_purchasable() || !$p->has_enough_stock(1)
                    || $p->is_on_backorder(1) || !$p->is_on_sale()) return [];
                return $r;
            }
        ]);
        if ($ok!==true) return false;
        add_filter('rest_request_before_callbacks',static function($data,$handler,$r) use (&$active) {
            $active=null;
            if (!$r instanceof WP_REST_Request || $r->get_method()!=='GET'
                || $r->get_route()!=='/wc/store/v1/products' || $data!==null
                || get_current_user_id() || $_COOKIE || $_POST
                || isset($_SERVER['HTTP_AUTHORIZATION']) || isset($_SERVER['HTTP_CART_TOKEN'])) return $data;
            foreach (['authorization','cart-token','cookie','nonce','x-wp-nonce'] as $field)
                if ($r->get_header($field)!==null) return $data;
            $value=$r->get_header('x-offerwatch-check');
            if (is_string($value) && preg_match('/^[0-9a-f]{32}$/D',$value)) $active=$r;
            return $data;
        },10,3);
        add_filter('rest_request_after_callbacks',static function($data) use (&$active) {
            $active=null;
            return $data;
        },10,3);
        return true;
    }
}
