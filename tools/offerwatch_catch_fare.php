<?php
/** Optional public hint for a reviewed country-wide Korean guest rate. No cart operations. */
declare(strict_types=1);
use Automattic\WooCommerce\StoreApi\Schemas\V1\ProductSchema;

if (!defined('ABSPATH')) return;

final class OfferWatch_Fare {
    private static function won($value): ?int {
        return is_string($value) && preg_match('/^(0|[1-9][0-9]{0,10})(?:\.0+)?$/D',$value)
            ? (int)$value : null;
    }
    private static function rules(): ?array {
        if (!wc_shipping_enabled() || !isset(WC()->countries->get_shipping_countries()['KR'])
            || get_woocommerce_currency()!=='KRW' || wc_get_price_decimals()!==0
            || get_option('woocommerce_shipping_hide_rates_when_free')!=='yes') return null;
        $zones=array_values(WC_Shipping_Zones::get_zones());
        if (count($zones)!==1) return null;
        $zone=new WC_Shipping_Zone($zones[0]['zone_id']);
        $where=array_values($zone->get_zone_locations());
        $methods=$zone->get_shipping_methods(true);
        if (count($methods)!==2 || count($where)!==1 || $where[0]->type!=='country'
            || $where[0]->code!=='KR') return null;
        $fee=$minimum=null;
        foreach ($methods as $m) {
            $cfg=get_option($m->get_instance_option_key());
            if (!is_array($cfg)) return null;
            if (get_class($m)==='WC_Shipping_Flat_Rate') {
                if (array_diff(array_keys($cfg),['title','tax_status','type','cost'])
                    || ($cfg['type']??null)!=='order' || ($cfg['tax_status']??null)!=='none') return null;
                $fee=self::won($cfg['cost']??null);
            } elseif (get_class($m)==='WC_Shipping_Free_Shipping') {
                if (array_diff(array_keys($cfg),['title','requires','min_amount','ignore_discounts'])
                    || ($cfg['requires']??null)!=='min_amount'
                    || !in_array($cfg['ignore_discounts']??null,['yes','no'],true)) return null;
                $minimum=self::won($cfg['min_amount']??null);
            } else return null;
        }
        return $fee!==null && $minimum!==null ? [$fee,$minimum] : null;
    }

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
        return true===woocommerce_store_api_register_endpoint_data([
            'endpoint'=>ProductSchema::IDENTIFIER,'namespace'=>'offerwatch_fare','schema_type'=>ARRAY_A,
            'schema_callback'=>static fn()=>['kr_guest'=>['type'=>'integer','readonly'=>true,'context'=>['view']]],
            'data_callback'=>static function ($p) use ($approved): array {
                // Register once for a single public WordPress request. Never reuse across requests.
                static $read=false, $rates=null;
                if (get_current_user_id() || $_COOKIE || $_POST || isset($_SERVER['HTTP_AUTHORIZATION'])
                    || isset($_SERVER['HTTP_CART_TOKEN']) || !$p instanceof WC_Product_Simple
                    || $p->get_type()!=='simple' || $p->get_status('edit')!=='publish'
                    || $p->get_catalog_visibility('edit')!=='visible' || !$p->is_on_sale()
                    || !$p->is_in_stock() || !$p->is_purchasable() || !$p->has_enough_stock(1)
                    || $p->is_on_backorder(1) || $p->get_tax_status('edit')!=='none'
                    || $p->is_virtual() || $p->get_shipping_class_id()) return [];
                $id=$p->get_id();
                if (!isset($approved[$id]) || $approved[$id]!==$p->get_sku('edit')
                    || $p->get_sku()!==$approved[$id]) return [];
                $post=get_post($id);
                if (!$post instanceof WP_Post || $post->post_type!=='product'
                    || $post->post_status!=='publish' || $post->post_password!=='') return [];
                $unit=self::won($p->get_price('edit'));
                if (!$unit || $unit!==self::won($p->get_price()) || $unit!==self::won($p->get_sale_price('edit'))) return [];
                if (!$read) {
                    $read=true;
                    try {
                        $rates=self::rules();
                    } catch (Throwable $e) {
                        return [];
                    }
                }
                if (!$rates) return [];
                return ['kr_guest'=>$unit>=$rates[1]?0:$rates[0]];
            }
        ]);
    }
}
