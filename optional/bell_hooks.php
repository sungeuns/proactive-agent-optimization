<?php
// Loaded by the temporary lab bootstrap only. Never write event data into a public directory.
if (PHP_SAPI!=='cli' || !defined('ABSPATH') || !WP_HTTP_BLOCK_EXTERNAL ||
    !DISABLE_WP_CRON || wp_get_environment_type()!=='local' ||
    ABSPATH!==getenv('OW_LAB').'/wordpress/' || DB_HOST!=='localhost:'.getenv('OW_LAB').'/store.sock' ||
    !defined('OW_BELL_TMP') || !preg_match('~^/tmp/ow-bell-[A-Za-z0-9_-]+$~D',OW_BELL_TMP)) exit(1);

function bell_now(): int { return (int)floor(microtime(true)*1000000); }
function bell_record(string $name): void {
    $GLOBALS['bell_events'][]=[$name,bell_now()];
}
function bell_setting(string $name): string {
    if ($name==='ow_bell_due') return 'deadline';
    if ($name==='ow_bell_packing') return 'packing';
    if (preg_match('/^woocommerce_(flat_rate|free_shipping)_[0-9]+_settings$/D',$name,$m)) return $m[1];
    return '';
}
function bell_effective(string $kind,$data) {
    if (!is_array($data)) return $kind==='packing'?0:null;
    return match ($kind) {
        'packing'=>empty($data['enabled'])?0:$data['cost'],
        'flat_rate'=>$data['cost']??null,
        'free_shipping'=>$data['min_amount']??null,
    };
}
function bell_saved(string $event,string $key,$old,$new): void {
    $kind=bell_setting($key);
    if (!$kind) return;
    bell_record($event.':'.$kind);
    if (bell_effective($kind,$old)!==bell_effective($kind,$new)) bell_record('effective:'.$kind);
}
function bell_init(int $seq,int $until): void {
    $GLOBALS['bell_events']=[];
    register_shutdown_function(static function() use ($seq) {
        $trace=OW_BELL_TMP.'/trace-'.$seq.'.json';
        file_put_contents($trace,json_encode(['events'=>$GLOBALS['bell_events'],'end'=>bell_now()],JSON_THROW_ON_ERROR));
    });
    define('OFFERWATCH_PULSE_DIR',OW_BELL_TMP.'/pulse');
    define('OFFERWATCH_DELIVERY',['profile'=>'KR-single-no-extras-v1','until'=>$until,'items'=>[11=>'LEAD-B']]);
    require __DIR__.'/../woocommerce/offerwatch-delivery/offerwatch-delivery.php';
    require __DIR__.'/../woocommerce/offerwatch-pulse/offerwatch-pulse.php';
    add_filter('pre_update_option',static function($v,$key,$old) {
        if ($kind=bell_setting($key)) bell_record('pre:'.$kind);
        return $v;
    },10,3);
    foreach (['flat_rate','free_shipping'] as $kind) {
        add_filter('woocommerce_shipping_'.$kind.'_instance_settings_values', static function($v) use ($kind) {
            bell_record('validate:'.$kind);
            return $v;
        });
    }
    add_action('added_option',static fn($k,$v)=>bell_saved('added',$k,null,$v),10,2);
    add_action('updated_option',static fn($k,$o,$v)=>bell_saved('updated',$k,$o,$v),10,3);
    // deleted_option has no old value. Cache just the named public tariff option before deletion.
    add_action('delete_option',static function($k) {
        if (bell_setting($k)) $GLOBALS['bell_delete'][$k]=get_option($k);
    });
    add_action('deleted_option',static fn($k)=>bell_saved('deleted',$k,$GLOBALS['bell_delete'][$k]??null,null));
    add_action('woocommerce_shipping_zone_method_status_toggled',static fn()=>bell_record('toggle'));
    add_action('bell_fee_changed',static fn()=>bell_record('provider'));
    add_action('woocommerce_update_product',static function($id) {
        if ($id===11 || $id===13) bell_record('product:'.$id);
    });
    foreach (['added','updated','deleted'] as $name) {
        add_action($name.'_post_meta',static function($meta,$id,$key) {
            if ($id===11 && $key==='_price') bell_record('price');
        },10,3);
    }
    add_filter('woocommerce_package_rates',static function($rates) {
        bell_record('rates');
        if (is_file(getenv('OW_LAB').'/bell-rate.flag')) {
            foreach ($rates as $rate) {
                if ($rate->get_method_id()==='flat_rate') $rate->set_cost((float)$rate->get_cost()+1500);
            }
        }
        return $rates;
    },100);
    add_action('woocommerce_cart_calculate_fees',static function($cart) {
        bell_record('calc_fees');
        $p=get_option('ow_bell_packing',[]);
        if (!empty($p['enabled']) && $p['cost']) $cart->add_fee('Packing',$p['cost'],false);
        $due=get_option('ow_bell_due',0);
        if ($due && bell_now()>=$due) $cart->add_fee('Scheduled packing',2200,false);
    },50);
    add_action('woocommerce_after_calculate_totals',static fn()=>bell_record('after_total'));
}

// Call after wp-settings.php for synthetic seller controls only.
function bell_change(string $op): array {
    require_once __DIR__.'/woo/patch.php';
    offerwatch_patch_guard();
    $actor=get_user_by('login','lead-manager');
    if (!$actor || get_current_user_id() || get_option('active_plugins')!==['woocommerce/woocommerce.php']) exit(1);
    wp_set_current_user($actor->ID);
    if (!current_user_can('manage_woocommerce')) exit(1);
    $due=0;
    bell_record('begin');
    switch ($op) {
    case 'init': case 'idle': case 'clock': break;
    case 'new': case 'same_fee': case 'rename': case 'disabled': case 'disabled_edit':
    case 'reenable': case 'lower':
        $config=[
            'enabled'=>!in_array($op,['disabled','disabled_edit'],true),
            'label'=>in_array($op,['new','same_fee'],true)?'Packaging':'Test wrap',
            'cost'=>match ($op) {'disabled_edit','reenable'=>1500,'lower'=>1000,default=>2200},
        ];
        update_option('ow_bell_packing',$config,false);
        break;
    case 'delete': case 'delete_empty': delete_option('ow_bell_packing'); break;
    case 'announced_on': case 'announced_repeat': case 'announced_off':
        // The same file-backed fee as the earlier counter trial, with an explicit producer action.
        $flag=getenv('OW_LAB').'/lead-fee.flag';
        $was=is_file($flag);
        if ($op==='announced_off') unlink($flag);
        else file_put_contents($flag,'trial');
        clearstatcache(true,$flag);
        if ($was!==is_file($flag)) do_action('bell_fee_changed');
        break;
    case 'rate_on': file_put_contents(getenv('OW_LAB').'/bell-rate.flag','test'); break;
    case 'rate_off': unlink(getenv('OW_LAB').'/bell-rate.flag'); break;
    case 'schedule':
        $due=bell_now()+2500000;
        update_option('ow_bell_due',$due,false);
        break;
    case 'clear': delete_option('ow_bell_due'); break;
    default: throw new RuntimeException('Unexpected disposable fixture step');
    }
    bell_record('return');
    return ['due'=>$due];
}
