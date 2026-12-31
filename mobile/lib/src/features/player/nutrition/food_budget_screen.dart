import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/food_budget_copy.dart';
import '../../../core/food_budget_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/ui/mayos_error_text.dart';
import '../../../providers.dart';
import 'food_budget_card.dart';
import 'food_budget_polling.dart';
import 'nutrition_tile.dart';
import 'own_meals_warning.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

/// Asks for the weekly food budget (#1192): the last, optional step of
/// Nutrition setup, and the "Change budget" screen of the Nutrition tab.
///
/// Pops with the saved [FoodBudget], or null when nothing was saved.
class FoodBudgetScreen extends ConsumerStatefulWidget {
  const FoodBudgetScreen({this.initial, super.key});

  /// The budget already on screen; null in setup, where it loads here.
  final FoodBudget? initial;

  @override
  ConsumerState<FoodBudgetScreen> createState() => _FoodBudgetScreenState();
}

class _FoodBudgetScreenState extends ConsumerState<FoodBudgetScreen>
    with FoodBudgetPolling<FoodBudgetScreen> {
  final TextEditingController _amount = TextEditingController();
  FoodBudget? _budget;
  bool _saving = false;
  String? _error;

  bool get _isSetup => widget.initial == null;

  @override
  void initState() {
    super.initState();
    final double? saved = widget.initial?.weeklyBudget;
    if (saved != null) _amount.text = saved.round().toString();
    if (_isSetup) {
      _load();
    } else {
      followBudget(widget.initial!);
    }
  }

  @override
  void showBudget(FoodBudget budget) => setState(() => _budget = budget);

  @override
  void dispose() {
    _amount.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    FoodBudget? budget;
    try {
      budget = await ref.read(apiClientProvider).foodBudget();
    } on ApiException {
      budget = null;
    }
    if (!mounted || _saving) return;
    if (budget == null || !budget.available || !budget.isReady) {
      // Nothing to ask this Player: the setup goes on without the step.
      Navigator.of(context).pop();
      return;
    }
    followBudget(budget);
  }

  Future<void> _save(double? amount) async {
    if (!await confirmReplacingOwnMeals(context, ref) || !mounted) return;
    stopFollowingBudget();
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final FoodBudget saved =
          await ref.read(apiClientProvider).setWeeklyBudget(amount);
      if (mounted) Navigator.of(context).pop(saved);
    } on ApiException catch (error) {
      if (mounted) {
        setState(() {
          _error =
              displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
        if (_budget != null) followBudget(_budget!);
      }
    }
  }

  void _submit(FoodBudgetCopy copy) {
    final double? amount = FoodBudgetCopy.parse(_amount.text);
    if (amount == null) {
      setState(() => _error = copy.invalidAmount);
      return;
    }
    _save(amount);
  }

  @override
  Widget build(BuildContext context) {
    final FoodBudgetCopy copy =
        FoodBudgetCopy(ref.watch(displayLanguageProvider));
    final TextTheme text = Theme.of(context).textTheme;
    final String? note = _note(copy);
    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: Scaffold(
        appBar: AppBar(title: Text(copy.title)),
        body: ListView(
          padding: const EdgeInsets.all(MayosSpacing.md),
          children: <Widget>[
            if (_isSetup) ...<Widget>[
              Text(copy.optionalStep, style: text.bodyMedium),
              const SizedBox(height: MayosSpacing.md),
            ],
            NutritionCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  TextField(
                    key: const Key('food_budget_amount'),
                    controller: _amount,
                    enabled: !_saving,
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                        labelText: copy.field,
                        hintText: copy.fieldHint,
                        suffixText: copy.currency),
                    onChanged: (_) => setState(() => _error = null),
                  ),
                  const SizedBox(height: MayosSpacing.md),
                  if (_budget == null ||
                      _budget!.calculating ||
                      _budget!.minimumFullRule != null)
                    FoodBudgetLine(
                        label: copy.lowestFullRule,
                        value: _budget?.minimumFullRule == null
                            ? copy.calculating
                            : copy.amount(_budget!.minimumFullRule!),
                        strong: true),
                  Text(copy.basedOn, style: text.bodySmall),
                ],
              ),
            ),
            if (note != null) ...<Widget>[
              const SizedBox(height: MayosSpacing.md),
              FoodBudgetNote(note, key: const Key('food_budget_note')),
            ],
            if (_error != null) ...<Widget>[
              const SizedBox(height: MayosSpacing.sm),
              MayosErrorText(_error!),
            ],
            const SizedBox(height: MayosSpacing.md),
            FilledButton(
              key: const Key('food_budget_save'),
              onPressed: _saving ? null : () => _submit(copy),
              style: _saving ? MayosLoadingButtonContent.style(context) : null,
              child: _saving
                  ? MayosLoadingButtonContent(
                      LoadingLinesCopy(copy.language).weeklyBudget)
                  : Text(_isSetup ? copy.saveAndContinue : copy.save),
            ),
            if (_isSetup)
              TextButton(
                key: const Key('food_budget_skip'),
                onPressed: _saving ? null : () => Navigator.of(context).pop(),
                child: Text(copy.skip),
              )
            else if (widget.initial!.weeklyBudget != null)
              TextButton(
                key: const Key('food_budget_remove'),
                onPressed: _saving ? null : () => _save(null),
                child: Text(copy.remove),
              ),
          ],
        ),
      ),
    );
  }

  /// Tells the Player about the option below the full-rule cost (Thomas,
  /// 2026-12-24); with the button already on there is nothing to point to.
  String? _note(FoodBudgetCopy copy) {
    final FoodBudget? budget = _budget;
    if (budget == null || budget.lowBudget || !budget.hasCheaperOption) {
      return null;
    }
    final double? amount = FoodBudgetCopy.parse(_amount.text);
    final double gap = budget.minimumFullRule! - (amount ?? 0);
    if (amount == null) return copy.optionBelow(budget.minimumLowBudget!);
    return gap >= 1 ? copy.budgetIsBelow(gap) : null;
  }
}
