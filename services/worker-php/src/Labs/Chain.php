<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\State;

/**
 * Per-reset credentials and stored records for the services that issue their own secrets.
 *
 * A service's own credentials (a service account password, a session token, a signing key) are derived
 * from the worker's node token, so they change at every reset and cannot be worked out from outside:
 * HMAC-SHA256(node token, label) as hex. Knowing one never reveals the node token or another credential.
 * Records a service keeps between requests live in the worker's state directory, wiped at every reset.
 */
final class Chain
{
    public static function nodeToken(): string
    {
        return trim((string) file_get_contents(State::tokenPath()));
    }

    /** A credential of this service for the current reset (hex, $length characters). */
    public static function derive(string $label, int $length = 24): string
    {
        return substr(hash_hmac('sha256', $label, self::nodeToken()), 0, $length);
    }

    /** Constant-time comparison of a presented credential with the expected one. */
    public static function same(mixed $supplied, string $expected): bool
    {
        return is_string($supplied) && $expected !== '' && hash_equals($expected, trim($supplied));
    }

    public static function sign(string $key, string $body): string
    {
        return hash_hmac('sha256', $body, $key);
    }

    /** @return list<array<string, mixed>> */
    public static function records(string $name): array
    {
        return self::locked($name, static fn (array $records): array => [$records, $records])[1];
    }

    /**
     * Insert or replace (same $key value) a record and return it.
     *
     * @param array<string, mixed> $record
     * @return array<string, mixed>
     */
    public static function putRecord(string $name, string $key, array $record, int $limit = 50): array
    {
        return self::locked($name, static function (array $records) use ($key, $record, $limit): array {
            $records = array_values(array_filter($records, static fn (array $r): bool => ($r[$key] ?? null) !== $record[$key]));
            $records[] = $record;
            return [array_slice($records, -$limit), $record];
        })[1];
    }

    /** @return array{0: list<array<string, mixed>>, 1: mixed} */
    private static function locked(string $name, callable $change): array
    {
        $dir = State::dir() . '/records';
        if (!is_dir($dir)) {
            @mkdir($dir, 0700, true);
        }
        $path = "$dir/$name.json";
        $handle = fopen("$path.lock", 'c');
        if ($handle === false) {
            throw new \RuntimeException('cannot open the record lock');
        }
        flock($handle, LOCK_EX);
        try {
            $data = is_file($path) ? json_decode((string) file_get_contents($path), true) : [];
            $records = is_array($data) ? array_values(array_filter($data, 'is_array')) : [];
            [$next, $value] = $change($records);
            if ($next !== $records) {
                file_put_contents("$path.tmp", json_encode($next, JSON_UNESCAPED_SLASHES | JSON_PRESERVE_ZERO_FRACTION));
                rename("$path.tmp", $path);
            }
            return [$next, $value];
        } finally {
            flock($handle, LOCK_UN);
            fclose($handle);
        }
    }
}
