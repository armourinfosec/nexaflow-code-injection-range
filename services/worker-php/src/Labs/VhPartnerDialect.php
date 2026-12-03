<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Lexer;
use Twig\Loader\ArrayLoader;

/**
 * Partner API v3 → POST /api/v3/partner/messages/render (api-rest-vh-legacy-dialect).
 *
 * Renders the e-mails partners send through NexaFlow. Messages use merge tags ({customer.first_name},
 * {invoice.number} ...). Partners that integrated with the original partner API (v1) still send their old
 * templates, written in the "legacy" dialect, whose tags are [[ customer.first_name ]]; the request's
 * X-Template-Dialect header says which dialect a message uses (standard by default).
 */
final class VhPartnerDialect
{
    public const LAB_ID = 'api-rest-vh-legacy-dialect';

    public const OPERATIONS = [
        'partner_message.render' => ['vulnerableRender', 'secureRender', 5],
    ];

    public const FORMATS = ['json', 'form', 'xml'];
    public const DIALECTS = ['standard', 'legacy'];

    public const MERGE_TAGS = [
        'customer' => ['first_name', 'last_name', 'company', 'email'],
        'invoice' => ['number', 'total', 'currency', 'due_date'],
        'sender' => ['name', 'company', 'support_email'],
    ];

    /** The delimiters of the legacy dialect, as the v1 partner API defined them. */
    public const LEGACY_SYNTAX = [
        'tag_variable' => ['[[', ']]'],
        'tag_block' => ['[%', '%]'],
        'tag_comment' => ['[#', '#]'],
    ];

    private const MAX_TEXT = 2000;

    private const SAMPLE = [
        'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods Ltd', 'email' => 'jordan.ellis@harbourline.example'],
        'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
        'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
    ];

    // @region vulnerable
    public static function vulnerableRender(array $params): array
    {
        [$format, $dialect, $subject, $body, $sample] = self::inputs($params);
        if ($dialect === 'standard') {
            $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
            return self::message($format, $dialect, $renderer->render($subject), $renderer->render($body), $sample);
        }

        // Legacy templates are compiled by the original template engine with the legacy delimiters;
        // current merge tags ({customer.first_name}) are accepted too and become [[ customer.first_name ]].
        $twig = new Environment(new ArrayLoader(), ['autoescape' => false, 'cache' => false]);
        $twig->setLexer(new Lexer($twig, self::LEGACY_SYNTAX));
        try {
            $renderedSubject = $twig->createTemplate(self::tagsToLegacy($subject), 'subject')->render($sample); // SINK
            $renderedBody = $twig->createTemplate(self::tagsToLegacy($body), 'body')->render($sample);          // SINK
        } catch (\Throwable $e) {
            throw new UserError(Support::templateError($e));
        }
        return self::message($format, $dialect, $renderedSubject, $renderedBody, $sample);
    }

    /** {customer.first_name} → [[ customer.first_name ]] */
    private static function tagsToLegacy(string $text): string
    {
        return (string) preg_replace('/\{([a-z_]+(?:\.[a-z_]+)+)\}/', '[[ $1 ]]', $text);
    }
    // @endregion

    // @region secure
    public static function secureRender(array $params): array
    {
        [$format, $dialect, $subject, $body, $sample] = self::inputs($params);
        // Both dialects are merge tags and nothing else: the documented tags, written {customer.first_name}
        // or (legacy) [[ customer.first_name ]], are replaced by value; everything else stays literal text.
        // Nothing a partner sends is ever compiled.
        $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
        $render = static function (string $text) use ($renderer, $dialect, $sample): string {
            $text = $renderer->render($text);
            return $dialect === 'legacy' ? self::legacyTags($text, $sample) : $text;
        };
        return self::message($format, $dialect, $render($subject), $render($body), $sample);
    }

    /** [[ customer.first_name ]] → the value, for the documented merge tags only. */
    private static function legacyTags(string $text, array $sample): string
    {
        return (string) preg_replace_callback(
            '/\[\[\s*([a-z_]+)\.([a-z_]+)\s*\]\]/',
            static function (array $m) use ($sample): string {
                $known = in_array($m[2], self::MERGE_TAGS[$m[1]] ?? [], true);
                $value = $known ? ($sample[$m[1]][$m[2]] ?? '') : null;
                return $known && is_scalar($value) ? (string) $value : $m[0];
            },
            $text
        );
    }
    // @endregion

    /** @return array{0: string, 1: string, 2: string, 3: string, 4: array} */
    private static function inputs(array $params): array
    {
        $format = $params['format'] ?? '';
        $dialect = $params['dialect'] ?? 'standard';
        if (!is_string($format) || !in_array($format, self::FORMATS, true)) {
            throw new UserError('The message format is not supported.');
        }
        if (!is_string($dialect) || !in_array($dialect, self::DIALECTS, true)) {
            throw new UserError('The template dialect is not supported.');
        }
        $subject = Support::text($params, 'subject', self::MAX_TEXT);
        $body = Support::text($params, 'body', self::MAX_TEXT);
        if (trim($body) === '') {
            throw new UserError('Enter a message body.');
        }
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);
        return [$format, $dialect, $subject, $body, $sample];
    }

    /** Shared by both implementations: the developer-owned layout with contextual encoding. */
    private static function message(string $format, string $dialect, string $subject, string $body, array $sample): array
    {
        $subject = Support::oneLine($subject);
        $html = Support::layout('partner_message_v3.html.twig', [
            'format' => $format,
            'dialect' => $dialect,
            'subject' => $subject,
            'body_html' => Support::paragraphs($body),
            'sender' => $sample['sender'],
            'customer' => $sample['customer'],
        ]);
        return ['format' => $format, 'dialect' => $dialect, 'subject' => $subject, 'html' => $html];
    }
}
