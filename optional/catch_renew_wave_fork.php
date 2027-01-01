<?php
// Loaded only by a temporary CLI bootstrap inside the network-isolated synthetic lab.
if (PHP_SAPI!=='cli' || PHP_OS_FAMILY!=='Linux' || $role!=='shelf' || $input['op']!=='native' ||
    !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON || WP_ENVIRONMENT_TYPE!=='local' ||
    WP_HOME!=='http://offerwatch.invalid' || ABSPATH!==getcwd().'/wordpress/' ||
    DB_HOST!=='localhost:'.getcwd().'/store.sock' || !empty($_COOKIE) ||
    isset($_SERVER['HTTP_X_WC_STORE_API_NONCE']) || isset($_SERVER['HTTP_CART_TOKEN'])) exit(1);

function wave_need($ok): void {
    if (!$ok) throw new RuntimeException('Unexpected wave condition at '.debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS,1)[0]['line']);
}

function wave_ready(): void {
    wave_need(WC()->session===null && WC()->cart===null && WC()->customer===null
        && !did_action('woocommerce_load_cart_from_session') && $GLOBALS['wave_issued']===0
        && count(glob('/proc/self/task/[0-9]*'))===1);
}

function wave_batch(): void {
    global $wpdb,$input;
    wave_need(WC()->is_store_api_request() && !get_current_user_id() && WC_VERSION==='11.4.1' &&
        get_option('active_plugins')===['woocommerce/woocommerce.php']);
    wave_ready();
    if ($input['which']!=='fork') return;
    $started=(int)floor(microtime(true)*1000);
    $before=(int)$wpdb->get_var('SELECT CONNECTION_ID()');
    wave_need(function_exists('pcntl_fork') && $before>0 && $wpdb->close());
    $skus=$input['skus'];
    wave_need(count($skus)===4 && count(array_unique($skus))===4);
    $rows=$guests=$connections=[];
    foreach ($skus as $sku) {
        wave_ready();
        wave_need(!$wpdb->ready && preg_match('/^OW-[A-H]$/D',$sku));
        $pair=stream_socket_pair(STREAM_PF_UNIX, STREAM_SOCK_STREAM, 0);
        wave_need((bool)$pair);
        [$receive,$send]=$pair;
        $pid=pcntl_fork();
        if ($pid===0) {
            fclose($receive);
            wave_ready();
            wave_need($wpdb->db_connect(false));
            $connection=(int)$wpdb->get_var('SELECT CONNECTION_ID()');
            wave_need($connection>0 && $connection!==$before);
            $GLOBALS['wave_send']=$send;
            $GLOBALS['wave_connection']=$connection;
            $input['skus']=[$sku];
            return;
        }
        wave_need($pid>0);
        fclose($send);
        $raw=stream_get_contents($receive,1025);
        fclose($receive);
        wave_need(pcntl_waitpid($pid,$status)===$pid && pcntl_wifexited($status) &&
            pcntl_wexitstatus($status)===0 && strlen($raw)<1024);
        [$rows[],$guests[],$connections[]]=json_decode($raw,true,16,JSON_THROW_ON_ERROR);
    }
    wave_ready();
    wave_need($wpdb->db_connect(false));
    $newGuests=count(array_unique($guests));
    $newConnections=count(array_unique($connections));
    wave_need($newGuests===4 && $newConnections===4);
    $finished=(int)floor(microtime(true)*1000);
    ow_reply(compact('started','finished','rows','newGuests','newConnections')+['outer'=>null]);
}

function wave_finish(array $input): never {
    offerwatch_patch_guard();
    wave_need(WC()->session===null && WC()->cart===null && WC()->customer===null);
    if ($input['which']!=='fork') ow_reply(finishline_trial($input));
    $input['which']='fresh';
    $entry=finishline_trial($input);
    wave_need(count($entry['rows'])===1 && $entry['outer']===null
        && !empty($GLOBALS['wave_guest']) && $GLOBALS['wave_issued']>0);
    // Session fingerprints are ephemeral IPC. They never reach stdout or disk.
    $send=$GLOBALS['wave_send'];
    $part=json_encode([$entry['rows'][0],$GLOBALS['wave_guest'],$GLOBALS['wave_connection']],JSON_THROW_ON_ERROR);
    wave_need(strlen($part)<1024 && fwrite($send,$part)===strlen($part));
    fclose($send);
    wave_need(trim(ob_get_clean())==='');
    exit(0);
}
$GLOBALS['wp_filter']['before_woocommerce_init'][PHP_INT_MIN][]=['function'=>'wave_batch','accepted_args'=>0];
