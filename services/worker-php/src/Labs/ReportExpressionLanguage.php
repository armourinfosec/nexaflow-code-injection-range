<?php
declare(strict_types=1);

namespace NexaFlow\Worker\Labs;

use Symfony\Component\ExpressionLanguage\ExpressionFunction;
use Symfony\Component\ExpressionLanguage\ExpressionLanguage;

/**
 * Symfony ExpressionLanguage with an explicit function allow-list.
 *
 * The default registration also adds constant() and enum(); report formulas need neither.
 */
final class ReportExpressionLanguage extends ExpressionLanguage
{
    public const FUNCTIONS = ['round', 'min', 'max', 'abs'];

    /** @return void */
    protected function registerFunctions()
    {
        foreach (self::FUNCTIONS as $function) {
            $this->addFunction(ExpressionFunction::fromPhp($function));
        }
    }
}
