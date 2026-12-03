<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Loader\ArrayLoader;

/**
 * Partner API → POST /api/v2/messages/preview (api-partner-message).
 *
 * Partners preview the e-mails NexaFlow sends on their behalf. The endpoint takes a JSON or form
 * body from current clients and the older XML message format from partners that integrated
 * before the JSON API existed. Message bodies use NexaFlow merge tags such as
 * {customer.first_name} or {invoice.number}.
 */
final class PartnerMessage
{
    public const LAB_ID = 'api-rest-partner-message';

    /** operation => [vulnerable implementation, secure implementation, wall-clock budget in seconds] */
    public const OPERATIONS = [
        'partner_message.preview' => ['vulnerablePreview', 'securePreview', 5],
    ];

    /** Request formats the endpoint accepts. */
    public const FORMATS = ['json', 'form', 'xml'];

    /** The merge tags NexaFlow documents for partner messages. */
    public const MERGE_TAGS = [
        'customer' => ['first_name', 'last_name', 'company', 'email'],
        'invoice' => ['number', 'total', 'currency', 'due_date'],
        'sender' => ['name', 'company', 'support_email'],
    ];

    private const SAMPLE = [
        'customer' => ['first_name' => 'Jordan', 'last_name' => 'Ellis', 'company' => 'Harbourline Foods Ltd', 'email' => 'jordan.ellis@harbourline.example'],
        'invoice' => ['number' => 'INV-2026-0142', 'total' => '4,860.00', 'currency' => 'GBP', 'due_date' => '2026-12-15'],
        'sender' => ['name' => 'Accounts Receivable', 'company' => 'Kestrel Ridge Distribution Ltd', 'support_email' => 'accounts@kestrelridge.example'],
    ];

    // @region vulnerable
    public static function vulnerablePreview(array $params): array
    {
        [$format, $subject, $body, $sample] = self::inputs($params);

        if ($format === 'xml') {
            // Legacy partner messages are rendered by the original mail engine: merge tags are
            // translated into Twig ({customer.first_name} → {{ customer.first_name }}) and the
            // whole message is compiled as a template.
            $twig = new Environment(new ArrayLoader(), ['autoescape' => false, 'cache' => false]);
            try {
                $renderedSubject = $twig->createTemplate(self::tagsToTwig($subject), 'subject')->render($sample); // SINK
                $renderedBody = $twig->createTemplate(self::tagsToTwig($body), 'body')->render($sample);          // SINK
            } catch (\Throwable $e) {
                throw new UserError(Support::templateError($e));
            }
            return self::preview($format, $renderedSubject, $renderedBody, $sample);
        }

        // JSON and form requests use the current merge-tag renderer.
        $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
        return self::preview($format, $renderer->render($subject), $renderer->render($body), $sample);
    }

    /** {customer.first_name} → {{ customer.first_name }} */
    private static function tagsToTwig(string $text): string
    {
        return (string) preg_replace('/\{([a-z_]+(?:\.[a-z_]+)+)\}/', '{{ $1 }}', $text);
    }
    // @endregion

    // @region secure
    public static function securePreview(array $params): array
    {
        [$format, $subject, $body, $sample] = self::inputs($params);

        // Every format goes through the same merge-tag renderer: the documented tags are
        // replaced by value and everything else, {{ ... }} included, stays literal text.
        // The request format only decides how the body was parsed, never how it is rendered.
        $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
        return self::preview($format, $renderer->render($subject), $renderer->render($body), $sample);
    }
    // @endregion

    /** @return array{0: string, 1: string, 2: string, 3: array} */
    private static function inputs(array $params): array
    {
        $format = $params['format'] ?? '';
        if (!is_string($format) || !in_array($format, self::FORMATS, true)) {
            throw new UserError('The message format is not supported.');
        }
        $subject = Support::text($params, 'subject', 500);
        $body = Support::text($params, 'body');
        if (trim($body) === '') {
            throw new UserError('Enter a message body.');
        }
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);
        return [$format, $subject, $body, $sample];
    }

    /** Shared by both implementations: the developer-owned layout with contextual encoding. */
    private static function preview(string $format, string $subject, string $body, array $sample): array
    {
        $subject = Support::oneLine($subject);
        $html = Support::layout('partner_message.html.twig', [
            'format' => $format,
            'subject' => $subject,
            'body_html' => Support::paragraphs($body),   // plain text, HTML-encoded
            'sender' => $sample['sender'],
            'customer' => $sample['customer'],
        ]);
        return ['format' => $format, 'subject' => $subject, 'html' => $html];
    }
}
