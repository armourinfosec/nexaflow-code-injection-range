<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use NexaFlow\Worker\UserError;
use Twig\Environment;
use Twig\Error\Error as TwigError;
use Twig\Loader\FilesystemLoader;

/** Small helpers shared by the PHP labs. */
final class Support
{
    public const MAX_TEMPLATE = 20000;

    /** A required text input, capped like every NexaFlow template field. */
    public static function text(array $params, string $key, int $max = self::MAX_TEMPLATE): string
    {
        $value = $params[$key] ?? '';
        if (!is_string($value) && !is_int($value) && !is_float($value)) {
            throw new UserError('The request contains an invalid value.');
        }
        $value = str_replace("\r\n", "\n", (string) $value);
        if (mb_strlen($value) > $max) {
            throw new UserError('The template is too long.');
        }
        return $value;
    }

    /** Keep only scalar values of a nested sample record (two levels: group.field). */
    public static function sample(mixed $sample, array $defaults): array
    {
        $sample = is_array($sample) ? $sample : [];
        $out = [];
        foreach ($defaults as $group => $fields) {
            $given = is_array($sample[$group] ?? null) ? $sample[$group] : [];
            foreach ($fields as $field => $default) {
                $value = $given[$field] ?? $default;
                $out[$group][$field] = is_scalar($value) || $value === null ? $value : $default;
            }
        }
        return $out;
    }

    /** Plain text → HTML paragraphs (encoded for an HTML body context). */
    public static function paragraphs(string $text): string
    {
        $blocks = preg_split("/\n{2,}/", trim($text)) ?: [];
        $html = [];
        foreach ($blocks as $block) {
            $html[] = '<p>' . nl2br(htmlspecialchars($block, ENT_QUOTES | ENT_SUBSTITUTE | ENT_HTML5, 'UTF-8'), false) . '</p>';
        }
        return implode("\n", $html);
    }

    /** Plain text for a one-line header such as an e-mail subject. */
    public static function oneLine(string $text): string
    {
        return trim(preg_replace('/[\r\n\t]+/', ' ', $text) ?? '');
    }

    /** NexaFlow's own, developer-owned layouts (never user input). */
    public static function layout(string $file, array $context): string
    {
        static $twig = null;
        $twig ??= new Environment(new FilesystemLoader(__DIR__ . '/templates'), [
            'autoescape' => 'html',
            'strict_variables' => true,
            'cache' => false,
        ]);
        return $twig->render($file, $context);
    }

    /** "Template error: Unexpected token ... (line 2)", the way the product reports engine errors. */
    public static function templateError(\Throwable $e): string
    {
        if ($e instanceof TwigError) {
            $message = rtrim($e->getRawMessage(), '. ');
            $line = $e->getTemplateLine();
            return $line > 0 ? sprintf('Template error: %s (line %d).', $message, $line) : "Template error: $message.";
        }
        return 'Template error: ' . rtrim($e->getMessage(), '. ') . '.';
    }

    public static function assetUrl(string $name): string
    {
        return 'https://assets.kestrelridge.example/email/' . rawurlencode(basename($name));
    }

    public static function money(mixed $amount, string $currency = 'GBP'): string
    {
        $symbols = ['GBP' => '£', 'EUR' => '€', 'USD' => '$'];
        $number = is_numeric($amount) ? (float) $amount : 0.0;
        $symbol = $symbols[strtoupper($currency)] ?? (strtoupper($currency) . ' ');
        return $symbol . number_format($number, 2);
    }

    public static function formatDate(mixed $value, string $pattern = 'j M Y'): string
    {
        $timestamp = is_numeric($value) ? (int) $value : strtotime((string) $value);
        return $timestamp === false ? (string) $value : date($pattern, $timestamp);
    }
}
