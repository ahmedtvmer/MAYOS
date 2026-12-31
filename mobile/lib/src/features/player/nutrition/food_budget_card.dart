import 'package:flutter/material.dart';

import '../../../core/display_language/food_budget_copy.dart';
import '../../../core/food_budget_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import 'nutrition_tile.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

/// The weekly food budget with the Low budget button (#1192).
class FoodBudgetCard extends StatelessWidget {
  const FoodBudgetCard({
    required this.budget,
    required this.copy,
    required this.busy,
    required this.onLowBudgetChanged,
    required this.onEditBudget,
    super.key,
  });

  final FoodBudget budget;
  final FoodBudgetCopy copy;

  /// The plan is being rebuilt after a tap on the button.
  final bool busy;
  final ValueChanged<bool> onLowBudgetChanged;
  final VoidCallback onEditBudget;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextStyle? small =
        text.bodySmall?.copyWith(color: c.textSecondary);
    final double? cost = budget.planWeeklyCost;
    return NutritionCard(
      child: Column(
        key: const Key('food_budget_card'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Text(copy.title, style: text.titleMedium),
          const SizedBox(height: MayosSpacing.sm),
          if (budget.available)
            FoodBudgetLine(
                label: copy.yourBudget,
                value: budget.weeklyBudget == null
                    ? copy.notSet
                    : copy.perWeek(budget.weeklyBudget!)),
          if (cost != null)
            FoodBudgetLine(
                label: copy.planCost, value: copy.perWeek(cost), strong: true),
          if (budget.available && !budget.lowBudget) ...<Widget>[
            if (budget.minimumFullRule != null || budget.calculating)
              FoodBudgetLine(
                  label: copy.lowestFullRule,
                  value: budget.minimumFullRule == null
                      ? copy.calculating
                      : copy.amount(budget.minimumFullRule!)),
            if (budget.calculating)
              FoodBudgetLine(
                  label: copy.lowestLowBudget, value: copy.calculating),
            if (budget.hasCheaperOption)
              FoodBudgetLine(
                  label: copy.lowestLowBudget,
                  value: copy.amount(budget.minimumLowBudget!)),
          ],
          if (budget.isOverBudget && budget.budgetIsTooLow != null)
            FoodBudgetNote(!budget.budgetIsTooLow!
                ? copy.ownChangesOverBudget
                : budget.lowBudget || !budget.hasCheaperOption
                    ? copy.cheapestReached
                    : copy.fullRuleOverBudget),
          if (budget.unpricedCount > 0) Text(copy.unpriced, style: small),
          if (budget.stalePrices) Text(copy.stale, style: small),
          const Divider(height: MayosSpacing.lg),
          _button(context, text, small, c),
          if (budget.available) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(copy.targetsStay, style: small),
            TextButton(
              key: const Key('food_budget_edit'),
              onPressed: busy ? null : onEditBudget,
              child: Text(
                  budget.weeklyBudget == null ? copy.setBudget : copy.change),
            ),
          ],
        ],
      ),
    );
  }

  Widget _button(BuildContext context, TextTheme text, TextStyle? small,
      MayosThemeExtension c) {
    final String note = !budget.available
        ? copy.proNote
        : !budget.lowBudget
            ? copy.offNote
            : budget.oneMealRule
                ? copy.oneMealNote
                : budget.weeklyBudget == null || budget.isOverBudget
                    ? copy.fullRuleNote
                    : copy.withinBudgetNote;
    final Widget words = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text(copy.lowBudget, style: text.titleSmall),
        const SizedBox(height: MayosSpacing.xxs),
        if (budget.available && busy)
          MayosLoadingLines(LoadingLinesCopy(copy.language).lowBudget,
              style: small)
        else
          Text(note, style: small),
      ],
    );
    final Widget trailing = !budget.available
        ? Container(
            key: const Key('food_budget_pro'),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 5),
            decoration: BoxDecoration(
                color: c.accentSubtle,
                borderRadius: MayosRadii.mediumRadius),
            child: Text('Pro',
                style: text.labelMedium?.copyWith(color: c.accent)),
          )
        : busy
            ? const SizedBox(
                key: Key('food_budget_busy'),
                width: 24,
                height: 24,
                child: CircularProgressIndicator(strokeWidth: 2))
            : Semantics(
                label: copy.lowBudget,
                child: Switch(
                    key: const Key('food_budget_low_switch'),
                    value: budget.lowBudget,
                    onChanged: onLowBudgetChanged));
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Expanded(child: words),
        const SizedBox(width: MayosSpacing.sm),
        trailing,
      ],
    );
  }
}

/// One label with its amount.
class FoodBudgetLine extends StatelessWidget {
  const FoodBudgetLine(
      {required this.label,
      required this.value,
      this.strong = false,
      super.key});

  final String label;
  final String value;
  final bool strong;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.xs),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Expanded(
              child: Text(label,
                  style: text.bodyMedium?.copyWith(
                      color: MayosTheme.of(context).textSecondary))),
          const SizedBox(width: MayosSpacing.sm),
          Flexible(
              child: Text(value,
                  textAlign: TextAlign.end,
                  style: strong ? text.titleSmall : text.bodyMedium)),
        ],
      ),
    );
  }
}

/// A highlighted sentence about the budget.
class FoodBudgetNote extends StatelessWidget {
  const FoodBudgetNote(this.message, {super.key});

  final String message;

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(bottom: MayosSpacing.xs),
        padding: const EdgeInsets.all(MayosSpacing.sm),
        decoration: BoxDecoration(
            color: MayosTheme.of(context).accentSubtle,
            borderRadius: MayosRadii.mediumRadius),
        child: Text(message, style: Theme.of(context).textTheme.bodyMedium),
      );
}
