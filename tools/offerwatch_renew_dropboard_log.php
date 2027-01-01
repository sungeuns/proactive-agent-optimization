<?php
// Ephemeral clone only. One serial writer, fixed scope, bounded log. No subscriber data.
if (PHP_SAPI !== 'cli' || !defined('ABSPATH')) exit(1);
(static function(){require_once __DIR__.'/offerwatch_renew_dropboard_woo.php';})();

final class OfferWatchDropLog {
    private const KEY = 'ow_dropboard_lab_log_v1';

    private static function entries(): array {
        $records = get_option(self::KEY, []);
        if (!is_array($records) || !array_is_list($records) || count($records)>32)
            throw new RuntimeException('Invalid lab state');
        foreach ($records as $r) {
            if (!is_string($r) || strlen($r)>4096
                || !preg_match('/^day,shop,sku,price_minor\n(?:20[0-9]{2}-[0-9]{2}-[0-9]{2},Lab,OW-[A-H],[1-9][0-9]{0,8}\n){1,8}$/D', $r))
                throw new RuntimeException('Invalid local log');
        }
        return $records;
    }

    public static function observe(string $day): void {
        OfferWatchDropBoard::observe(static function() use($day) {
            $csv=OfferWatchDropBoard::read($day);
            $rows=self::entries();
            if (count($rows)>=32) throw new RuntimeException('Lab log full');
            $rows[]=$csv;
            if (!update_option(self::KEY,$rows,false) || self::entries()!==$rows)
                throw new RuntimeException('Lab log unavailable');
        });
    }

    public static function poll(int $cursor,string $day): array {
        // Always get a separate current quote, including if the log is unchanged.
        $now=OfferWatchDropBoard::read($day);
        $rows=self::entries();
        if ($cursor<0 || $cursor>count($rows)) throw new RuntimeException('Invalid cursor');
        return ['next'=>count($rows),'rows'=>array_slice($rows,$cursor),'now'=>$now];
    }
}
if (defined('WP_CLI') && WP_CLI && isset($args)) {
    try {
        if (count($args)!==3 || $args[0]!=='poll' || !preg_match('/^(0|[1-9][0-9]?)$/D',$args[1]))
            throw new InvalidArgumentException();
        echo json_encode(OfferWatchDropLog::poll((int)$args[1],$args[2]),JSON_THROW_ON_ERROR),"\n";
    } catch (Throwable $e) {
        WP_CLI::error('DropLog: no local result');
    }
}
