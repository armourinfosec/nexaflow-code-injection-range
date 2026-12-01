<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Extension\SandboxExtension;
use Twig\Loader\ArrayLoader;
use Twig\Sandbox\SecurityPolicy;
use Twig\TwigFunction;

/**
 * Templates → Campaigns → Preview (render-campaigns).
 *
 * Marketing writes campaign e-mails as Twig templates (HTML). Templates run in Twig's
 * sandbox with an allow-list of tags, filters and functions.
 */
final class CampaignPreview
{
    public const LAB_ID = 'ssti-adv-sandboxed-campaign';

    public const OPERATIONS = [
        'campaign.preview' => ['vulnerablePreview', 'securePreview', 5],
    ];

    private const TAGS = ['if', 'for', 'set'];
    private const FILTERS = ['upper', 'lower', 'escape', 'e', 'date', 'number_format', 'default', 'join'];
    private const TESTS = ['defined', 'empty', 'null', 'even', 'odd'];

    private const SAMPLE = [
        'contact' => ['first_name' => 'Amara', 'last_name' => 'Osei', 'company' => 'Northgate Building Supplies', 'email' => 'amara.osei@northgate.example'],
        'offer' => ['code' => 'WINTER26', 'discount' => 12, 'expires' => '2026-12-31'],
        'sender' => ['name' => 'Elena Rossi', 'company' => 'Kestrel Ridge Distribution Ltd', 'email' => 'marketing@kestrelridge.example'],
    ];

    // @region vulnerable
    public static function vulnerablePreview(array $params): array
    {
        $twig = self::sandbox(['fn', 'asset_url', 'money', 'format_date']);

        // Formatting helper for campaign authors, in the style of Timber's function() helper:
        // {{ fn('ucfirst', contact.first_name) }} or {{ fn('number_format', offer.discount, 1) }}.
        // The sandbox allows the *function* "fn", but cannot see what fn() itself calls.
        $twig->addFunction(new TwigFunction('fn', static function (string $name, mixed ...$args): mixed {
            return $name(...$args); // SINK: any PHP function, chosen by the template
        }));

        return self::render($twig, $params, true);
    }
    // @endregion

    // @region secure
    public static function securePreview(array $params): array
    {
        // Same sandbox, but only narrow, fixed-purpose helpers are exposed: nothing a
        // template can call dispatches to an arbitrary PHP function.
        $twig = self::sandbox(['asset_url', 'money', 'format_date']);
        return self::render($twig, $params, false);
    }
    // @endregion

    /** Twig with a global sandbox (strict policy) and NexaFlow's formatting helpers. */
    private static function sandbox(array $functions): Environment
    {
        $twig = new Environment(new ArrayLoader(), ['autoescape' => 'html', 'cache' => false]);
        $policy = new SecurityPolicy(self::TAGS, self::FILTERS, [], [], $functions, self::TESTS);
        $policy->setStrict(true);
        $twig->addExtension(new SandboxExtension($policy, true));
        $twig->addFunction(new TwigFunction('asset_url', [Support::class, 'assetUrl']));
        $twig->addFunction(new TwigFunction('money', [Support::class, 'money']));
        $twig->addFunction(new TwigFunction('format_date', [Support::class, 'formatDate']));
        return $twig;
    }

    private static function render(Environment $twig, array $params, bool $detailedErrors): array
    {
        $subject = Support::text($params, 'subject', 500);
        $body = Support::text($params, 'body');
        $sample = Support::sample($params['sample'] ?? null, self::SAMPLE);   // plain arrays only
        try {
            $renderedSubject = $twig->createTemplate($subject, 'subject')->render($sample);
            $renderedBody = $twig->createTemplate($body, 'body')->render($sample);
        } catch (\Throwable $e) {
            throw new UserError($detailedErrors ? Support::templateError($e) : 'The template could not be rendered.');
        }
        $subjectText = Support::oneLine(html_entity_decode(strip_tags($renderedSubject), ENT_QUOTES | ENT_HTML5, 'UTF-8'));
        $html = Support::layout('campaign_layout.html.twig', [
            'subject' => $subjectText,
            'body_html' => $renderedBody,
            'sender' => $sample['sender'],
            'contact' => $sample['contact'],
        ]);
        return ['subject' => $subjectText, 'html' => $html];
    }
}
