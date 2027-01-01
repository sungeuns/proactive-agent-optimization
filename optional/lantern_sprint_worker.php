<?php
// Disposable fixture only. No WordPress state, listeners or DB in the parent process.
$root = getenv('OW_LAB');
if (PHP_SAPI !== 'cli' || !$root || getcwd() !== $root || realpath($root) !== $root
    || !preg_match('~^/tmp/ow-wc-[a-zA-Z0-9_-]+$~D', $root)
    || !function_exists('pcntl_fork') || !function_exists('opcache_get_status')
    || !is_file('wordpress/wp-config.php')) exit(2);

function ow_sprint_emit(array $data): void {
    if (ob_get_contents() !== '') throw new RuntimeException('Unexpected output');
    $line = json_encode($data, JSON_THROW_ON_ERROR) . "\n";
    if (fwrite(STDOUT, $line) !== strlen($line) || !fflush(STDOUT)) exit(2);
}

while (($line = fgets(STDIN, 10)) !== false) {
    if (defined('ABSPATH') || function_exists('WC') || class_exists('wpdb', false)
        || !in_array($line, ["quote\n", "read\n", "cart\n"], true)) exit(2);
    $pid = pcntl_fork();
    if ($pid === 0) {
        ob_start();
        try {
            $_SERVER['REQUEST_TIME_FLOAT'] = microtime(true);
            $_SERVER['REQUEST_TIME'] = time();
            $_SERVER['REQUEST_METHOD'] = 'GET';
            $_SERVER['HTTP_HOST'] = $_SERVER['SERVER_NAME'] = 'offerwatch.invalid';
            $_SERVER['REMOTE_ADDR'] = '127.0.0.1';
            $_SERVER['REQUEST_URI'] = '/';
            $_SERVER['SERVER_PORT'] = '80';
            $_SERVER['SCRIPT_NAME'] = $_SERVER['PHP_SELF'] = '/index.php';
            $operation = $line;
            require 'wordpress/wp-load.php';
            require 'private/sprint-helpers.php';
            require __DIR__.'/../tools/lantern_sprint_cart.php';
            if ($operation !== "cart\n") {
                ow_sprint_emit(ow_route_read(10, 'LOC01'));
            } else {
                // Wait for the fork before the sender writes the address list.
                // Otherwise the parent can read ahead into its own stdin buffer.
                ow_sprint_emit(['ready'=>true]);
            }
            if ($operation !== "read\n") {
                $input = fgets(STDIN, 128);
                ow_route_check(is_string($input) && str_ends_with($input, "\n"));
                $samples = json_decode($input, false, 2, JSON_THROW_ON_ERROR);
                ow_route_check(is_array($samples) && ($samples || $operation === "quote\n"));
                ow_sprint_emit($samples ? ow_sprint_carts($samples) : []);
            }
            ow_route_check(ob_get_clean() === '');
            exit(0);
        } catch (Throwable $e) {
            ob_end_clean();
            fwrite(STDERR, "Hold at ".basename($e->getFile()).' '.$e->getLine()."\n");
            exit(2);
        }
    }
    if ($pid < 0 || pcntl_waitpid($pid, $status) !== $pid ||
        !pcntl_wifexited($status) || pcntl_wexitstatus($status) !== 0) exit(2);
    $s = opcache_get_status(false);
    if (!$s || !$s['opcache_enabled'] || $s['cache_full']) exit(2);
    echo json_encode([
        'scripts' => $s['opcache_statistics']['num_cached_scripts'],
        'hits' => $s['opcache_statistics']['hits'],
        'bytes' => $s['memory_usage']['used_memory'],
    ], JSON_THROW_ON_ERROR), "\n";
    fflush(STDOUT);
}
