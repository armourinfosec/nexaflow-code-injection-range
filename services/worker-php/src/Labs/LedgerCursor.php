<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Symfony\Component\ExpressionLanguage\SyntaxError;

/**
 * Ledger API → GET /api/v2/ledger (api-ledger-cursor).
 *
 * The ledger endpoint pages through invoices. A page can carry computed columns, for example
 * {"vat": "{amount} * 0.2"}; the column set travels in the pagination cursor so every page of a
 * listing is computed the same way. This service computes those columns for one page of rows.
 */
final class LedgerCursor
{
    public const LAB_ID = 'api-rest-ledger-cursor';

    public const OPERATIONS = [
        'ledger.compute' => ['vulnerableCompute', 'secureCompute', 3],
    ];

    /** Row fields a column formula may use. */
    public const FIELDS = ['invoice_number', 'customer', 'issue_date', 'due_date', 'status', 'currency', 'amount', 'paid', 'balance', 'days_overdue'];

    private const MAX_FORMULA = 500;
    private const MAX_COLUMNS = 5;
    private const MAX_ROWS = 200;

    // @region vulnerable
    public static function vulnerableCompute(array $params): array
    {
        [$rows, $columns] = self::inputs($params);
        $values = [];
        foreach ($rows as $row) {
            $cells = [];
            foreach ($columns as $name => $formula) {
                // {amount} * 0.2  →  4120.0 * 0.2, then evaluated as PHP.
                $expression = preg_replace_callback(
                    '/\{([a-z_]+)\}/',
                    static fn (array $m): string => var_export($row[$m[1]] ?? null, true),
                    $formula
                );
                try {
                    $cells[$name] = self::cell(eval('return ' . $expression . ';')); // SINK
                } catch (\Throwable $e) {
                    throw new UserError(sprintf("Column '%s': %s", $name, $e->getMessage()));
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
        // The column formulas use the reporting expression language: arithmetic, comparisons,
        // ternaries and round, min, max and abs. Nothing is compiled to PHP or eval'd.
        $language = new ReportExpressionLanguage();
        $parsed = [];
        foreach ($columns as $name => $formula) {
            $expression = (string) preg_replace('/\{([a-z_]+)\}/', '$1', $formula);
            try {
                // parse() rejects any name that is not a ledger field and any unknown function.
                $parsed[$name] = $language->parse($expression, self::FIELDS);
            } catch (SyntaxError) {
                throw new UserError(sprintf("Column '%s': the formula is not valid.", $name));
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
            foreach ($parsed as $name => $expression) {
                try {
                    $cells[$name] = self::cell($language->evaluate($expression, $variables));
                } catch (\Throwable) {
                    throw new UserError(sprintf("Column '%s': the formula could not be calculated.", $name));
                }
            }
            $values[] = $cells;
        }
        return ['values' => $values];
    }
    // @endregion

    /**
     * @return array{0: list<array<string, mixed>>, 1: array<string, string>}
     *         rows in order, and the computed columns (name => formula). With no columns the
     *         result's values list is empty.
     */
    private static function inputs(array $params): array
    {
        $rows = $params['rows'] ?? [];
        $columns = $params['columns'] ?? [];
        if (!is_array($rows) || !is_array($columns) || count($rows) > self::MAX_ROWS
            || count($columns) > self::MAX_COLUMNS || ($columns !== [] && array_is_list($columns))) {
            throw new UserError('The ledger request is not valid.');
        }
        $cleanColumns = [];
        foreach ($columns as $name => $formula) {
            $name = (string) $name;
            if (!preg_match('/^[a-z][a-z0-9_]{0,31}$/', $name)) {
                throw new UserError('Column names use lowercase letters, digits and underscores.');
            }
            $formula = is_string($formula) ? trim($formula) : '';
            if ($formula === '') {
                throw new UserError(sprintf("Column '%s': enter a formula.", $name));
            }
            if (mb_strlen($formula) > self::MAX_FORMULA) {
                throw new UserError(sprintf("Column '%s': the formula is too long.", $name));
            }
            $cleanColumns[$name] = $formula;
        }
        if ($cleanColumns === []) {
            return [[], []];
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
