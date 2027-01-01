<?php
/**
 * A one-edition, single-writer CLI pilot. The owner supplies a non-reused
 * edition, a durable freshness check and an isolated, synchronous guest cart.
 * Authorization and the final check before display belong to the agent.
 */
declare(strict_types=1);
if (PHP_SAPI !== 'cli') exit(1);

function offerwatch_standby(
    array $scope, string $edition, int $untilMs, Closure $clock,
    Closure $current, Closure $read
): Closure {
    $now = $clock();
    if (!is_int($now) || $now < 0 || $untilMs <= $now || $untilMs - $now > 3000 ||
        !$scope || !array_is_list($scope) || count($scope) > 8 ||
        !preg_match('/^[A-Za-z0-9_-]{1,64}$/D', $edition)) {
        throw new InvalidArgumentException('Expected a short, scoped edition.');
    }
    $allowed = [];
    foreach ($scope as $item) {
        if (!is_string($item) || !preg_match('/^[A-Za-z][A-Za-z0-9_-]{0,63}$/D', $item)
            || isset($allowed[$item])) throw new InvalidArgumentException('Invalid scope.');
        $allowed[$item] = true;
    }
    $open = true;
    $busy = false;
    $valid = static function () use (&$open, &$now, $clock, $untilMs, $current, $edition): bool {
        $same = $current() === $edition;
        $at = $clock();
        $open = $open && $same && is_int($at) && $now <= $at && $at < $untilMs;
        $now = $at;
        return $open;
    };
    return static function (string $version, string $sku) use (
        &$allowed, &$open, &$busy, $valid, $edition, $read
    ): ?array {
        if (!$open || $busy || $version !== $edition || !isset($allowed[$sku])) return null;
        $busy = true;
        unset($allowed[$sku]);
        try {
            if (!$valid()) return null;
            $answer = $read($sku);
            if (!$valid() || !is_array($answer)) return null;
            return $answer;
        } catch (Throwable $e) {
            $open = false;
            throw $e;
        } finally {
            $busy = false;
        }
    };
}
