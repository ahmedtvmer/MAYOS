import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/food_swap_copy.dart';
import '../../../core/display_language/planned_meals_copy.dart';
import '../../../core/food_swap_models.dart';
import '../../../core/planned_meals_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/ui/mayos_segment_button.dart';
import '../../../providers.dart';
import 'food_budget_card.dart';
import 'food_profile_screen.dart';
import 'food_restriction_badge.dart';
import 'meal_part_tag.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

class FoodSwapSheet extends ConsumerStatefulWidget {
  const FoodSwapSheet({required this.target, super.key});
  final FoodSwapTarget target;

  @override
  ConsumerState<FoodSwapSheet> createState() => _FoodSwapSheetState();
}

class _FoodSwapSheetState extends ConsumerState<FoodSwapSheet> {
  final TextEditingController _query = TextEditingController();
  Timer? _debounce;
  int _request = 0;
  FoodSwapScope _scope = FoodSwapScope.today;
  FoodSwapCandidates? _candidates;
  FoodSwapCandidate? _selected;
  String? _error;
  bool _loading = true;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _search();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _query.dispose();
    super.dispose();
  }

  void _changed(String query) {
    _debounce?.cancel();
    _request++;
    setState(() {
      _selected = null;
      _candidates = null;
      _loading = true;
      _error = null;
    });
    _debounce = Timer(const Duration(milliseconds: 250), _search);
  }

  void _selectScope(FoodSwapScope scope) {
    if (_saving || scope == _scope) return;
    _debounce?.cancel();
    setState(() {
      _scope = scope;
      _candidates = null;
      _loading = true;
      _error = null;
    });
    _search();
  }

  Future<void> _search() async {
    final int request = ++_request;
    final FoodSwapScope scope = _scope;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final FoodSwapCandidates candidates = await ref
          .read(apiClientProvider)
          .foodSwapCandidates(widget.target, _query.text, scope: scope);
      if (mounted && request == _request) {
        setState(() {
          _candidates = candidates;
          _selected = _reconcileSelection(candidates, _selected);
        });
      }
    } on ApiException catch (error) {
      if (mounted && request == _request) {
        setState(
          () => _error = displayCopyOf(
            context,
          ).failureMessage(apiFailureMessage(error)),
        );
      }
    } finally {
      if (mounted && request == _request) setState(() => _loading = false);
    }
  }

  FoodSwapCandidate? _reconcileSelection(
    FoodSwapCandidates candidates,
    FoodSwapCandidate? previous,
  ) {
    if (previous == null) return null;
    for (final FoodSwapCandidate candidate in <FoodSwapCandidate>[
      ...candidates.staples,
      ...candidates.search,
    ]) {
      if (candidate.food.id == previous.food.id && candidate.allowed) {
        return candidate;
      }
    }
    return null;
  }

  Future<void> _save() async {
    if (_saving || _loading || _selected == null || _candidates == null) return;
    final FoodSwapScope scope = _scope;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref
          .read(apiClientProvider)
          .swapPlannedFood(widget.target, _selected!.food.id, scope: scope);
      if (mounted) Navigator.of(context).pop<FoodSwapScope>(scope);
    } on ApiException catch (error) {
      if (mounted) {
        setState(
          () => _error = displayCopyOf(
            context,
          ).failureMessage(apiFailureMessage(error)),
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  PlannedMeal get _meal => widget.target.plan.meals
      .firstWhere((PlannedMeal meal) => meal.slot == widget.target.slot);
  PlannedFood get _food => _meal.foods
      .firstWhere((PlannedFood food) => food.role == widget.target.role);

  int get _calorieRange {
    // Practical portions can exceed the mockup's 40 kcal; show the real range.
    double range = 40;
    final FoodSwapCandidates? candidates = _candidates;
    if (candidates != null) {
      for (final FoodSwapCandidate candidate in <FoodSwapCandidate>[
        ...candidates.staples,
        ...candidates.search,
      ]) {
        if (candidate.allowed &&
            (candidate.calories! - _meal.calories).abs() > range) {
          range = (candidate.calories! - _meal.calories).abs();
        }
      }
    }
    return (range / 10).ceil() * 10;
  }

  @override
  Widget build(BuildContext context) {
    final FoodSwapCopy copy = FoodSwapCopy(ref.watch(displayLanguageProvider));
    final String name =
        copy.isArabic ? _food.arabicName ?? _food.name : _food.name;
    final PlannedMealsCopy mealsCopy = PlannedMealsCopy(copy.languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    final double screenHeight = MediaQuery.sizeOf(context).height;
    final double keyboardHeight = MediaQuery.viewInsetsOf(context).bottom;
    final double availableHeight =
        (screenHeight - keyboardHeight).clamp(0.0, screenHeight).toDouble();
    final double sheetHeight =
        (screenHeight * .85).clamp(0.0, availableHeight).toDouble();
    final double rawTextScale = MediaQuery.textScalerOf(context).scale(14) / 14;
    final double textScale = rawTextScale < 1.0 ? 1.0 : rawTextScale;
    final double effectiveSheetHeight = sheetHeight / textScale;
    final bool compact =
        effectiveSheetHeight < 460 ||
        (keyboardHeight > 0 && effectiveSheetHeight < 520);
    final String scopeNote = _scope == FoodSwapScope.today
        ? copy.todayScopeNote(name)
        : copy.alwaysScopeNote;
    final String saveLabel =
        _scope == FoodSwapScope.today ? copy.saveToday : copy.saveAlways;
    final bool canSave =
        !_saving && !_loading && _selected != null && _candidates != null;

    return PopScope(
      canPop: !_saving,
      child: Directionality(
        textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
        child: SafeArea(
          child: Padding(
            padding: EdgeInsets.only(bottom: keyboardHeight),
            child: SizedBox(
              height: sheetHeight,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  Expanded(
                    child: RadioGroup<String>(
                      groupValue: _selected?.food.id,
                      onChanged: (String? id) {
                        if (_saving || id == null || _candidates == null) {
                          return;
                        }
                        setState(
                          () => _selected = <FoodSwapCandidate>[
                            ..._candidates!.staples,
                            ..._candidates!.search,
                          ].firstWhere(
                            (FoodSwapCandidate candidate) =>
                                candidate.food.id == id,
                          ),
                        );
                      },
                      child: ListView(
                        key: const Key('food_swap_options'),
                        padding: const EdgeInsets.symmetric(horizontal: 16),
                        children: <Widget>[
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            title: Wrap(
                              spacing: 8,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: <Widget>[
                                Text(copy.swapFood(name)),
                                if (mealsCopy.partLabel(_food.part).isNotEmpty)
                                  MealPartTag(
                                    part: _food.part,
                                    label: mealsCopy.partLabel(_food.part),
                                  ),
                              ],
                            ),
                            trailing: IconButton(
                              tooltip: copy.close,
                              onPressed: _saving
                                  ? null
                                  : () => Navigator.of(context).pop(),
                              icon: const Icon(Icons.close),
                            ),
                          ),
                          Text(
                            copy.staysWithin(
                              mealsCopy.mealName(_meal),
                              _calorieRange,
                            ),
                          ),
                          const SizedBox(height: MayosSpacing.xs),
                          Card(
                            shape: const RoundedRectangleBorder(
                              borderRadius: MayosRadii.mediumRadius,
                            ),
                            child: ListTile(
                              title: Text(name),
                              subtitle: Text(
                                '${copy.currentFood} \u00b7 ${mealsCopy.amount(_food.grams)}',
                              ),
                            ),
                          ),
                          Padding(
                            padding: const EdgeInsets.all(16),
                            child: TextField(
                              key: const Key('food_swap_search'),
                              controller: _query,
                              enabled: !_saving,
                              onChanged: _changed,
                              decoration: InputDecoration(
                                labelText: copy.searchHint,
                                prefixIcon: const Icon(Icons.search),
                                border: const OutlineInputBorder(),
                              ),
                            ),
                          ),
                          if (_loading || _saving) ...<Widget>[
                            const LinearProgressIndicator(),
                            const SizedBox(height: MayosSpacing.xs),
                            MayosLoadingLines(
                              _saving
                                  ? LoadingLinesCopy(copy.languageCode).swapSave
                                  : LoadingLinesCopy(
                                      copy.languageCode,
                                    ).swapSearch,
                              style: text.bodySmall?.copyWith(
                                color: c.textSecondary,
                              ),
                            ),
                          ],
                          if (_error != null && _candidates == null) ...<Widget>[
                            Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 16,
                              ),
                              child: Text(
                                _error!,
                                key: const Key('food_swap_error'),
                                style: TextStyle(
                                  color: Theme.of(context).colorScheme.error,
                                ),
                              ),
                            ),
                            TextButton(
                              onPressed: _loading ? null : _search,
                              child: Text(copy.retry),
                            ),
                          ],
                          ..._results(copy),
                          if (compact) ...<Widget>[
                            const SizedBox(height: MayosSpacing.sm),
                            Text(
                              copy.scopeQuestion,
                              key: const Key('food_swap_scope_question'),
                              style: text.titleSmall,
                            ),
                            const SizedBox(height: MayosSpacing.xxs),
                            Text(
                              scopeNote,
                              key: const Key('food_swap_scope_note'),
                              style: text.bodySmall?.copyWith(
                                color: c.textSecondary,
                              ),
                            ),
                            const SizedBox(height: MayosSpacing.xs),
                          ],
                        ],
                      ),
                    ),
                  ),
                  if (_error != null && _candidates != null)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                      child: Text(
                        _error!,
                        key: const Key('food_swap_error'),
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ),
                  Padding(
                    padding: compact
                        ? const EdgeInsets.fromLTRB(16, 6, 16, 6)
                        : const EdgeInsets.fromLTRB(16, 10, 16, 10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        if (!compact) ...<Widget>[
                          Text(
                            copy.scopeQuestion,
                            key: const Key('food_swap_scope_question'),
                            style: text.titleSmall,
                          ),
                          const SizedBox(height: MayosSpacing.xs),
                        ],
                        _scopeSegments(copy, c),
                        if (!compact) ...<Widget>[
                          const SizedBox(height: MayosSpacing.xs),
                          Text(
                            scopeNote,
                            key: const Key('food_swap_scope_note'),
                            style: text.bodySmall?.copyWith(
                              color: c.textSecondary,
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                  const Divider(height: 1),
                  if (compact)
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 6, 16, 6),
                      child: Row(
                        children: <Widget>[
                          TextButton(
                            onPressed: _saving
                                ? null
                                : () => Navigator.of(context).pop(),
                            child: Text(copy.cancel),
                          ),
                          const SizedBox(width: MayosSpacing.xs),
                          Expanded(
                            child: FilledButton(
                              key: const Key('save_food_swap'),
                              onPressed: canSave ? _save : null,
                              child: FittedBox(
                                fit: BoxFit.scaleDown,
                                child: Text(saveLabel, maxLines: 1),
                              ),
                            ),
                          ),
                        ],
                      ),
                    )
                  else ...<Widget>[
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                      child: FilledButton(
                        key: const Key('save_food_swap'),
                        onPressed: canSave ? _save : null,
                        child: Text(saveLabel),
                      ),
                    ),
                    TextButton(
                      onPressed:
                          _saving ? null : () => Navigator.of(context).pop(),
                      child: Text(copy.cancel),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _scopeSegments(FoodSwapCopy copy, MayosThemeExtension c) {
    final bool isToday = _scope == FoodSwapScope.today;
    return Semantics(
      container: true,
      label: copy.scopeQuestion,
      child: Container(
        key: const Key('food_swap_scope_switch'),
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: c.surfaceSunken,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: c.border),
        ),
        child: Row(
          children: <Widget>[
            Expanded(
              child: MayosSegmentButton(
                key: const Key('food_swap_scope_today'),
                label: copy.todayOnly,
                selected: isToday,
                enabled: !_saving,
                onTap: isToday || _saving
                    ? null
                    : () => _selectScope(FoodSwapScope.today),
              ),
            ),
            const SizedBox(width: 4),
            Expanded(
              child: MayosSegmentButton(
                key: const Key('food_swap_scope_always'),
                label: copy.always,
                selected: !isToday,
                enabled: !_saving,
                onTap: !isToday || _saving
                    ? null
                    : () => _selectScope(FoodSwapScope.always),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// With a search term, what the Player searched for comes first and the
  /// Staples follow (#974); an empty search shows the Staples as before.
  List<Widget> _results(FoodSwapCopy copy) {
    if (_loading || _candidates == null) return const <Widget>[];
    final TextStyle? heading = Theme.of(context).textTheme.titleMedium;
    final bool searching = _query.text.trim().isNotEmpty;
    final List<Widget> staples = <Widget>[
      Text(
        searching
            ? copy.otherStaples(
                // The part of the meal being swapped: yogurt is named by its
                // carbs, but the choices here are proteins (#1252).
                PlannedMealsCopy(copy.languageCode).partLabel(
                  _food.part.isNotEmpty &&
                          (_food.role == 'protein' || _food.role == 'carb')
                      ? _food.role
                      : _food.part,
                ),
              )
            : copy.nextStaples,
        key: const Key('food_swap_staples_heading'),
        style: heading,
      ),
      if (_candidates!.staples.isEmpty) Text(copy.noStaples),
      for (final FoodSwapCandidate candidate in _candidates!.staples)
        _tile(candidate, copy, 'staple'),
    ];
    final List<Widget> warningNote = <Widget>[
      if (<FoodSwapCandidate>[..._candidates!.staples, ..._candidates!.search]
          .any((FoodSwapCandidate candidate) =>
              _limitWarning(candidate, copy) != null))
        Padding(
          padding: const EdgeInsets.only(top: MayosSpacing.xs),
          child: Text(
            copy.limitWarningNote,
            key: const Key('food_swap_limit_note'),
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  color: MayosTheme.of(context).textSecondary,
                ),
          ),
        ),
    ];
    if (!searching) return <Widget>[...staples, ...warningNote];
    return <Widget>[
      Text(
        copy.searchResults,
        key: const Key('food_swap_search_heading'),
        style: heading,
      ),
      if (_candidates!.search.isEmpty) Text(copy.noResults),
      for (final FoodSwapCandidate candidate in _candidates!.search)
        _tile(candidate, copy, 'search'),
      const SizedBox(height: MayosSpacing.sm),
      ...staples,
      ...warningNote,
    ];
  }

  String? _limitWarning(FoodSwapCandidate candidate, FoodSwapCopy copy) =>
      candidate.allowed ? candidate.limitWarning[copy.languageCode] : null;

  String? _mealGap(FoodSwapCandidate candidate, FoodSwapCopy copy) {
    final FoodSwapMealGap? gap = candidate.mealGap;
    return !candidate.allowed || gap == null ? null : copy.mealGapLine(gap);
  }

  Widget _tile(FoodSwapCandidate candidate, FoodSwapCopy copy, String source) {
    final bool isSelected = _selected?.food.id == candidate.food.id;
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextStyle? adjustedStyle = Theme.of(context).textTheme.bodySmall
        ?.copyWith(color: c.textSecondary);
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: MayosRadii.mediumRadius,
        side: BorderSide(
          color: isSelected ? c.selectedBorder : c.border,
        ),
      ),
      child: ListTile(
        key: Key('food_swap_${source}_${candidate.food.id}'),
        selected: isSelected,
        leading: Radio<String>(
          value: candidate.food.id,
          enabled: candidate.allowed && !_saving,
        ),
        onTap: !candidate.allowed || _saving
            ? null
            : () => setState(() => _selected = candidate),
        // The option's food profile, read-only (#999). A compact icon in
        // the title row keeps the option the same height as before.
        title: Row(
          children: <Widget>[
            Expanded(child: Text(candidate.food.displayName(copy.isArabic))),
            IconButton(
              key: Key('food_swap_profile_${candidate.food.id}'),
              tooltip: copy.foodProfile,
              onPressed: _saving
                  ? null
                  : () => openFoodProfile(context, foodId: candidate.food.id),
              constraints: const BoxConstraints.tightFor(
                width: 28,
                height: 24,
              ),
              padding: EdgeInsets.zero,
              iconSize: 18,
              style: IconButton.styleFrom(
                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
              ),
              icon: const Icon(Icons.info_outline),
            ),
          ],
        ),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            if (candidate.food.restrictionReasons.isNotEmpty)
              FoodRestrictionBadge(
                reasons: candidate.food.restrictionReasons,
                copy: copy,
              ),
            if (candidate.allowed)
              Text(
                copy.optionAmount(
                  candidate.grams!,
                  candidate.food.nutrients.forGrams(candidate.grams!).kcal,
                ),
              ),
            Text(
              candidate.allowed
                  ? copy.preview(
                      candidate.grams!,
                      candidate.calories!,
                      candidate.protein!,
                    )
                  : copy.unavailableSwap,
            ),
            if (_mealGap(candidate, copy) case final String gap)
              Padding(
                padding: const EdgeInsets.only(top: MayosSpacing.xs),
                child: FoodBudgetNote(
                  gap,
                  key: Key('food_swap_gap_${candidate.food.id}'),
                ),
              ),
            if (_limitWarning(candidate, copy) case final String warning)
              Padding(
                padding: const EdgeInsets.only(top: MayosSpacing.xs),
                child: FoodBudgetNote(
                  warning,
                  key: Key('food_swap_limit_${candidate.food.id}'),
                ),
              ),
            if (isSelected &&
                candidate.allowed &&
                candidate.adjustedFoods.isNotEmpty) ...<Widget>[
              const SizedBox(height: MayosSpacing.xs),
              Text(
                copy.adjustedFoodsLabel,
                style: adjustedStyle,
              ),
              for (final FoodSwapAdjustedFood adjusted
                  in candidate.adjustedFoods)
                Text(
                  copy.adjustedFoodLine(
                    adjusted.displayName(copy.isArabic),
                    adjusted.gramsBefore,
                    adjusted.gramsAfter,
                  ),
                  semanticsLabel: copy.adjustedFoodSemantics(
                    adjusted.displayName(copy.isArabic),
                    adjusted.gramsBefore,
                    adjusted.gramsAfter,
                  ),
                  style: adjustedStyle,
                ),
            ],
          ],
        ),
      ),
    );
  }
}
