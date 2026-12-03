<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\State;
use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Extension\SandboxExtension;
use Twig\Loader\ArrayLoader;
use Twig\Sandbox\SecurityPolicy;

/**
 * Email blocks (api-gql-vh-literal-escapes).
 *
 * Marketing keeps reusable email blocks: a greeting, an offer banner, a signature. A block is written with
 * merge tags such as {contact.first_name} or {campaign.offer_code}; the preview turns every merge tag into
 * an output tag and renders the whole block in the template sandbox with a sample contact, campaign and
 * sender, plus the tenant (its name, website and support address).
 */
final class VhEmailBlocks
{
    public const LAB_ID = 'api-gql-vh-literal-escapes';

    public const OPERATIONS = [
        'email_block.preview' => ['vulnerablePreview', 'securePreview', 5],
    ];

    public const TENANT = [
        'name' => 'Kestrel Ridge Distribution Ltd',
        'website' => 'www.kestrelridge.example',
        'support_email' => 'support@kestrelridge.example',
    ];

    private const MAX_BODY = 4000;
    private const MERGE_TAG = '/\{([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)*)\}/';
    private const SAMPLE = [
        'contact' => ['first_name' => '', 'last_name' => '', 'company' => '', 'email' => ''],
        'campaign' => ['name' => '', 'offer_code' => '', 'expires' => ''],
        'sender' => ['name' => '', 'company' => '', 'email' => ''],
    ];
    private const TAGS = ['if', 'for', 'set'];
    private const FILTERS = ['escape', 'e', 'upper', 'lower', 'title', 'capitalize', 'date', 'default', 'trim', 'length', 'join', 'format', 'number_format', 'nl2br'];

    /** The ERP integration's API key: the seeded one, else this service's own for the current reset. */
    public static function erpApiKey(): string
    {
        $values = State::load()['values'] ?? [];
        $key = is_array($values) ? ($values['erp_api_key'] ?? null) : null;
        return is_string($key) && $key !== '' ? $key : 'erp-' . Chain::derive('erp-api-key', 24);
    }

    /** @return array{0: string, 1: array} the block as a template, and the sample records */
    private static function inputs(array $params): array
    {
        $body = Support::text($params, 'body', self::MAX_BODY);
        if (trim($body) === '') {
            throw new UserError('Enter the email block.');
        }
        // {contact.first_name}  →  {{ contact.first_name }}
        $template = (string) preg_replace(self::MERGE_TAG, '{{ $1 }}', $body);
        return [$template, Support::sample($params['sample'] ?? null, self::SAMPLE)];
    }

    private static function sandbox(): Environment
    {
        $twig = new Environment(new ArrayLoader(), ['autoescape' => 'html', 'cache' => false, 'strict_variables' => false]);
        $twig->addExtension(new SandboxExtension(new SecurityPolicy(self::TAGS, self::FILTERS, [], [], []), true));
        return $twig;
    }

    private static function html(string $rendered): array
    {
        return ['html' => '<div class="nf-email-block">' . $rendered . '</div>'];
    }

    // @region vulnerable
    public static function vulnerablePreview(array $params): array
    {
        [$template, $sample] = self::inputs($params);
        // The block sees the tenant record as the integrations service keeps it, connectors included.
        $tenant = self::TENANT + [
            'connectors' => [
                'erp' => [
                    'name' => 'Ledgerline ERP',
                    'endpoint' => 'https://erp.kestrelridge.example/api/v2',
                    'status' => 'connected',
                    'credentials' => ['client_id' => 'kestrel-erp', 'api_key' => self::erpApiKey()],
                ],
                'crm' => [
                    'name' => 'Brightdesk CRM',
                    'endpoint' => 'https://api.brightdesk.example',
                    'status' => 'connected',
                    'credentials' => ['client_id' => 'kestrel-campaigns'],
                ],
            ],
        ];
        try {
            $rendered = self::sandbox()->createTemplate($template, 'email_block')->render($sample + ['tenant' => $tenant]); // SINK
        } catch (\Throwable $e) {
            throw new UserError(Support::templateError($e));
        }
        return self::html($rendered);
    }
    // @endregion

    // @region secure
    public static function securePreview(array $params): array
    {
        [$template, $sample] = self::inputs($params);
        // Blocks get the three tenant values they are meant to show, nothing from the integrations.
        try {
            $rendered = self::sandbox()->createTemplate($template, 'email_block')->render($sample + ['tenant' => self::TENANT]);
        } catch (\Throwable) {
            throw new UserError('The block could not be rendered.');
        }
        return self::html($rendered);
    }
    // @endregion
}
