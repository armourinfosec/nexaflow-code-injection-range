<?php
declare(strict_types=1);

namespace NexaFlow\Worker;

/** Picks the vulnerable or secure implementation of an operation and normalises its result. */
final class Dispatcher
{
    public const MAX_STRING = 65536;

    public static function run(string $module, string $operation, string $mode, array $params): mixed
    {
        $class = Config::labClass($module);
        $operations = $class::OPERATIONS;
        if (!isset($operations[$operation])) {
            throw new UserError('Unknown operation.');
        }
        [$vulnerable, $secure] = $operations[$operation];
        $method = $mode === 'secure' ? $secure : $vulnerable;
        return self::cap($class::$method($params));
    }

    /** Cap every string in the result at 64 KB. */
    public static function cap(mixed $value): mixed
    {
        if (is_string($value)) {
            return strlen($value) > self::MAX_STRING ? substr($value, 0, self::MAX_STRING) : $value;
        }
        if (is_array($value)) {
            return array_map([self::class, 'cap'], $value);
        }
        return $value;
    }
}
