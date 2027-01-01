<?php
// A disposable WP-CLI parent only. No TCP listener or exported credentials.
$lab = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !defined('WP_CLI') || WP_CLI !== true || !defined('ABSPATH')
    || !$lab || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $lab)
    || !is_dir($lab) || realpath($lab) !== $lab || (fileperms($lab) & 0777) !== 0700
    || getcwd() !== $lab.'/wordpress' || ABSPATH !== $lab.'/wordpress/'
    || DB_HOST !== "localhost:$lab/store.sock" || WP_HOME !== 'http://offerwatch.invalid'
    || wp_get_environment_type() !== 'local' || !WP_HTTP_BLOCK_EXTERNAL || !DISABLE_WP_CRON
    || get_current_user_id() || !did_action('wp_loaded') || !defined('OFFERWATCH_CHANGES')
    || OFFERWATCH_CHANGES['until'] <= time() || $_COOKIE || $_POST || $_GET
    || WC()->session->has_session() || !WC()->cart->is_empty()
    || !function_exists('pcntl_fork') || !function_exists('pcntl_waitpid')
    || $args !== []) exit(2);
add_filter('pre_http_request', static fn() => new WP_Error('offline'), PHP_INT_MAX);
add_filter('pre_wp_mail', '__return_true', PHP_INT_MAX);

// Load route definitions once. Every cart request still runs its own Store
// API handlers against a newly connected database in its own fork.
rest_get_server();

// Close the parent's socket before forking. No two requests ever share a DB
// connection, a loaded product cache or a guest cart. Only this local fixture
// and the unchanged CSV exporter are loaded by the short-lived child.
global $wpdb;
if (!$wpdb->close()) exit(2);
fwrite(STDOUT, "ready\n");
while (($line = fgets(STDIN, 64)) !== false) {
    $op = trim($line);
    if (!in_array($op, ['95000 4000', '95000 7000', '98000 4000', 'export', 'quote', 'products'],true)
        || time() >= OFFERWATCH_CHANGES['until']) exit(2);
    $pid = pcntl_fork();
    if ($pid < 0) exit(2);
    if (!$pid) {
        ob_start();
        try {
            if (!$wpdb->db_connect(false)) throw new RuntimeException();
            wp_cache_flush();
            $previous = WC()->session->get_customer_id();
            WC()->session->forget_session();
            if (!$previous || WC()->session->get_customer_id() === $previous) throw new RuntimeException();
            if ($op === 'export') {
                $args = [];
                require $lab.'/signal-export.php';
                $bytes = ob_get_clean();
                fwrite(STDOUT, json_encode($bytes, JSON_THROW_ON_ERROR)."\n");
            } else {
                if ($op === 'quote') {
                    $args = ['quote','SKU0000'];
                    require $lab.'/signal-quote.php';
                } else {
                    $args = ($op === 'products') ? ['products'] : ['set', ...explode(' ', $op)];
                    require $lab.'/signal-edit.php';
                }
                fwrite(STDOUT, ob_get_clean());
            }
            exit(0);
        } catch (Throwable $e) {
            ob_end_clean();
            fwrite(STDERR, 'Guest process failed in '.basename($e->getFile()).':'.$e->getLine()."\n");
            exit(2);
        }
    }
    if (pcntl_waitpid($pid, $status) !== $pid || !pcntl_wifexited($status) || pcntl_wexitstatus($status)) {
        fwrite(STDOUT, "hold\n");
        exit(2);
    }
    fwrite(STDOUT, "done\n");
}
