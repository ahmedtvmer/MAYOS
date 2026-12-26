import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/meal_edit_copy.dart';
import '../../../core/food_swap_models.dart';
import '../../../core/meal_edit_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/ui/mayos_error_text.dart';
import '../../../providers.dart';
import 'food_budget_card.dart';
import 'meal_edit_screen.dart';
import 'nutrition_tile.dart';

/// What the change does, before it is saved (#1271). Pops with true once saved.
class MealEditCheckScreen extends ConsumerStatefulWidget {
  const MealEditCheckScreen({
    required this.target,
    required this.scope,
    required this.foods,
    required this.preview,
    super.key,
  });

  final MealEditTarget target;
  final FoodSwapScope scope;
  final List<MealEditFood> foods;
  final MealEditPreview preview;

  @override
  ConsumerState<MealEditCheckScreen> createState() =>
      _MealEditCheckScreenState();
}

class _MealEditCheckScreenState extends ConsumerState<MealEditCheckScreen> {
  bool _saving = false;
  String? _error;

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref
          .read(apiClientProvider)
          .saveMealEdit(widget.target, widget.foods, widget.scope);
      if (mounted) Navigator.of(context).pop(true);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _error =
            displayCopyOf(context).failureMessage(apiFailureMessage(error));
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final MealEditCopy copy = MealEditCopy(ref.watch(displayLanguageProvider));
    final MealEditPreview preview = widget.preview;
    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: PopScope(
        canPop: !_saving,
        child: Scaffold(
          appBar: AppBar(title: Text(copy.checkTitle)),
          body: SafeArea(
            top: false,
            child: Column(
              children: <Widget>[
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.all(MayosSpacing.md),
                    children: <Widget>[
                      _changes(copy),
                      const SizedBox(height: MayosSpacing.sm),
                      if (preview.blocked)
                        _blocked(copy)
                      else ...<Widget>[
                        _day(copy),
                        const SizedBox(height: MayosSpacing.sm),
                        ..._notes(copy),
                        Text(copy.othersStay),
                        if (widget.scope == FoodSwapScope.always) ...<Widget>[
                          const SizedBox(height: MayosSpacing.xs),
                          Text(copy.alwaysNote,
                              style: Theme.of(context).textTheme.bodySmall),
                        ],
                      ],
                      if (_error != null) ...<Widget>[
                        const SizedBox(height: MayosSpacing.sm),
                        MayosErrorText(_error!),
                      ],
                    ],
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.all(MayosSpacing.md),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      if (preview.blocked)
                        FilledButton(
                          key: const Key('meal_edit_keep'),
                          onPressed: () => Navigator.of(context).pop(),
                          child: Text(copy.keepEditing),
                        )
                      else ...<Widget>[
                        FilledButton(
                          key: const Key('meal_edit_save'),
                          onPressed: _saving ? null : _save,
                          child: Text(copy.save(widget.scope)),
                        ),
                        TextButton(
                          key: const Key('meal_edit_keep'),
                          onPressed: _saving
                              ? null
                              : () => Navigator.of(context).pop(),
                          child: Text(copy.keepEditing),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _card(String title, List<Widget> lines) => NutritionCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: MayosSpacing.xs),
            ...lines,
          ],
        ),
      );

  Widget _changes(MealEditCopy copy) => _card(
        copy.mealFor(
            widget.target.meal, widget.scope, widget.preview.dayTypes),
        <Widget>[
          for (final MealEditChange change in widget.preview.changes)
            MealEditLine(
              label: change.displayName(copy.isArabic),
              value: copy.change(change.gramsBefore, change.gramsAfter),
            ),
        ],
      );

  Widget _day(MealEditCopy copy) {
    final MealEditPreview preview = widget.preview;
    return _card(copy.yourDay, <Widget>[
      MealEditLine(
          label: copy.calories,
          value: copy.fromTo(preview.caloriesBefore, preview.caloriesAfter)),
      MealEditLine(
          label: copy.protein,
          value: copy.fromTo(preview.proteinBefore, preview.proteinAfter,
              unit: copy.gramsUnit)),
      if (preview.costBefore != null && preview.costAfter != null)
        MealEditLine(
            key: const Key('meal_edit_cost'),
            label: copy.costLabel(widget.scope),
            value: copy.fromTo(preview.costBefore!, preview.costAfter!,
                unit: copy.egp)),
    ]);
  }

  List<Widget> _notes(MealEditCopy copy) {
    final MealEditPreview preview = widget.preview;
    return <Widget>[
      if (preview.overBudget != null && preview.weeklyBudget != null)
        FoodBudgetNote(
            copy.overBudget(preview.overBudget!, preview.weeklyBudget!),
            key: const Key('meal_edit_over_budget')),
      if (preview.noAnimalProtein)
        FoodBudgetNote(copy.noAnimalProtein,
            key: const Key('meal_edit_no_animal_protein')),
      for (final Map<String, String> warning in preview.limitWarnings)
        FoodBudgetNote(warning[copy.language] ?? warning['en']!),
      if (preview.costAfter != null && preview.unpriced.isNotEmpty)
        FoodBudgetNote(copy.unpriced(preview.unpriced
            .map((MealEditChange food) => food.displayName(copy.isArabic))
            .join(copy.isArabic ? '، ' : ', '))),
    ];
  }

  Widget _blocked(MealEditCopy copy) => Container(
        key: const Key('meal_edit_blocked'),
        padding: const EdgeInsets.all(MayosSpacing.md),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: Theme.of(context).colorScheme.error),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(copy.cannotSave,
                style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: MayosSpacing.xs),
            Text(copy.overProtein(
                widget.preview.blockedProtein ?? widget.preview.proteinAfter,
                widget.preview.proteinLimit!,
                fromDoctor: widget.preview.limitFromDoctor)),
          ],
        ),
      );
}
