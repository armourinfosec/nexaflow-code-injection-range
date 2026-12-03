<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Symfony\Component\ExpressionLanguage\SyntaxError;

/**
 * GraphQL API → Query.previewReport (api-gql-columns).
 *
 * The report designer previews a report before it is saved: a dataset (invoices or customers) and its
 * calculated columns, each a ColumnInput {label, formula}. A formula uses the row's fields in braces,
 * for example "{amount} * 0.2" or "{days_overdue} > 30 ? 'Escalate' : 'Monitor'". The resolver sends the
 * first rows of the dataset with the columns; this service computes one cell per row and column.
 */
final class GqlColumns
{
    public const LAB_ID = 'api-gql-column-input';

    /** operation => [vulnerable implementation, secure implementation, wall-clock budget in seconds] */
    public const OPERATIONS = [
        'api.gql.columns' => ['vulnerableCompute', 'secureCompute', 3],
    ];

    /** dataset => the row fields a formula may use. */
    public const FIELDS = [
        'invoices' => ['invoice_number', 'customer', 'issue_date', 'due_date', 'status', 'amount', 'paid', 'balance', 'days_overdue', 'tax'],
        'customers' => ['account_number', 'name', 'industry', 'segment', 'region', 'credit_limit'],
    ];

    private const MAX_FORMULA = 500;
    private const MAX_LABEL = 60;
    private const MAX_COLUMNS = 10;
    private const MAX_ROWS = 50;

    // @region vulnerable
    public static function vulnerableCompute(array $params): array
    {
        [, $rows, $columns] = self::inputs($params);
        $values = [];
        foreach ($rows as $row) {
            $cells = [];
            foreach ($columns as $column) {
                // {amount} * 0.2  →  4120.0 * 0.2, then evaluated as PHP.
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
        [$dataset, $rows, $columns] = self::inputs($params);
        $fields = self::FIELDS[$dataset];
        // The reporting expression language: arithmetic, comparisons, ternaries and the functions
        // round, min, max and abs. Nothing is compiled to PHP or eval'd.
        $language = new ReportExpressionLanguage();
        $parsed = [];
        foreach ($columns as $column) {
            $expression = (string) preg_replace('/\{([a-z_]+)\}/', '$1', $column['formula']);
            try {
                // parse() rejects any name that is not a field of this dataset and any unknown function.
                $parsed[] = $language->parse($expression, $fields);
            } catch (SyntaxError) {
                throw new UserError(sprintf("Column '%s': the formula is not valid.", $column['label']));
            }
        }
        $values = [];
        foreach ($rows as $row) {
            // Only scalars are passed in: the language can call methods on objects.
            $variables = [];
            foreach ($fields as $field) {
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

    /**
     * @return array{0: string, 1: list<array<string, mixed>>, 2: list<array{label: string, formula: string}>}
     *         the dataset, its rows in order, and the calculated columns in order.
     */
    private static function inputs(array $params): array
    {
        $dataset = $params['dataset'] ?? '';
        if (!is_string($dataset) || !isset(self::FIELDS[$dataset])) {
            throw new UserError('Unknown dataset.');
        }
        $rows = $params['rows'] ?? [];
        $columns = $params['columns'] ?? [];
        if (!is_array($rows) || !array_is_list($rows) || count($rows) > self::MAX_ROWS
            || !is_array($columns) || !array_is_list($columns)) {
            throw new UserError('The report request is not valid.');
        }
        if ($columns === []) {
            throw new UserError('Add at least one column.');
        }
        if (count($columns) > self::MAX_COLUMNS) {
            throw new UserError(sprintf('A report preview has at most %d columns.', self::MAX_COLUMNS));
        }
        $cleanColumns = [];
        foreach ($columns as $i => $column) {
            if (!is_array($column)) {
                throw new UserError('The report request is not valid.');
            }
            $label = is_scalar($column['label'] ?? null) ? trim((string) $column['label']) : '';
            $label = $label === '' ? 'Column ' . ($i + 1) : mb_substr($label, 0, self::MAX_LABEL);
            $formula = is_scalar($column['formula'] ?? null) ? trim((string) $column['formula']) : '';
            if ($formula === '') {
                throw new UserError(sprintf("Column '%s': enter a formula.", $label));
            }
            if (mb_strlen($formula) > self::MAX_FORMULA) {
                throw new UserError(sprintf("Column '%s': the formula is too long.", $label));
            }
            $cleanColumns[] = ['label' => $label, 'formula' => $formula];
        }
        $cleanRows = [];
        foreach ($rows as $row) {
            $cleanRows[] = is_array($row) ? $row : [];
        }
        return [$dataset, $cleanRows, $cleanColumns];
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
