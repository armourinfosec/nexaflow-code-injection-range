<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Loader\ArrayLoader;

/**
 * Templates → Email templates → Preview (render-mail).
 *
 * Designers write transactional e-mails in plain text with NexaFlow merge tags such as
 * {customer.first_name} or {invoice.number}; the preview shows the message as the customer
 * would receive it, filled with a sample customer.
 */
final class EmailPreview
{
    public const LAB_ID = 'ssti-basic-email-preview';

    /** operation => [vulnerable implementation, secure implementation, wall-clock budget in seconds] */
    public const OPERATIONS = [
        'email.preview' => ['vulnerablePreview', 'securePreview', 5],
    ];

    /** The merge tags NexaFlow documents for e-mail templates. */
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
        $subject = Support::text($params, 'subject', 500);
        $body = Support::text($params, 'body');
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);

        // Merge tags are implemented by translating {customer.first_name} into Twig's
        // {{ customer.first_name }} and compiling the whole message as a Twig template.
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
        $subject = Support::text($params, 'subject', 500);
        $body = Support::text($params, 'body');
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);

        // The message is data, never a template: only the documented merge tags are replaced,
        // by value, and everything else (including {{ ... }}) stays literal text. The result is
        // encoded for its context when it is placed in NexaFlow's fixed e-mail layout.
        $renderer = new MergeTagRenderer(self::MERGE_TAGS, $sample);
        return self::preview($renderer->render($subject), $renderer->render($body), $sample);
    }
    // @endregion

    /** Shared by both implementations: the developer-owned layout with contextual encoding. */
    private static function preview(string $subject, string $body, array $sample): array
    {
        $subject = Support::oneLine($subject);
        $html = Support::layout('email_layout.html.twig', [
            'subject' => $subject,
            'body_html' => Support::paragraphs($body),   // plain text, HTML-encoded
            'sender' => $sample['sender'],
            'customer' => $sample['customer'],
        ]);
        return ['subject' => $subject, 'html' => $html];
    }
}
