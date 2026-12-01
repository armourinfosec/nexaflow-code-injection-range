<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

final class Config
{
    public static function env(string $name, string $default = ''): string
    {
        $value = getenv($name);
        return $value === false ? $default : $value;
    }

    public static function workerName(): string
    {
        return self::env('WORKER_NAME', gethostname() ?: 'php-worker');
    }

    /** @return class-string */
    public static function labClass(?string $module = null): string
    {
        $module ??= self::env('LAB_MODULE');
        if (!preg_match('/^[A-Za-z][A-Za-z0-9]*$/', $module)) {
            throw new \RuntimeException('LAB_MODULE is not set');
        }
        $class = 'NexaFlow\\Worker\\Labs\\' . $module;
        if (!class_exists($class) || !defined("$class::OPERATIONS")) {
            throw new \RuntimeException("unknown lab module $module");
        }
        return $class;
    }

    /** Constant-time comparison of a request header with a configured secret. */
    public static function secretMatches(string $envName, ?string $supplied): bool
    {
        $expected = self::env($envName);
        return $expected !== '' && $supplied !== null && hash_equals($expected, $supplied);
    }
}
