<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

/**
 * Replaces documented merge tags ({group.field}) with their values, as plain text.
 *
 * It never compiles or evaluates the text: unknown tags and any other markup stay exactly
 * as written. Encoding for HTML or a subject line happens where the text is placed.
 */
final class MergeTagRenderer
{
    /** @var array<string, string> */
    private array $values = [];

    /**
     * @param array<string, list<string>> $allowed  group => fields
     * @param array<string, array<string, mixed>> $data
     */
    public function __construct(array $allowed, array $data)
    {
        foreach ($allowed as $group => $fields) {
            foreach ($fields as $field) {
                $value = $data[$group][$field] ?? '';
                $this->values["$group.$field"] = is_scalar($value) ? (string) $value : '';
            }
        }
    }

    public function render(string $text): string
    {
        return (string) preg_replace_callback(
            '/\{([a-z_]+\.[a-z_]+)\}/',
            fn (array $m): string => $this->values[$m[1]] ?? $m[0],
            $text
        );
    }
}
