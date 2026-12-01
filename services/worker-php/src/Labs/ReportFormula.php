<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Symfony\Component\ExpressionLanguage\SyntaxError;

/**
 * Reports → Generate → Calculated columns (calc-reports).
 *
 * Analysts add columns computed from each row, for example "{amount} * 1.18" or
 * "{days_overdue} > 30 ? 'Escalate' : 'Monitor'".
 */
final class ReportFormula
{
    public const LAB_ID = 'ci-php-report-formula';

    public const OPERATIONS = [
        'report.compute' => ['vulnerableCompute', 'secureCompute', 3],
    ];

    /** Row fields a formula may use. */
    public const FIELDS = ['invoice_number', 'customer', 'issue_date', 'due_date', 'status', 'amount', 'paid', 'balance', 'days_overdue', 'tax'];

    private const MAX_FORMULA = 500;
    private const MAX_COLUMNS = 10;
    private const MAX_ROWS = 1000;

    // @region vulnerable
    public static function vulnerableCompute(array $params): array
    {
        [$rows, $columns] = self::inputs($params);
        $values = [];
        foreach ($rows as $row) {
            $cells = [];
            foreach ($columns as $column) {
                // {amount} * 1.18  →  4120.0 * 1.18, then evaluated as PHP.
                $expression = preg_replace_callback(
                    '/\{([a-z_]+)\}/',
                    static fn (array $m): string => var_export($row[$m[1]] ?? null, true),
                    $column['formula']
                );
                try {
                    $cells[] = self::cell(eval('return ' . $expression . ';')); // SINK
                } catch (\Throwable $e) {
                    throw new UserError(sprintf("Column '%s': %s", $column['label'], $e->getMessage()));
                }
            }
            $values[] = $cells;
        }
        return ['values' => $values];
    }
    // @endregion

    // @region secure
    public static function secureCompute(array $params): array
    {
        [$rows, $columns] = self::inputs($params);
        // A purpose-built expression language: arithmetic, comparisons, ternaries and the
        // functions round, min, max and abs. Nothing is compiled to PHP or eval'd.
        $language = new ReportExpressionLanguage();
        $parsed = [];
        foreach ($columns as $column) {
            $expression = (string) preg_replace('/\{([a-z_]+)\}/', '$1', $column['formula']);
            try {
                // parse() rejects any name that is not a row field and any unknown function.
                $parsed[] = $language->parse($expression, self::FIELDS);
            } catch (SyntaxError) {
                throw new UserError(sprintf("Column '%s': the formula is not valid.", $column['label']));
            }
        }
        $values = [];
        foreach ($rows as $row) {
            // Only scalars are passed in: the language can call methods on objects.
            $variables = [];
            foreach (self::FIELDS as $field) {
                $value = $row[$field] ?? null;
                $variables[$field] = is_scalar($value) ? $value : null;
            }
            $cells = [];
            foreach ($parsed as $i => $expression) {
                try {
                    $cells[] = self::cell($language->evaluate($expression, $variables));
                } catch (\Throwable) {
                    throw new UserError(sprintf("Column '%s': the formula could not be calculated.", $columns[$i]['label']));
                }
            }
            $values[] = $cells;
        }
        return ['values' => $values];
    }
    // @endregion

    /** @return array{0: list<array<string, mixed>>, 1: list<array{label: string, formula: string}>} */
    private static function inputs(array $params): array
    {
        $rows = $params['rows'] ?? [];
        $columns = $params['columns'] ?? [];
        if (!is_array($rows) || !is_array($columns) || count($rows) > self::MAX_ROWS || count($columns) > self::MAX_COLUMNS) {
            throw new UserError('The report request is not valid.');
        }
        $cleanColumns = [];
        foreach (array_values($columns) as $i => $column) {
            $label = is_array($column) && is_scalar($column['label'] ?? null) ? trim((string) $column['label']) : '';
            $formula = is_array($column) && is_scalar($column['formula'] ?? null) ? trim((string) $column['formula']) : '';
            $label = $label === '' ? 'Column ' . ($i + 1) : mb_substr($label, 0, 80);
            if ($formula === '') {
                throw new UserError(sprintf("Column '%s': enter a formula.", $label));
            }
            if (mb_strlen($formula) > self::MAX_FORMULA) {
                throw new UserError(sprintf("Column '%s': the formula is too long.", $label));
            }
            $cleanColumns[] = ['label' => $label, 'formula' => $formula];
        }
        $cleanRows = [];
        foreach (array_values($rows) as $row) {
            $cleanRows[] = is_array($row) ? $row : [];
        }
        return [$cleanRows, $cleanColumns];
    }

    private static function cell(mixed $value): mixed
    {
        if (is_float($value) && (is_nan($value) || is_infinite($value))) {
            return null;
        }
        if ($value === null || is_scalar($value)) {
            return $value;
        }
        return json_encode($value, JSON_UNESCAPED_SLASHES | JSON_PARTIAL_OUTPUT_ON_ERROR) ?: null;
    }
}
