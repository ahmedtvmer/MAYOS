import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/day_type_copy.dart';
import '../../../core/display_language/food_swap_copy.dart';
import '../../../core/display_language/food_swap_request_copy.dart';
import '../../../core/display_language/nutrition_copy.dart';
import '../../../core/display_language/meal_edit_copy.dart';
import '../../../core/display_language/planned_meals_copy.dart';
import '../../../core/food_log_models.dart';
import '../../../core/food_swap_models.dart';
import '../../../core/meal_edit_models.dart';
import '../../../core/planned_meals_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';
import 'day_comparison_sheet.dart';
import 'day_type_switch.dart';
import 'food_swap_requests.dart';
import 'fit_two_lines_text.dart';
import 'food_profile_screen.dart';
import 'food_swap_sheet.dart';
import 'meal_edit_screen.dart';
import 'meal_part_tag.dart';
import '../tour/tour_controller.dart';
import '../tour/tour_targets.dart';
import 'nutrition_tile.dart';
import 'training_days_sheet.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

class TodayMeals extends ConsumerStatefulWidget {
  const TodayMeals({
    required this.onLogged,
    this.revision = 0,
    this.loggedEntries = const <FoodLogEntry>[],
    this.pastPlan,
    this.cardioAdjustmentKcal = 0,
    super.key,
  });

  final VoidCallback onLogged;
  final int revision;
  final List<FoodLogEntry> loggedEntries;
  final PlannedMeals? pastPlan;

  /// What extra cardio added to the day's target (#739).
  final int cardioAdjustmentKcal;

  @override
  ConsumerState<TodayMeals> createState() => _TodayMealsState();
}

class _TodayMealsState extends ConsumerState<TodayMeals> {
  PlannedMeals? _plan;
  String? _error;
  bool _busy = false;
  bool _showHints = false;
  int _request = 0;
  int? _ownNutritionRevision;
  /// Busy saving a change, rather than loading the meals.
  bool _changing = false;

  /// The day type the Player tapped, until the server has saved it (#1369).
  String? _wantedDayType;

  /// Whether that tap was Undo, which forgets the choice instead of saving one.
  bool _undoing = false;
  bool _promptScheduled = false;
  bool _promptOpen = false;
  final Set<String> _loggedSlots = <String>{};

  @override
  void initState() {
    super.initState();
    if (widget.pastPlan != null) {
      _plan = widget.pastPlan;
    } else {
      _load();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (ModalRoute.of(context)?.isCurrent == false) {
      _ownNutritionRevision = null;
    }
    _maybeScheduleTrainingDaysPrompt();
  }

  @override
  void didUpdateWidget(TodayMeals oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.pastPlan != null) {
      _plan = widget.pastPlan;
    } else if (oldWidget.revision != widget.revision) {
      if (_ownNutritionRevision != null &&
          ref.read(playerNutritionRevisionProvider) == _ownNutritionRevision) {
        return;
      }
      _ownNutritionRevision = null;
      _loggedSlots.clear();
      _load();
    }
  }

  @override
  void dispose() {
    super.dispose();
  }

  Future<void> _load({bool preserveError = false}) async {
    final int request = ++_request;
    setState(() {
      _busy = true;
      _changing = false;
      if (!preserveError) _error = null;
    });
    try {
      final PlannedMeals plan = await ref
          .read(apiClientProvider)
          .plannedMeals();
      if (mounted && request == _request) {
        setState(() {
          if (_plan?.planVersionId != plan.planVersionId ||
              _plan?.date != plan.date) {
            _loggedSlots.clear();
          }
          _plan = plan;
        });
        ref.read(hasOwnMealsProvider.notifier).state = plan.hasOwnMeals;
        _maybeScheduleTrainingDaysPrompt();
      }
    } on ApiException catch (error) {
      if (mounted && request == _request)
        setState(() => _error = displayCopyOf(context).failureMessage(apiFailureMessage(error)));
    } finally {
      if (mounted && request == _request) {
        setState(() => _busy = false);
        unawaited(_saveWantedDayType());
      }
    }
  }

  bool _isNutritionVisible() {
    if (!mounted) return false;
    if (!TickerMode.of(context)) return false;
    final ModalRoute<dynamic>? route = ModalRoute.of(context);
    return route == null || route.isCurrent;
  }

  bool _shouldAutoOpenTrainingDaysPrompt() {
    final PlannedMeals? plan = _plan;
    if (widget.pastPlan != null || _error != null || plan == null) return false;
    if (plan.status != 'ready' || plan.author != 'Player') return false;
    if (plan.hasTrainingSchedule != false || plan.trainingDaysPromptSeen) {
      return false;
    }
    if (ref.read(trainingDaysPromptShownInSessionProvider)) return false;
    if (ref.read(tourControllerProvider) != null) return false;
    return _isNutritionVisible();
  }

  void _maybeScheduleTrainingDaysPrompt() {
    if (_promptScheduled || _promptOpen) return;
    if (!_shouldAutoOpenTrainingDaysPrompt()) return;
    _promptScheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      _promptScheduled = false;
      if (!mounted || _promptOpen || !_shouldAutoOpenTrainingDaysPrompt()) {
        return;
      }
      _promptOpen = true;
      ref.read(trainingDaysPromptShownInSessionProvider.notifier).state = true;
      unawaited(
        ref
            .read(apiClientProvider)
            .markTrainingDaysPromptSeen()
            .catchError((Object _) {}),
      );
      try {
        final bool? saved = await showTrainingDaysSheet(context);
        if (saved == true && mounted) {
          _afterTrainingDaysSaved();
        }
      } finally {
        _promptOpen = false;
      }
    });
  }

  /// Shows the tapped day at once and saves it as soon as nothing else is
  /// loading or saving, so no tap is lost (#1369).
  void _switchDayType(String dayType, {bool undo = false}) {
    if (_plan?.date == null) return;
    setState(() {
      _wantedDayType = dayType;
      _undoing = undo;
      _error = null;
    });
    unawaited(_saveWantedDayType());
  }

  /// The Player's last tap wins: a tap during a save is saved right after it.
  Future<void> _saveWantedDayType() async {
    bool saved = false;
    while (mounted && !_busy && _wantedDayType != null) {
      final PlannedMeals plan = _plan!;
      final String dayType = _wantedDayType!;
      if (plan.date == null || dayType == plan.dayType) {
        setState(() => _wantedDayType = null);
        break;
      }
      setState(() {
        _busy = true;
        _changing = true;
      });
      try {
        final ApiClient api = ref.read(apiClientProvider);
        final PlannedMeals updated = _undoing
            ? await api.clearNutritionDayType(plan.date!)
            : await api.setNutritionDayType(plan.date!, dayType);
        if (!mounted) return;
        saved = true;
        setState(() {
          _request++;
          _plan = updated;
          _loggedSlots.clear();
          _busy = false;
          if (_wantedDayType == dayType) _wantedDayType = null;
        });
      } on ApiException catch (error) {
        if (!mounted) return;
        setState(() {
          _busy = false;
          // Back to the saved day, unless the Player already tapped another.
          if (_wantedDayType == dayType) {
            _wantedDayType = null;
            _error =
                displayCopyOf(context).failureMessage(apiFailureMessage(error));
          }
        });
        if (error.statusCode == 409) await _load(preserveError: true);
      }
    }
    if (!mounted || !saved) return;
    ref.read(playerDayTypeRevisionProvider.notifier).state++;
    resyncLocalReminders(ref);
  }

  Future<void> _openComparisonSheet() async {
    await showDayComparisonSheet(
      context,
      onSetTrainingDays: _openTrainingDaysSheet,
    );
  }

  Future<void> _openTrainingDaysSheet() async {
    final bool? saved = await showTrainingDaysSheet(context);
    if (saved == true && mounted) {
      _afterTrainingDaysSaved();
    }
  }

  void _afterTrainingDaysSaved() {
    final int nextRevision = ref.read(playerNutritionRevisionProvider) + 1;
    _ownNutritionRevision = nextRevision;
    ref.read(playerNutritionRevisionProvider.notifier).state = nextRevision;
    resyncLocalReminders(ref);
    _load();
  }

  Future<void> _log(String slot, PlannedMealsCopy copy) async {
    if (_busy || _plan == null) return;
    setState(() {
      _busy = true;
      _changing = true;
      _error = null;
    });
    try {
      await ref.read(apiClientProvider).logPlannedMeal(_plan!, slot);
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(copy.logged)));
      setState(() => _loggedSlots.add(slot));
      widget.onLogged();
    } on ApiException catch (error) {
      if (mounted) setState(() => _error = displayCopyOf(context).failureMessage(apiFailureMessage(error)));
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        unawaited(_saveWantedDayType());
      }
    }
  }

  Future<void> _swap(PlannedMeal meal, PlannedFood food) async {
    final FoodSwapCopy copy = FoodSwapCopy(ref.read(displayLanguageProvider));
    final FoodSwapTarget target = FoodSwapTarget(
      plan: _plan!,
      slot: meal.slot,
      role: food.role,
    );
    final FoodSwapScope? scope = await showModalBottomSheet<FoodSwapScope>(
      context: context,
      isScrollControlled: true,
      isDismissible: false,
      enableDrag: false,
      builder: (_) => FoodSwapSheet(target: target),
    );
    if (!mounted) return;
    if (scope != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            scope == FoodSwapScope.today ? copy.savedToday : copy.saved,
          ),
        ),
      );
    }
    await _load();
  }

  Future<void> _edit(PlannedMeal meal) async {
    final FoodSwapScope? scope = await Navigator.of(context).push<FoodSwapScope>(
      MaterialPageRoute<FoodSwapScope>(
        builder: (_) =>
            MealEditScreen(target: MealEditTarget(plan: _plan!, meal: meal)),
      ),
    );
    if (!mounted || scope == null) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          MealEditCopy(ref.read(displayLanguageProvider)).saved(scope),
        ),
      ),
    );
    // The week's cost and the shopping list follow the new foods.
    final int nextRevision = ref.read(playerNutritionRevisionProvider) + 1;
    _ownNutritionRevision = nextRevision;
    ref.read(playerNutritionRevisionProvider.notifier).state = nextRevision;
    await _load();
  }

  Future<void> _undoTodaySwap(PlannedMeal meal, PlannedFood food) async {
    final PlannedMeals? plan = _plan;
    if (_busy || plan == null || plan.date == null || plan.dayType == null) {
      return;
    }
    final FoodSwapCopy copy = FoodSwapCopy(ref.read(displayLanguageProvider));
    final FoodSwapTarget target = FoodSwapTarget(
      plan: plan,
      slot: meal.slot,
      role: food.role,
    );
    setState(() {
      _busy = true;
      _changing = true;
      _error = null;
    });
    try {
      await ref.read(apiClientProvider).undoTodaySwap(target);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(copy.undone)),
      );
      await _load();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
        _busy = false;
      });
      await _load(preserveError: true);
    }
  }

  Future<void> _openProfile(PlannedMeal meal, PlannedFood food) async {
    final FoodSwapScope? scope = await openFoodProfile(
      context,
      foodId: food.id,
      plannedGrams: food.grams,
      swapTarget: _canSwapFood(meal, food)
          ? FoodSwapTarget(plan: _plan!, slot: meal.slot, role: food.role)
          : null,
    );
    if (!mounted || scope == null) return;
    final FoodSwapCopy copy = FoodSwapCopy(ref.read(displayLanguageProvider));
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          scope == FoodSwapScope.today ? copy.savedToday : copy.saved,
        ),
      ),
    );
    await _load();
  }

  Future<void> _requestSwap(PlannedMeal meal, int foodIndex) async {
    final bool? sent = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) =>
          RequestFoodSwapDialog(plan: _plan!, meal: meal, foodIndex: foodIndex),
    );
    if (!mounted || sent != true) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          FoodSwapRequestCopy(ref.read(displayLanguageProvider)).sent,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<TourSession?>(tourControllerProvider, (
      TourSession? previous,
      TourSession? next,
    ) {
      if (previous != null && next == null) {
        _maybeScheduleTrainingDaysPrompt();
      }
    });
    final PlannedMealsCopy copy = PlannedMealsCopy(
      ref.watch(displayLanguageProvider),
    );
    final bool showSwitch =
        widget.pastPlan == null &&
        _plan != null &&
        _plan!.scheduledDayType != null &&
        (_plan!.status == 'ready' ||
            (_plan!.dayTypeChanged && _plan!.status != 'disabled'));
    if (_error == null &&
        (_plan == null ||
            (_plan!.status != 'ready' && !_plan!.enabled && !showSwitch))) {
      return widget.pastPlan == null
          ? const TourTarget(id: 'nutrition_day_switch', child: SizedBox.shrink())
          : const SizedBox.shrink();
    }
    final Widget heading = Text(
      copy.title,
      style: Theme.of(context).textTheme.titleLarge,
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: Directionality(
        textDirection: copy.arabic ? TextDirection.rtl : TextDirection.ltr,
        child: NutritionCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                children: <Widget>[
                  Expanded(
                    child: !showSwitch && widget.pastPlan == null
                        ? TourTarget(id: 'nutrition_day_switch', child: heading)
                        : heading,
                  ),
                  if (widget.pastPlan == null && _plan?.canRequestSwap == true)
                    const FoodSwapRequestsEntry(),
                ],
              ),
              if (!showSwitch) ..._progressAndError(copy),
              if (_plan != null) ..._contents(copy, showSwitch: showSwitch),
            ],
          ),
        ),
      ),
    );
  }

  /// Sits below the day switch, so its buttons never move under a finger.
  List<Widget> _progressAndError(PlannedMealsCopy copy) => <Widget>[
    if (_busy) ...<Widget>[
      const LinearProgressIndicator(),
      const SizedBox(height: MayosSpacing.xs),
      MayosLoadingLines(
        _changing
            ? LoadingLinesCopy(copy.arabic ? 'ar' : 'en').mealChange
            : LoadingLinesCopy(copy.arabic ? 'ar' : 'en').plannedMeals,
        style: Theme.of(context).textTheme.bodySmall?.copyWith(
          color: MayosTheme.of(context).textSecondary,
        ),
      ),
    ],
    if (_error != null) ...<Widget>[
      Text(
        _error!,
        style: TextStyle(color: Theme.of(context).colorScheme.error),
      ),
      TextButton(
        onPressed: _busy ? null : _load,
        child: Text(copy.retry),
      ),
    ],
  ];

  List<Widget> _contents(
    PlannedMealsCopy copy, {
    required bool showSwitch,
  }) {
    final PlannedMeals plan = _plan!;
    final List<Widget> contents = <Widget>[
      if (showSwitch && plan.status != 'ready') ...<Widget>[
        if (plan.author == 'Coach') Text(copy.coach),
        _dayTypeSwitch(plan, copy, showHintsButton: false),
        ..._progressAndError(copy),
        const SizedBox(height: MayosSpacing.xs),
      ],
      ..._planNotices(plan, copy, includeCoachLabel: !showSwitch),
    ];
    if (plan.status == 'ready') {
      contents.addAll(_tableContents(plan, copy, showSwitch: showSwitch));
    }
    return contents;
  }

  List<Widget> _planNotices(
    PlannedMeals plan,
    PlannedMealsCopy copy, {
    bool includeCoachLabel = true,
  }) => <Widget>[
    if (includeCoachLabel && plan.author == 'Coach' && plan.status != 'ready')
      Text(copy.coach),
    if (plan.targetsChanged) Text(copy.targetsChanged),
    if (plan.status == 'unavailable')
      Text(
        plan.reason == 'targets'
            ? copy.targetsNeeded
            : plan.reason == 'coach'
            ? copy.coachTargetsOnly
            : plan.reason == 'protein_limit'
            ? copy.proteinLimit
            : plan.reason == 'limits'
            ? copy.limitsReached
            : plan.reason == 'before_training'
            ? copy.beforeTraining
            : plan.reason == 'staples' &&
                  plan.missingSlot != null &&
                  plan.missingRole != null
            ? copy.missingFood(plan.missingSlot!, plan.missingRole!)
            : copy.unavailable,
      ),
  ];

  Widget _dayTypeSwitch(
    PlannedMeals plan,
    PlannedMealsCopy copy, {
    required bool showHintsButton,
  }) => DayTypeSwitch(
    dayType:
        _wantedDayType ?? plan.dayType ?? plan.scheduledDayType ?? 'rest_day',
    dayTypeChanged: _wantedDayType == null
        ? plan.dayTypeChanged
        : _wantedDayType != plan.scheduledDayType,
    isCoachPlan: plan.author == 'Coach',
    hasTrainingSchedule: plan.hasTrainingSchedule,
    copy: DayTypeCopy(copy.language),
    hintsButton: showHintsButton ? _hintsButton(copy) : null,
    onSelect: _switchDayType,
    onUndo: () => _switchDayType(plan.scheduledDayType!, undo: true),
    onOpenComparison: _openComparisonSheet,
    onOpenTrainingDays: _openTrainingDaysSheet,
  );

  List<Widget> _tableContents(
    PlannedMeals plan,
    PlannedMealsCopy copy, {
    required bool showSwitch,
  }) {
    return <Widget>[
      if (plan.author == 'Coach') Text(copy.coach),
      if (showSwitch) ...<Widget>[
        _dayTypeSwitch(plan, copy, showHintsButton: true),
        ..._progressAndError(copy),
      ] else
        Row(
          children: <Widget>[
            Expanded(
              child: Text(
                plan.dayType == 'training_day'
                    ? copy.trainingDay
                    : copy.restDay,
              ),
            ),
            _hintsButton(copy),
          ],
        ),
      if (_showHints) _hintsBox(copy),
      _waitForTheTappedDay(
        plan,
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            if (plan.author == 'Player') ..._playerMealNotes(plan, copy),
            for (final PlannedMeal meal in plan.meals)
              ..._mealNotes(plan, meal, copy),
            const SizedBox(height: MayosSpacing.xs),
            if (widget.pastPlan == null)
              TourTarget(id: 'guide_meals', child: _mealTable(plan, copy))
            else
              _mealTable(plan, copy),
          ],
        ),
      ),
    ];
  }

  /// The other day's meals stay in place, faded and locked, until the meals of
  /// the tapped day arrive, so none is logged or changed by mistake.
  Widget _waitForTheTappedDay(PlannedMeals plan, Widget meals) {
    final bool waiting =
        _wantedDayType != null && _wantedDayType != plan.dayType;
    return ExcludeSemantics(
      excluding: waiting,
      child: IgnorePointer(
        key: const Key('planned_meals_of_the_day'),
        ignoring: waiting,
        child: Opacity(opacity: waiting ? 0.4 : 1, child: meals),
      ),
    );
  }

  List<Widget> _playerMealNotes(
    PlannedMeals plan,
    PlannedMealsCopy copy,
  ) => <Widget>[
    if (plan.gapNote[copy.language] != null) Text(plan.gapNote[copy.language]!),
    if (widget.pastPlan == null) Text(copy.swapHint),
  ];

  List<Widget> _mealNotes(
    PlannedMeals plan,
    PlannedMeal meal,
    PlannedMealsCopy copy,
  ) => <Widget>[
    if (meal.note.isNotEmpty) Text(meal.note),
    if (plan.author == 'Coach' && meal.targetDeviation.isNotEmpty)
      Text(copy.deviation(meal.targetDeviation)),
  ];

  bool _isLogged(PlannedMeal meal) {
    if (_loggedSlots.contains(meal.slot)) return true;
    return meal.foods.isNotEmpty &&
        meal.foods.every(
          (PlannedFood food) =>
              food.id.isNotEmpty &&
              widget.loggedEntries
                      .where(
                        (FoodLogEntry entry) =>
                            (entry.mealSlot ?? entry.mealLabel) == meal.slot &&
                            entry.food.id == food.id,
                      )
                      .fold<double>(
                        0,
                        (double grams, FoodLogEntry entry) =>
                            grams + entry.grams,
                      ) >=
                  food.grams,
        );
  }

  Widget _mealTable(PlannedMeals plan, PlannedMealsCopy copy) {
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        final List<double> widths = _numberWidths(constraints.maxWidth);
        final double foodWidth =
            constraints.maxWidth - widths.fold<double>(0, (a, b) => a + b);
        final List<String> columns = _columnNames(copy);
        return Column(
          children: <Widget>[
            _tableRow(_headerRow(copy), foodWidth, widths, columns),
            for (final _MealTableRow row in _mealRows(plan, copy))
              _tableRow(row, foodWidth, widths, columns),
            _tableRow(_dayTotalRow(plan, copy), foodWidth, widths, columns),
            _tableRow(_targetRow(plan, copy), foodWidth, widths, columns),
            if (widget.cardioAdjustmentKcal > 0)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Text(
                  copy.targetFromCardio(widget.cardioAdjustmentKcal),
                  key: const Key('planned_meals_cardio'),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ),
          ],
        );
      },
    );
  }

  /// Spoken names of the number columns, so a screen reader says
  /// "Protein: 30" instead of a bare number (#753).
  List<String> _columnNames(PlannedMealsCopy copy) {
    final NutritionCopy nutrition = NutritionCopy(copy.language);
    return <String>[
      copy.amountColumn,
      nutrition.calories,
      nutrition.protein,
      nutrition.carbsShort,
      nutrition.fat,
    ];
  }

  /// Amount, kcal, P, C, F: narrow fixed columns so the whole table fits the
  /// phone width with no sideways scrolling (#974); the food column takes the
  /// rest. On a very narrow screen every number column shrinks together.
  static const List<double> _numberColumnWidths = <double>[64, 44, 36, 36, 36];
  static const double _minFoodWidth = 120;

  List<double> _numberWidths(double tableWidth) {
    final double numbers = _numberColumnWidths.fold<double>(0, (a, b) => a + b);
    final double scale = tableWidth >= numbers + _minFoodWidth
        ? 1
        : ((tableWidth - _minFoodWidth) / numbers).clamp(0.5, 1.0).toDouble();
    return <double>[for (final double width in _numberColumnWidths) width * scale];
  }

  _MealTableRow _headerRow(PlannedMealsCopy copy) => _MealTableRow(
    id: 'header',
    food: Text(
      copy.foodColumn,
      style: Theme.of(context).textTheme.labelLarge
          ?.copyWith(fontWeight: FontWeight.bold),
    ),
    values: <String>[copy.amountColumn, 'kcal', 'P', 'C', 'F'],
    kind: _MealTableRowKind.header,
  );

  Iterable<_MealTableRow> _mealRows(
    PlannedMeals plan,
    PlannedMealsCopy copy,
  ) sync* {
    bool taggedSwapTour = false;
    for (final PlannedMeal meal in plan.meals) {
      yield _mealSummaryRow(meal, copy);
      for (final (int index, PlannedFood food) in meal.foods.indexed) {
        final bool isSwapOrUndo =
            _canUndoTodaySwap(meal, food) || _canSwapFood(meal, food);
        final bool wrapSwapTour = isSwapOrUndo && !taggedSwapTour;
        if (wrapSwapTour) taggedSwapTour = true;
        yield _foodRow(
          meal,
          food,
          index,
          copy,
          wrapSwapTourTarget: wrapSwapTour,
        );
      }
    }
  }

  _MealTableRow _mealSummaryRow(PlannedMeal meal, PlannedMealsCopy copy) =>
      _MealTableRow(
        id: 'meal_${meal.slot}',
        food: _mealCell(meal, copy),
        values: <String>['', ..._macroValues(meal.totals)],
        amountAction: _mealAction(meal, copy),
        kind: _MealTableRowKind.meal,
        // A logged meal's summary row is muted like its foods (#753).
        muted: _isLogged(meal),
      );

  _MealTableRow _foodRow(
    PlannedMeal meal,
    PlannedFood food,
    int index,
    PlannedMealsCopy copy, {
    bool wrapSwapTourTarget = false,
  }) => _MealTableRow(
    id: 'food_${meal.slot}_$index',
    food: _foodCell(meal, food, copy),
    values: <String>[
      copy.foodAmount(food.grams, food.portionLabel, food.portionGrams),
      ..._macroValues(food.macros),
    ],
    // Swap sits under the amount, so the name keeps the food column (Thomas,
    // 2026-12-07).
    amountAction: _foodActionFor(
      meal,
      food,
      index,
      copy,
      wrapSwapTourTarget: wrapSwapTourTarget,
    ),
    kind: _MealTableRowKind.food,
    muted: _isLogged(meal),
  );

  _MealTableRow _dayTotalRow(PlannedMeals plan, PlannedMealsCopy copy) =>
      _MealTableRow(
        id: 'day_total',
        food: Text(
          copy.dayTotal,
          style: Theme.of(context).textTheme.titleSmall
              ?.copyWith(fontWeight: FontWeight.bold),
        ),
        values: <String>['', ..._macroValues(plan.dayTotals)],
        kind: _MealTableRowKind.total,
      );

  _MealTableRow _targetRow(PlannedMeals plan, PlannedMealsCopy copy) {
    return _MealTableRow(
      id: 'target',
      food: Text(
        copy.target,
        style: Theme.of(context).textTheme.bodyMedium
            ?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
      ),
      values: <String>['', ..._macroValues(plan.targets)],
      kind: _MealTableRowKind.target,
      muted: true,
    );
  }

  /// The meal name has the whole food column: one line, shrinking a little
  /// if needed, wrapping only at a whole word (Thomas, 2026-12-07). Its Log
  /// button sits in the amount column ([_mealAction]).
  ///
  /// A meal the Player may change has a pencil after its name; tapping either
  /// opens the editor (#1271, Thomas 2026-12-27). Under it: the "today only"
  /// mark.
  Widget _mealCell(PlannedMeal meal, PlannedMealsCopy copy) {
    final bool canEdit =
        widget.pastPlan == null && _plan!.canEditMeals && !_isLogged(meal);
    if (!canEdit && !meal.editedToday) return _mealTitle(meal, copy);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        SizedBox(
          width: double.infinity,
          child: canEdit
              ? _editableMealTitle(meal, copy)
              : _mealTitle(meal, copy),
        ),
        if (meal.editedToday) ...<Widget>[
          const SizedBox(height: 4),
          _todayOnlyMark(
            Key('today_edit_badge_${meal.slot}'),
            FoodSwapCopy(copy.language),
          ),
        ],
      ],
    );
  }

  Widget _editableMealTitle(PlannedMeal meal, PlannedMealsCopy copy) {
    final String label = MealEditCopy(copy.language).editMeal(meal);
    final VoidCallback? onTap = _busy ? null : () => _edit(meal);
    return Semantics(
      button: true,
      enabled: onTap != null,
      label: label,
      onTap: onTap,
      excludeSemantics: true,
      child: Tooltip(
        message: label,
        child: InkWell(
          key: Key('edit_planned_${meal.slot}'),
          onTap: onTap,
          borderRadius: BorderRadius.circular(8),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 44),
            child: Row(
              children: <Widget>[
                Flexible(child: _mealTitle(meal, copy)),
                const SizedBox(width: 4),
                Icon(
                  Icons.edit_outlined,
                  size: 16,
                  // Soft gray: the brand red is hard to see on dark.
                  color: MayosTheme.of(context).textSecondary,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _todayOnlyMark(Key key, FoodSwapCopy swapCopy) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      key: key,
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: c.selectedSurface,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(
        widget.pastPlan != null ? swapCopy.thatDayOnly : swapCopy.todayOnly,
        style: Theme.of(context).textTheme.labelSmall?.copyWith(
              fontWeight: FontWeight.bold,
              color: c.textPrimary,
            ),
      ),
    );
  }

  Widget _mealTitle(PlannedMeal meal, PlannedMealsCopy copy) => FitTwoLinesText(
    _mealName(meal, copy),
    key: Key('meal_name_${meal.slot}'),
    oneLineFirst: true,
    style: Theme.of(context).textTheme.titleSmall?.copyWith(
      fontWeight: FontWeight.bold,
      color: _isLogged(meal)
          ? Theme.of(context).colorScheme.onSurfaceVariant
          : null,
    ),
  );

  /// Log, or the Logged label, in the meal row's amount column (Thomas,
  /// 2026-12-07); it shrinks to the column on small phones (#974).
  Widget? _mealAction(PlannedMeal meal, PlannedMealsCopy copy) {
    if (_isLogged(meal)) {
      return FittedBox(fit: BoxFit.scaleDown, child: _loggedMealLabel(meal, copy));
    }
    return widget.pastPlan == null ? _logMealButton(meal, copy) : null;
  }

  Widget _loggedMealLabel(PlannedMeal meal, PlannedMealsCopy copy) => Container(
    key: Key('logged_planned_${meal.slot}'),
    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
    decoration: BoxDecoration(
      color: Theme.of(context).colorScheme.surfaceContainerHighest,
      borderRadius: BorderRadius.circular(12),
    ),
    child: Text(
      '✓ ${copy.loggedLabel}',
      maxLines: 1,
      softWrap: false,
      style: Theme.of(context).textTheme.labelMedium
          ?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
    ),
  );

  Widget _logMealButton(PlannedMeal meal, PlannedMealsCopy copy) => Tooltip(
    message: copy.logMeal(_mealName(meal, copy)),
    child: OutlinedButton(
      key: Key('log_planned_${meal.slot}'),
      onPressed: _busy ? null : () => _log(meal.slot, copy),
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(44, 44),
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 4),
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
      ),
      child: Text(copy.logAction),
    ),
  );

  Widget _foodCell(PlannedMeal meal, PlannedFood food, PlannedMealsCopy copy) {
    // The name takes the whole cell width with its part tag under it; the
    // swap or undo button is in the amount column (Thomas, 2026-12-07).
    final String label = copy.partLabel(food.part);
    final Widget name = _foodName(meal, food, copy);
    final PlannedFoodTodaySwap? todaySwap = food.todaySwap;
    if (label.isEmpty && todaySwap == null) return name;
    final FoodSwapCopy swapCopy = FoodSwapCopy(copy.language);
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        name,
        if (label.isNotEmpty) ...<Widget>[
          const SizedBox(height: 2),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: FittedBox(
              fit: BoxFit.scaleDown,
              child: MealPartTag(part: food.part, label: label),
            ),
          ),
        ],
        if (todaySwap != null) ...<Widget>[
          const SizedBox(height: 4),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: _todayOnlyMark(
              Key('today_swap_badge_${meal.slot}_${food.role}'),
              swapCopy,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            swapCopy.insteadOf(todaySwap.displayName(copy.arabic)),
            key: Key('today_swap_original_${meal.slot}_${food.role}'),
            style: text.bodySmall?.copyWith(color: c.textSecondary),
          ),
        ],
      ],
    );
  }

  /// Whole words only, at most two lines (Thomas, 2026-12-06). A tap opens
  /// the food profile (#999), which shows the whole name; a food without an
  /// id keeps the tap-for-full-name tooltip.
  Widget _foodName(PlannedMeal meal, PlannedFood food, PlannedMealsCopy copy) {
    final String fullName = copy.arabic ? food.arabicName ?? food.name : food.name;
    final Widget name = FitTwoLinesText(
      fullName,
      style: _isLogged(meal)
          ? TextStyle(
              color: Theme.of(context).colorScheme.onSurfaceVariant
                  .withValues(alpha: 0.7),
            )
          : null,
    );
    if (food.id.isNotEmpty) {
      final Widget link = Semantics(
        button: true,
        child: InkWell(
          key: Key('food_name_${meal.slot}_${food.id}'),
          onTap: () => _openProfile(meal, food),
          child: name,
        ),
      );
      final bool first = meal == _plan!.meals.first && food == meal.foods.first;
      return first ? TourTarget(id: 'food_profile', child: link) : link;
    }
    return Tooltip(
      key: Key('food_name_${meal.slot}_${food.id}'),
      message: fullName,
      triggerMode: TooltipTriggerMode.tap,
      showDuration: const Duration(seconds: 4),
      // The name is already read out; the tooltip would repeat it.
      excludeFromSemantics: true,
      child: name,
    );
  }

  Widget _hintsButton(PlannedMealsCopy copy) => TourTarget(
    id: 'meal_part_hints',
    child: _hintsIconButton(copy),
  );

  Widget _hintsIconButton(PlannedMealsCopy copy) => IconButton(
    key: const Key('planned_meals_hints'),
    tooltip: copy.hintsButton,
    isSelected: _showHints,
    onPressed: () => setState(() => _showHints = !_showHints),
    constraints: const BoxConstraints.tightFor(width: 44, height: 44),
    padding: EdgeInsets.zero,
    icon: const Icon(Icons.info_outline, size: 22),
    selectedIcon: const Icon(Icons.info, size: 22),
  );

  /// Short hints only: what the four numbers mean and how to weigh (#974).
  Widget _hintsBox(PlannedMealsCopy copy) {
    final bool dark = Theme.of(context).brightness == Brightness.dark;
    final TextTheme text = Theme.of(context).textTheme;
    Widget line(String key, Color? color, String hint) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          SizedBox(
            width: 40,
            child: Text(
              key,
              style: text.bodyMedium?.copyWith(
                fontWeight: FontWeight.bold,
                color: color,
              ),
            ),
          ),
          Expanded(child: Text(hint, style: text.bodyMedium)),
        ],
      ),
    );
    return Container(
      key: const Key('planned_meals_hints_box'),
      margin: const EdgeInsets.only(bottom: MayosSpacing.xs),
      padding: const EdgeInsets.all(MayosSpacing.sm),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          line('kcal', null, copy.hintKcal),
          line('P', mealPartColor('protein', dark), copy.hintProtein),
          line('C', mealPartColor('carb', dark), copy.hintCarb),
          line('F', mealPartColor('fat', dark), copy.hintFat),
          const Divider(height: MayosSpacing.md),
          Text(
            copy.hintWeighing,
            style: text.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      ),
    );
  }

  Widget? _foodActionFor(
    PlannedMeal meal,
    PlannedFood food,
    int foodIndex,
    PlannedMealsCopy copy, {
    bool wrapSwapTourTarget = false,
  }) {
    if (_canUndoTodaySwap(meal, food)) {
      final FoodSwapCopy swapCopy = FoodSwapCopy(copy.language);
      final String currentName =
          copy.arabic ? (food.arabicName ?? food.name) : food.name;
      final String originalName = food.todaySwap!.displayName(copy.arabic);
      final Widget button = _foodAction(
        key: Key('undo_today_swap_${meal.slot}_${food.role}'),
        tooltip: swapCopy.undoSwapLabel(
          currentFood: currentName,
          originalFood: originalName,
        ),
        icon: Icons.undo,
        onPressed: _busy ? null : () => _undoTodaySwap(meal, food),
      );
      return wrapSwapTourTarget
          ? TourTarget(id: 'nutrition_today_swap', child: button)
          : button;
    }
    if (_canSwapFood(meal, food)) {
      final Widget button = _foodAction(
        key: Key('swap_${meal.slot}_${food.role}'),
        tooltip: FoodSwapCopy(copy.language).swap,
        icon: Icons.swap_horiz,
        onPressed: _busy ? null : () => _swap(meal, food),
      );
      return wrapSwapTourTarget
          ? TourTarget(id: 'nutrition_today_swap', child: button)
          : button;
    }
    if (_canRequestFoodSwap(meal)) {
      return _foodAction(
        key: Key('request_swap_${meal.slot}_$foodIndex'),
        tooltip: FoodSwapRequestCopy(copy.language).request,
        icon: Icons.swap_horiz,
        onPressed: _busy ? null : () => _requestSwap(meal, foodIndex),
      );
    }
    return null;
  }

  bool _canUndoTodaySwap(PlannedMeal meal, PlannedFood food) =>
      !_isLogged(meal) &&
      widget.pastPlan == null &&
      _plan!.canSwap &&
      _plan!.author == 'Player' &&
      food.role.isNotEmpty &&
      food.todaySwap != null;

  bool _canSwapFood(PlannedMeal meal, PlannedFood food) =>
      !_isLogged(meal) &&
      widget.pastPlan == null &&
      _plan!.canSwap &&
      _plan!.author == 'Player' &&
      food.role.isNotEmpty &&
      food.todaySwap == null;

  bool _canRequestFoodSwap(PlannedMeal meal) =>
      !_isLogged(meal) && widget.pastPlan == null && _plan!.canRequestSwap;

  Widget _foodAction({
    required Key key,
    required String tooltip,
    required IconData icon,
    required VoidCallback? onPressed,
  }) => IconButton(
    key: key,
    tooltip: tooltip,
    onPressed: onPressed,
    constraints: const BoxConstraints.tightFor(width: 44, height: 44),
    padding: EdgeInsets.zero,
    style: IconButton.styleFrom(
      backgroundColor: Theme.of(context).colorScheme.primaryContainer,
      foregroundColor: Theme.of(context).colorScheme.onPrimaryContainer,
      tapTargetSize: MaterialTapTargetSize.shrinkWrap,
    ),
    icon: Icon(icon, size: 18),
  );

  Widget _tableRow(
    _MealTableRow row,
    double foodWidth,
    List<double> numberWidths,
    List<String> columns,
  ) =>
      Container(
        key: Key('planned_meals_row_${row.id}'),
        decoration: _rowDecoration(row),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            _fixedFoodCell(row, foodWidth),
            _numberCells(row, numberWidths, columns),
          ],
        ),
      );

  BoxDecoration _rowDecoration(_MealTableRow row) {
    final ColorScheme colors = Theme.of(context).colorScheme;
    final Color background =
        row.kind == _MealTableRowKind.header ||
            row.kind == _MealTableRowKind.total
        ? colors.surfaceContainerHighest
        : Colors.transparent;
    return BoxDecoration(
      color: background,
      border: Border(
        bottom: BorderSide(color: Theme.of(context).dividerColor),
        top: row.kind == _MealTableRowKind.header
            ? BorderSide(color: Theme.of(context).dividerColor)
            : BorderSide.none,
      ),
    );
  }

  Widget _fixedFoodCell(_MealTableRow row, double width) => SizedBox(
    key: Key('planned_meals_food_${row.id}'),
    width: width,
    child: Padding(
      padding: EdgeInsetsDirectional.only(
        // Food rows sit indented under their meal (#753).
        start: row.kind == _MealTableRowKind.food
            ? MayosSpacing.xs + MayosSpacing.md
            : MayosSpacing.xs,
        end: MayosSpacing.xs / 2,
        top: MayosSpacing.xs,
        bottom: MayosSpacing.xs,
      ),
      child: row.food,
    ),
  );

  Widget _numberCells(
    _MealTableRow row,
    List<double> widths,
    List<String> columns,
  ) {
    final TextStyle? style =
        (row.kind == _MealTableRowKind.header
                ? Theme.of(context).textTheme.labelLarge
                : Theme.of(context).textTheme.bodyMedium)
            ?.copyWith(
              fontWeight: row.bold ? FontWeight.bold : FontWeight.normal,
              color: row.muted
                  ? Theme.of(context).colorScheme.onSurfaceVariant
                  : null,
            );
    return Row(
      key: Key('planned_meals_numbers_${row.id}'),
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        for (final (int index, String value) in row.values.indexed)
          _numberCell(
            value,
            widths[index],
            index == 0 ? style?.copyWith(fontSize: (style.fontSize ?? 14) - 1) : style,
            label: row.kind == _MealTableRowKind.header || value.isEmpty
                ? null
                : '${columns[index]}: $value',
            action: index == 0 ? row.amountAction : null,
          ),
      ],
    );
  }

  Widget _numberCell(
    String value,
    double width,
    TextStyle? style, {
    String? label,
    Widget? action,
  }) {
    if (action != null) {
      // The amount with its action under it (Thomas, 2026-12-07); the text
      // keeps its own spoken label and the button stays a button.
      final Widget amount = Text(value, textAlign: TextAlign.center, style: style);
      return SizedBox(
        width: width,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 1, vertical: MayosSpacing.xs),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              if (value.isNotEmpty)
                label == null
                    ? amount
                    : Semantics(label: label, excludeSemantics: true, child: amount),
              if (value.isNotEmpty) const SizedBox(height: 2),
              action,
            ],
          ),
        ),
      );
    }
    final Widget cell = SizedBox(
      width: width,
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: 1,
          vertical: MayosSpacing.xs,
        ),
        child: Center(
          child: Text(value, textAlign: TextAlign.center, style: style),
        ),
      ),
    );
    return label == null
        ? cell
        // Its own node: without the old scroll view, labels would merge into the row.
        : Semantics(container: true, label: label, excludeSemantics: true, child: cell);
  }

  List<String> _macroValues(PlannedMacros macros) => <String>[
    macros.calories?.round().toString() ?? '—',
    _formatMacro(macros.protein),
    _formatMacro(macros.carbs),
    _formatMacro(macros.fat),
  ];

  // Whole grams: enough for a meal plan, and narrow enough to fit (#974).
  String _formatMacro(double? amount) => amount?.round().toString() ?? '—';

  String _mealName(PlannedMeal meal, PlannedMealsCopy copy) =>
      copy.mealName(meal);
}

class _MealTableRow {
  const _MealTableRow({
    required this.id,
    required this.food,
    required this.values,
    required this.kind,
    this.muted = false,
    this.amountAction,
  });

  final String id;
  final Widget food;
  final List<String> values;

  /// Log or Swap, shown under the amount (Thomas, 2026-12-07).
  final Widget? amountAction;
  final _MealTableRowKind kind;
  final bool muted;

  bool get bold =>
      kind != _MealTableRowKind.food && kind != _MealTableRowKind.target;
}

enum _MealTableRowKind { header, meal, food, total, target }

