<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Loader\ArrayLoader;

/**
 * GraphQL API → EmailTemplate.preview (api-gql-snippet).
 *
 * The report builder sends customer e-mails with every scheduled report run. Its GraphQL API lets a client
 * preview a stored e-mail template, or an unsaved draft subject and body for it, filled with one customer's
 * data before the run goes out. Subjects and bodies use NexaFlow merge tags such as {customer.first_name};
 * the resolver passes the subject, the body and the customer's record, and this service renders the preview.
 */
final class GqlSnippet
{
    public const LAB_ID = 'api-gql-template-fragment';

    /** operation => [vulnerable implementation, secure implementation, wall-clock budget in seconds] */
    public const OPERATIONS = [
        'api.gql.snippet' => ['vulnerablePreview', 'securePreview', 5],
    ];

    /** The merge tags NexaFlow documents for customer e-mails. */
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
        [$subject, $body, $sample] = self::inputs($params);

        // The template is filled by the mail engine: merge tags are translated into Twig
        // ({customer.first_name} → {{ customer.first_name }}) and the subject and body are compiled.
        $twig = new Environment(new ArrayLoader(), ['autoescape' => false, 'cache' => false]);
        try {
            $renderedSubject = $twig->createTemplate(self::tagsToTwig($subject), 'subject')->render($sample); // SINK
            $renderedBody = $twig->createTemplate(self::tagsToTwig($body), 'body')->render($sample);          // SINK
        } catch (\Throwable $e) {
            throw new UserError(Support::templateError($e));
        }
        return self::preview($renderedSubject, $renderedBody, $sample);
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
        [$subject, $body, $sample] = self::inputs($params);

        // The merge-tag renderer: the documented tags are replaced by value and everything else,
        // {{ ... }} included, stays literal text. Neither a stored template nor a draft is compiled.
        $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
        return self::preview($renderer->render($subject), $renderer->render($body), $sample);
    }
    // @endregion

    /** @return array{0: string, 1: string, 2: array} */
    private static function inputs(array $params): array
    {
        $subject = Support::text($params, 'subject', 500);
        $body = Support::text($params, 'body');
        if (trim($body) === '') {
            throw new UserError('Enter a message body.');
        }
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);
        return [$subject, $body, $sample];
    }

    /** Shared by both implementations: the developer-owned layout with contextual encoding. */
    private static function preview(string $subject, string $body, array $sample): array
    {
        $subject = Support::oneLine($subject);
        $html = Support::layout('gql_email.html.twig', [
            'subject' => $subject,
            'body_html' => Support::paragraphs($body),   // plain text, HTML-encoded
            'sender' => $sample['sender'],
            'customer' => $sample['customer'],
        ]);
        return ['subject' => $subject, 'html' => $html];
    }
}
