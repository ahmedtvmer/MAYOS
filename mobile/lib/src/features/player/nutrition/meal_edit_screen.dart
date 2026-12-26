import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/meal_edit_copy.dart';
import '../../../core/food_log_models.dart';
import '../../../core/food_swap_models.dart';
import '../../../core/meal_edit_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/ui/mayos_error_text.dart';
import '../../../core/ui/mayos_segment_button.dart';
import '../../../providers.dart';
import 'meal_edit_add_screen.dart';
import 'meal_edit_check_screen.dart';
import 'nutrition_tile.dart';

const double _minGrams = 1;
const double _maxGrams = 1000;
const double _step = 10;
const int _maxFoods = 12;

class _FoodRow {
  _FoodRow(this.food)
      : controller = TextEditingController(text: MealEditCopy.grams(food.grams));

  MealEditFood food;
  final TextEditingController controller;

  /// False while the typed text is not an amount that can be saved.
  bool valid = true;
}

/// The Player's own foods and grams for one planned meal (#1271).
///
/// Pops with the scope that was saved, or null when nothing was saved.
class MealEditScreen extends ConsumerStatefulWidget {
  const MealEditScreen({required this.target, super.key});
  final MealEditTarget target;

  @override
  ConsumerState<MealEditScreen> createState() => _MealEditScreenState();
}

class _MealEditScreenState extends ConsumerState<MealEditScreen> {
  FoodSwapScope _scope = FoodSwapScope.today;
  MealEditState? _meal;
  final Map<FoodSwapScope, List<_FoodRow>> _rows =
      <FoodSwapScope, List<_FoodRow>>{};
  String? _error;
  bool _checking = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final List<_FoodRow> rows in _rows.values) {
      _disposeRows(rows);
    }
    super.dispose();
  }

  void _disposeRows(List<_FoodRow> rows) {
    for (final _FoodRow row in rows) {
      row.controller.dispose();
    }
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final MealEditState meal =
          await ref.read(apiClientProvider).plannedMealForEdit(widget.target);
      if (!mounted) return;
      setState(() {
        _meal = meal;
        for (final FoodSwapScope scope in FoodSwapScope.values) {
          _rows[scope] = meal.of(scope).foods.map(_FoodRow.new).toList();
        }
      });
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = _message(error));
    }
  }

  String _message(ApiException error) =>
      displayCopyOf(context).failureMessage(apiFailureMessage(error));

  List<_FoodRow> get _current => _rows[_scope]!;

  void _step10(_FoodRow row, double change) {
    final double grams =
        (row.food.grams + change).clamp(_minGrams, _maxGrams).toDouble();
    setState(() {
      row.food = row.food.withGrams(grams);
      row.valid = true;
      row.controller.text = MealEditCopy.grams(grams);
    });
  }

  void _typed(_FoodRow row, String text) {
    final double? grams = MealEditCopy.parseGrams(text);
    setState(() {
      row.valid = grams != null && grams >= _minGrams && grams <= _maxGrams;
      if (row.valid) row.food = row.food.withGrams(grams!);
    });
  }

  void _delete(_FoodRow row) {
    setState(() => _current.remove(row));
    // The text field still uses the controller until this frame is drawn.
    WidgetsBinding.instance
        .addPostFrameCallback((_) => row.controller.dispose());
  }

  void _putBack() {
    final List<_FoodRow> old = _current;
    setState(() =>
        _rows[_scope] = _meal!.of(_scope).planned.map(_FoodRow.new).toList());
    WidgetsBinding.instance.addPostFrameCallback((_) => _disposeRows(old));
  }

  Future<void> _add() async {
    final MealEditFood? food = await Navigator.of(context).push<MealEditFood>(
      MaterialPageRoute<MealEditFood>(
        builder: (_) => MealEditAddScreen(
          meal: widget.target.meal,
          alreadyIn: <String>{for (final _FoodRow row in _current) row.food.id},
        ),
      ),
    );
    if (food != null && mounted) {
      setState(() => _current.add(_FoodRow(food)));
    }
  }

  bool get _changed {
    final List<MealEditFood> before = _meal!.of(_scope).foods;
    if (before.length != _current.length) return true;
    final Map<String, double> grams = <String, double>{
      for (final MealEditFood food in before) food.id: food.grams,
    };
    return _current.any((_FoodRow row) =>
        grams[row.food.id] == null ||
        (grams[row.food.id]! - row.food.grams).abs() >= 0.01);
  }

  Future<void> _check() async {
    final List<MealEditFood> foods =
        _current.map((_FoodRow row) => row.food).toList(growable: false);
    final FoodSwapScope scope = _scope;
    FocusScope.of(context).unfocus();
    setState(() {
      _checking = true;
      _error = null;
    });
    try {
      final MealEditPreview preview = await ref
          .read(apiClientProvider)
          .previewMealEdit(widget.target, foods, scope);
      if (!mounted) return;
      setState(() => _checking = false);
      final bool? saved = await Navigator.of(context).push<bool>(
        MaterialPageRoute<bool>(
          builder: (_) => MealEditCheckScreen(
            target: widget.target,
            scope: scope,
            foods: foods,
            preview: preview,
          ),
        ),
      );
      if (saved == true && mounted) Navigator.of(context).pop(scope);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _checking = false;
        _error = _message(error);
      });
    }
  }

  FoodNutrients _sum(Iterable<MealEditFood> foods) => foods.fold(
        const FoodNutrients(kcal: 0, protein: 0, carbs: 0, fat: 0),
        (FoodNutrients total, MealEditFood food) => FoodNutrients(
          kcal: total.kcal + food.nutrients.kcal,
          protein: total.protein + food.nutrients.protein,
          carbs: total.carbs + food.nutrients.carbs,
          fat: total.fat + food.nutrients.fat,
        ),
      );

  @override
  Widget build(BuildContext context) {
    final MealEditCopy copy = MealEditCopy(ref.watch(displayLanguageProvider));
    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: Scaffold(
        appBar: AppBar(title: Text(copy.editMeal(widget.target.meal))),
        body: _meal == null
            ? Center(
                child: _error == null
                    ? const CircularProgressIndicator()
                    : Padding(
                        padding: const EdgeInsets.all(MayosSpacing.lg),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Text(_error!, textAlign: TextAlign.center),
                            TextButton(
                                onPressed: _load, child: Text(copy.retry)),
                          ],
                        ),
                      ),
              )
            : AbsorbPointer(absorbing: _checking, child: _form(copy)),
      ),
    );
  }

  Widget _form(MealEditCopy copy) => SafeArea(
        top: false,
        child: Column(
          children: <Widget>[
            Expanded(
              child: ListView(
                padding: const EdgeInsets.all(MayosSpacing.md),
                children: <Widget>[
                  _scopeSwitch(copy),
                  const SizedBox(height: MayosSpacing.sm),
                  NutritionCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        for (final _FoodRow row in _current) ...<Widget>[
                          _foodRow(row, copy),
                          const Divider(height: MayosSpacing.md),
                        ],
                        TextButton.icon(
                          key: const Key('meal_edit_add'),
                          onPressed:
                              _current.length >= _maxFoods ? null : _add,
                          icon: const Icon(Icons.add),
                          label: Text(copy.addFood),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            _footer(copy),
          ],
        ),
      );

  Widget _scopeSwitch(MealEditCopy copy) => Container(
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: MayosTheme.of(context).selectedSurface,
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          children: <Widget>[
            for (final FoodSwapScope scope in FoodSwapScope.values)
              Expanded(
                child: MayosSegmentButton(
                  key: Key('meal_edit_scope_${scope.name}'),
                  label: scope == FoodSwapScope.today
                      ? copy.todayOnly
                      : copy.always,
                  selected: scope == _scope,
                  enabled: !_checking,
                  onTap: () => setState(() {
                    _scope = scope;
                    _error = null;
                  }),
                ),
              ),
          ],
        ),
      );

  Widget _foodRow(_FoodRow row, MealEditCopy copy) {
    final String id = row.food.id;
    final String name = row.food.displayName(copy.isArabic);
    final TextTheme text = Theme.of(context).textTheme;
    Widget button(String key, String label, IconData icon, VoidCallback? tap) =>
        IconButton.outlined(
          key: Key('meal_edit_${key}_$id'),
          tooltip: label,
          onPressed: tap,
          constraints: const BoxConstraints.tightFor(width: 44, height: 44),
          padding: EdgeInsets.zero,
          icon: Icon(icon, size: 20),
        );
    return Column(
      key: ObjectKey(row),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(child: Text(name, style: text.titleSmall)),
            const SizedBox(width: MayosSpacing.xs),
            Text(copy.kcal(row.food.nutrients.kcal), style: text.bodySmall),
          ],
        ),
        const SizedBox(height: MayosSpacing.xs),
        Row(
          children: <Widget>[
            button('less', copy.less(name), Icons.remove,
                row.food.grams <= _minGrams ? null : () => _step10(row, -_step)),
            const SizedBox(width: MayosSpacing.xs),
            Expanded(
              child: Semantics(
                label: copy.gramsOf(name),
                child: TextField(
                  key: Key('meal_edit_grams_$id'),
                  controller: row.controller,
                  textAlign: TextAlign.center,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(
                    isDense: true,
                    suffixText: copy.gramsUnit,
                    errorText: row.valid ? null : '',
                    errorStyle: const TextStyle(height: 0, fontSize: 0),
                  ),
                  onChanged: (String value) => _typed(row, value),
                ),
              ),
            ),
            const SizedBox(width: MayosSpacing.xs),
            button('more', copy.more(name), Icons.add,
                row.food.grams >= _maxGrams ? null : () => _step10(row, _step)),
            const SizedBox(width: MayosSpacing.xs),
            button('delete', copy.delete(name), Icons.delete_outline,
                () => _delete(row)),
          ],
        ),
      ],
    );
  }

  Widget _footer(MealEditCopy copy) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MealEditVersion version = _meal!.of(_scope);
    final FoodNutrients meal =
        _sum(_current.map((_FoodRow row) => row.food));
    final FoodNutrients before = _sum(version.foods);
    final String? problem = _current.isEmpty
        ? copy.emptyMeal
        : _current.any((_FoodRow row) => !row.valid)
            ? copy.wrongGrams
            : _current.length >= _maxFoods
                ? copy.tooManyFoods
                : null;
    final bool canCheck = _current.isNotEmpty &&
        _current.every((_FoodRow row) => row.valid) &&
        _changed;
    return Container(
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        border: Border(top: BorderSide(color: colors.border)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          MealEditLine(
              label: copy.thisMeal,
              value: copy.totals(meal.kcal, meal.protein)),
          MealEditLine(
            key: const Key('meal_edit_day'),
            label: copy.yourDay,
            value: copy.totals(
              (version.dayTotals.calories ?? 0) - before.kcal + meal.kcal,
              (version.dayTotals.protein ?? 0) - before.protein + meal.protein,
            ),
          ),
          if (widget.target.plan.targets.calories != null)
            MealEditLine(
              label: copy.yourTarget,
              value: copy.totals(widget.target.plan.targets.calories!,
                  widget.target.plan.targets.protein ?? 0),
              strong: false,
            ),
          if (problem != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(problem, key: const Key('meal_edit_problem')),
          ],
          if (_error != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            MayosErrorText(_error!),
          ],
          const SizedBox(height: MayosSpacing.sm),
          FilledButton(
            key: const Key('meal_edit_check'),
            onPressed: _checking || !canCheck ? null : _check,
            child: Text(copy.check),
          ),
          TextButton(
            key: const Key('meal_edit_put_back'),
            onPressed: _checking ? null : _putBack,
            child: Text(copy.putBack),
          ),
        ],
      ),
    );
  }
}

/// A label and its value on one line, wrapping when the text is large.
class MealEditLine extends StatelessWidget {
  const MealEditLine({
    required this.label,
    required this.value,
    this.strong = true,
    super.key,
  });

  final String label;
  final String value;
  final bool strong;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    final Color secondary = MayosTheme.of(context).textSecondary;
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(
              child: Text(label,
                  style: text.bodyMedium?.copyWith(color: secondary)),
            ),
            const SizedBox(width: MayosSpacing.sm),
            Flexible(
              flex: 2,
              child: Text(
                value,
                textAlign: TextAlign.end,
                style: strong
                    ? text.bodyMedium?.copyWith(fontWeight: FontWeight.w600)
                    : text.bodyMedium?.copyWith(color: secondary),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
