import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/food_budget_copy.dart';
import '../../../core/display_language/meal_offer_copy.dart';
import '../../../core/display_language/nutrition_copy.dart';
import '../../../core/display_language/shopping_list_copy.dart';
import '../../../core/food_budget_models.dart';
import '../../../core/meal_offer_models.dart';
import '../../../core/models.dart';
import '../../../core/shopping_list_models.dart';
import '../../../core/food_log_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import 'nutrition_check_in_card.dart';
import 'supplements_card.dart';
import '../../../core/display_language/supplements_copy.dart';
import '../../settings/push_settings_card.dart';
import 'nutrition_tile.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../../nutrition/pace_proposal_card.dart';
import '../tour/tour_targets.dart';
import 'nutrition_pace_dial.dart';
import 'own_meals_warning.dart';
import 'food_log_day_view.dart';
import 'nutrition_targets_view.dart';
import 'food_budget_card.dart';
import 'food_budget_polling.dart';
import 'food_budget_screen.dart';
import 'food_price_sheet.dart';
import 'meal_offer_card.dart';
import 'shopping_list_screen.dart';
import 'weekly_cost_card.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';

class NutritionTab extends ConsumerStatefulWidget {
  const NutritionTab(
      {this.targetsOnly = false, this.openNumberCard = false, super.key});
  final bool targetsOnly;

  /// Opens "How we got your number" in the Targets view (#1338).
  final bool openNumberCard;

  @override
  ConsumerState<NutritionTab> createState() => _NutritionTabState();
}

class _NutritionTabState extends ConsumerState<NutritionTab>
    with RefetchOnReconnect<NutritionTab>, FoodBudgetPolling<NutritionTab> {
  @override
  Future<void> refreshAfterReconnect() async {
    if (!_saving && !_waterSaving && _plan?.state != 'not_started') await _load();
  }

  NutritionPlanState? _plan;

  /// The onboarding answer. Setup asks only when the profile has none (#1322).
  String? _sex;
  bool _askSex = false;
  String _activity = 'mostly_sitting';
  bool _pregnancy = false;
  bool _condition = false;
  /// Conditions picked under the medical question (#1061); 'other' still blocks targets.
  final Set<String> _conditions = <String>{};
  bool _eatingDisorder = false;
  bool _loading = true;
  bool _saving = false;
  int _waterGlasses = 0;

  /// Water taps sent or waiting to be sent. Each tap shows at once and its
  /// request runs in order after the previous one (#906).
  int _waterPending = 0;
  Future<void> _waterQueue = Future<void>.value();

  /// While taps are in flight, reloads must not overwrite the count on screen.
  bool get _waterSaving => _waterPending > 0;
  String? _error;

  /// The plan's weekly food cost, best-effort: the tab renders without it (#978).
  WeeklyFoodCost? _cost;

  /// The 7-day shopping list preview, best-effort: the tab renders without it (#1157).
  ShoppingListData? _shoppingList;

  /// The weekly food budget, best-effort: the tab renders without it (#1192).
  FoodBudget? _budget;
  bool _budgetBusy = false;

  /// Better meals for an older saved plan, best-effort like the cards (#1159).
  MealOffer? _mealOffer;
  MealOfferStage _mealOfferStage = MealOfferStage.asking;

  int _planRequest = 0;
  int _dayTypeSwitches = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  /// [daySwitched] reloads today's targets only: the cost, shopping list,
  /// budget and meal offer cover the whole week (#1369).
  Future<void> _load({bool daySwitched = false}) async {
    final int request = ++_planRequest;
    try {
      final NutritionPlanState plan =
          await ref.read(apiClientProvider).nutrition();
      // An older answer must not replace the newer day's targets.
      if (mounted && request == _planRequest) {
        setState(() {
          if (daySwitched) _dayTypeSwitches++;
          _plan = plan;
          _askSex = plan.sex == null;
          _sex = plan.sex ?? _sex;
          _activity = plan.dailyActivity ?? _activity;
          // A reload that started before a tap must not undo it (#906).
          if (!_waterSaving) _waterGlasses = plan.todayWaterGlasses;
          _loading = false;
          _error = null;
        });
      }
      // The tab may have closed while the plan loaded (Sentry MAYOS-APP-3).
      if (mounted && !daySwitched) {
        unawaited(_loadCost());
        unawaited(_loadShoppingList());
        unawaited(_loadBudget());
        if (!widget.targetsOnly) unawaited(_loadMealOffer());
      }
    } on ApiException catch (error) {
      if (mounted && request == _planRequest)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _loading = false;
        });
    }
  }

  Future<void> _loadCost() async {
    // No ref read once the tab has closed (Sentry MAYOS-APP-3).
    if (!mounted) return;
    try {
      final WeeklyFoodCost cost =
          await ref.read(apiClientProvider).weeklyFoodCost();
      if (mounted) setState(() => _cost = cost);
    } on ApiException {
      // The cost card is supplementary; the tab renders without it (#978).
      if (mounted) setState(() => _cost = null);
    }
  }

  Future<void> _loadShoppingList() async {
    if (!mounted) return;
    try {
      final ShoppingListData preview =
          await ref.read(apiClientProvider).shoppingList(preview: true);
      if (mounted) setState(() => _shoppingList = preview);
    } on ApiException {
      // Supplementary card: a failed load hides it and never breaks the tab (#1157).
      if (mounted) setState(() => _shoppingList = null);
    }
  }

  Future<void> _loadBudget() async {
    if (!mounted) return;
    try {
      final FoodBudget budget = await ref.read(apiClientProvider).foodBudget();
      if (mounted && !_budgetBusy) followBudget(budget);
    } on ApiException {
      // Supplementary card: a failed load hides it and never breaks the tab.
      if (mounted && !_budgetBusy) setState(() => _budget = null);
    }
  }

  Future<void> _loadMealOffer() async {
    if (!mounted || _mealOfferStage != MealOfferStage.asking) return;
    MealOffer? offer;
    try {
      offer = await ref.read(apiClientProvider).mealOffer();
    } on ApiException {
      // Supplementary card: a failed load hides it and never breaks the tab.
    }
    if (mounted && _mealOfferStage == MealOfferStage.asking) {
      setState(() => _mealOffer = offer);
    }
  }

  Future<void> _answerMealOffer(bool accept) async {
    final int planVersionId = _mealOffer!.planVersionId!;
    if (accept &&
        (!await confirmReplacingOwnMeals(context, ref) || !mounted)) {
      return;
    }
    // A No is saved in the background; only a Yes builds something.
    setState(() {
      if (accept) {
        _mealOfferStage = MealOfferStage.building;
      } else {
        _mealOffer = null;
      }
    });
    try {
      await ref
          .read(apiClientProvider)
          .answerMealOffer(planVersionId, accept: accept);
      if (!mounted || !accept) return;
      _closeMealOffer();
      ref.read(playerNutritionRevisionProvider.notifier).state++;
    } on ApiException catch (error) {
      if (!mounted) return;
      if (error.messageCode == 'meal_offer.unavailable.v1') {
        setState(() => _mealOfferStage = MealOfferStage.kept);
        return;
      }
      setState(() => _mealOfferStage = MealOfferStage.asking);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(
              displayCopyOf(context).failureMessage(apiFailureMessage(error)))));
      // The plan may have changed, or a slow rebuild may have finished: ask
      // the server again and show its meals.
      ref.read(playerNutritionRevisionProvider.notifier).state++;
    }
  }

  void _closeMealOffer() => setState(() {
        _mealOffer = null;
        _mealOfferStage = MealOfferStage.asking;
      });

  Widget? _mealOfferCard() => _mealOffer?.offered == true
      ? MealOfferCard(
          stage: _mealOfferStage,
          copy: MealOfferCopy(ref.watch(displayLanguageProvider)),
          onAnswer: _answerMealOffer,
          onClose: _closeMealOffer)
      : null;

  /// The server has already rebuilt the meals: show them everywhere.
  void _budgetSaved(FoodBudget budget) {
    setState(() {
      _budgetBusy = false;
    });
    followBudget(budget);
    ref.read(playerNutritionRevisionProvider.notifier).state++;
  }

  @override
  void showBudget(FoodBudget budget) => setState(() => _budget = budget);

  Future<void> _setLowBudget(bool enabled) async {
    if (!await confirmReplacingOwnMeals(context, ref) || !mounted) return;
    stopFollowingBudget();
    setState(() => _budgetBusy = true);
    try {
      final FoodBudget budget =
          await ref.read(apiClientProvider).setLowBudget(enabled);
      if (mounted) _budgetSaved(budget);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() => _budgetBusy = false);
      followBudget(_budget!);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(
              displayCopyOf(context).failureMessage(apiFailureMessage(error)))));
    }
  }

  Future<void> _editBudget() async {
    final FoodBudget? saved = await Navigator.of(context).push<FoodBudget>(
        MaterialPageRoute<FoodBudget>(
            builder: (_) => FoodBudgetScreen(initial: _budget)));
    if (saved != null && mounted) _budgetSaved(saved);
  }

  Widget _budgetCard() => TourTarget(
      id: 'nutrition_food_budget',
      child: FoodBudgetCard(
          budget: _budget!,
          copy: FoodBudgetCopy(ref.watch(displayLanguageProvider)),
          busy: _budgetBusy,
          onLowBudgetChanged: _setLowBudget,
          onEditBudget: _editBudget));

  Future<void> _openShoppingList() async {
    Future<void> pendingTicks = Future<void>.value();
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => ShoppingListScreen(
          onPendingTicksChanged: (Future<void> queue) => pendingTicks = queue,
        ),
      ),
    );
    await pendingTicks.catchError((Object _) {});
    if (!mounted) return;
    await Future.wait<void>(
        <Future<void>>[_loadShoppingList(), _loadCost(), _loadBudget()]);
  }

  Future<void> _setFoodPrice(WeeklyCostLine line) async {
    final bool changed = await showFoodPriceSheet(
      context,
      foodId: line.foodId,
      fallbackName: line.name,
    );
    if (changed && mounted) {
      await Future.wait<void>(
          <Future<void>>[_loadCost(), _loadShoppingList(), _loadBudget()]);
    }
  }

  Future<void> _save() async {
    final String? sex = _sex;
    if (sex == null) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final NutritionPlanState plan =
          await ref.read(apiClientProvider).setupNutrition(
        sex: sex,
        sexConfirmed: true,
        dailyActivity: _activity,
        screening: <String, bool>{
          'pregnant_or_breastfeeding': _pregnancy,
          'medical_condition': _condition &&
              (_conditions.isEmpty || _conditions.contains('other')),
          'eating_disorder': _eatingDisorder,
        },
        conditions: _condition
            ? _conditions.where((String c) => c != 'other').toList()
            : const <String>[],
      );
      if (mounted)
        setState(() {
          _plan = plan;
          _saving = false;
        });
      if (mounted && plan.state == 'ready' && !widget.targetsOnly) {
        // The last, optional setup step; it closes itself when it has
        // nothing to ask (#1192).
        await Navigator.of(context).push<FoodBudget>(
            MaterialPageRoute<FoodBudget>(
                builder: (_) => const FoodBudgetScreen()));
        if (!mounted) return;
        await _showTargets(NutritionCopy(ref.read(displayLanguageProvider)));
      }
    } on ApiException catch (error) {
      if (mounted)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
    }
  }

  Future<void> _editActivity(NutritionCopy copy) async {
    final String? selectedActivity = await _chooseActivity(copy);
    if (selectedActivity == null || !mounted) return;
    await _saveActivity(selectedActivity);
  }

  Future<String?> _chooseActivity(NutritionCopy copy) {
    String selected = _activity;
    return showDialog<String>(
        context: context,
        builder: (BuildContext context) => AlertDialog(
                title: Text(copy.dailyActivity),
                content: DropdownButtonFormField<String>(
                    initialValue: selected,
                    items: <DropdownMenuItem<String>>[
                      DropdownMenuItem(
                          value: 'mostly_sitting',
                          child: Text(copy.mostlySitting)),
                      DropdownMenuItem(
                          value: 'on_feet', child: Text(copy.onFeet)),
                      DropdownMenuItem(
                          value: 'physical_job', child: Text(copy.physicalJob)),
                    ],
                    onChanged: (String? value) {
                      if (value != null) selected = value;
                    }),
                actions: <Widget>[
                  TextButton(
                      onPressed: () => Navigator.pop(context),
                      child: Text(copy.cancel)),
                  FilledButton(
                      onPressed: () => Navigator.pop(context, selected),
                      child: Text(copy.updateTargets)),
                ]));
  }

  Future<void> _saveActivity(String activity) async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final NutritionPlanState plan =
          await ref.read(apiClientProvider).updateNutritionActivity(activity);
      if (mounted)
        setState(() {
          _activity = activity;
          _plan = plan;
          _saving = false;
        });
    } on ApiException catch (error) {
      if (mounted)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
    }
  }

  Future<void> _logAdherence(String value, {String? entryDate}) async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final NutritionPlanState plan = await ref
          .read(apiClientProvider)
          .logNutritionAdherence(value, entryDate: entryDate);
      if (mounted)
        setState(() {
          _plan = plan;
          _saving = false;
        });
    } on ApiException catch (error) {
      if (mounted)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
    }
  }

  void _changeWater(bool undo, NutritionCopy copy) {
    if ((!undo && _waterGlasses >= 30) || (undo && _waterGlasses == 0)) return;
    final int step = undo ? -1 : 1;
    setState(() {
      _waterGlasses += step;
      _waterPending += 1;
    });
    final ApiClient api = ref.read(apiClientProvider);
    _waterQueue =
        _waterQueue.then((_) => _sendWaterChange(api, undo, step, copy));
  }

  Future<void> _sendWaterChange(
      ApiClient api, bool undo, int step, NutritionCopy copy) async {
    int? serverCount;
    ApiException? failure;
    try {
      serverCount = await api.changeWaterGlasses(undo: undo);
    } on ApiException catch (error) {
      failure = error;
    }
    if (!mounted) return;
    setState(() {
      _waterPending -= 1;
      if (failure != null) {
        // Only this tap is taken back; later taps keep their own requests.
        _waterGlasses -= step;
      } else if (_waterPending == 0) {
        // The last reply is the service's count after every tap.
        _waterGlasses = serverCount!;
      }
    });
    // Today's water reminders stop once the target is reached (#975).
    if (failure == null && _waterPending == 0) {
      resyncLocalReminders(ref);
    }
    if (failure != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content: Text('${copy.waterUpdateFailed}: ${displayCopyOf(context).failureMessage(apiFailureMessage(failure))}')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    // Chat rebuilt the Nutrition plan while this tab stayed alive (#861).
    ref.listen<int>(playerNutritionRevisionProvider, (int? _, int __) {
      if (!_saving && !_waterSaving) _load();
    });
    ref.listen<int>(playerDayTypeRevisionProvider, (int? _, int __) {
      if (!_saving) _load(daySwitched: true);
    });
    final bool arabic = ref.watch(displayLanguageProvider) == 'ar';
    final NutritionCopy copy = NutritionCopy(arabic ? 'ar' : 'en');
    return Directionality(
      textDirection: arabic ? TextDirection.rtl : TextDirection.ltr,
      child: _content(context, copy),
    );
  }

  Widget _content(BuildContext context, NutritionCopy copy) {
    if (_loading) return const Center(child: CircularProgressIndicator());
    if (_error != null) return _loadError(context, copy);
    if (_plan?.state == 'not_started') return _setupForm(context, copy);
    if (_plan?.state == 'incomplete') return _incomplete(context, copy);
    if (_plan?.state == 'ready') {
      return _targets(context, copy);
    }
    return _blocked(context, copy);
  }

  Widget _setupForm(BuildContext context, NutritionCopy copy) => ListView(
        padding: const EdgeInsets.all(24),
        children: <Widget>[
          Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                TourTarget(
                  id: 'nutrition',
                  child: Text(copy.setup,
                      style: Theme.of(context).textTheme.headlineMedium),
                ),
                const SizedBox(height: MayosSpacing.md),
                if (_askSex) ...<Widget>[
                  _sexConfirmation(copy),
                  const SizedBox(height: 16),
                ],
                _activityQuestion(copy),
                const SizedBox(height: 16),
                _healthCheck(copy),
                const SizedBox(height: MayosSpacing.md),
                _setupButton(copy),
              ])
        ],
      );

  Widget _sexConfirmation(NutritionCopy copy) => NutritionCard(
          child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
            Text(copy.confirmSex,
                style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: MayosSpacing.sm),
            SegmentedButton<String>(
                expandedInsets: EdgeInsets.zero,
                segments: <ButtonSegment<String>>[
                  ButtonSegment(value: 'male', label: Text(copy.male)),
                  ButtonSegment(value: 'female', label: Text(copy.female)),
                ],
                emptySelectionAllowed: _sex == null,
                selected: <String>{if (_sex != null) _sex!},
                onSelectionChanged: _saving
                    ? null
                    : (Set<String> selected) =>
                        setState(() => _sex = selected.single)),
          ]));

  Widget _activityQuestion(NutritionCopy copy) => NutritionCard(
      child: RadioGroup<String>(
          groupValue: _activity,
          onChanged: (String? selected) {
            if (selected != null) setState(() => _activity = selected);
          },
          child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Text(copy.activityQuestion,
                    style: Theme.of(context).textTheme.titleMedium),
                for (final String activity in <String>[
                  'mostly_sitting',
                  'on_feet',
                  'physical_job'
                ])
                  Padding(
                      padding: const EdgeInsets.only(top: MayosSpacing.xs),
                      child: Card(
                          margin: EdgeInsets.zero,
                          shape: const RoundedRectangleBorder(
                              borderRadius: MayosRadii.mediumRadius),
                          child: RadioListTile<String>(
                              value: activity,
                              enabled: !_saving,
                              title: Text(copy.activityLabel(activity)),
                              subtitle: Text(copy.activityExample(activity))))),
              ])));

  static const List<String> _conditionKeys = <String>[
    'blood_pressure',
    'diabetes',
    'kidney',
    'kidney_failure',
    'liver',
    'liver_failure',
    'anemia',
    'other',
  ];

  static const Map<String, String> _exclusiveConditionPairs = <String, String>{
    'kidney': 'kidney_failure',
    'kidney_failure': 'kidney',
    'liver': 'liver_failure',
    'liver_failure': 'liver',
  };

  bool get _hasFailureCondition =>
      _conditions.contains('kidney_failure') ||
      _conditions.contains('liver_failure');

  void _toggleCondition(String key, bool selected) {
    setState(() {
      if (selected) {
        _conditions.add(key);
        final String? opposite = _exclusiveConditionPairs[key];
        if (opposite != null) _conditions.remove(opposite);
      } else {
        _conditions.remove(key);
      }
    });
  }

  Widget _healthCheck(NutritionCopy copy) => NutritionCard(
          child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
            Text(copy.healthCheck,
                style: Theme.of(context).textTheme.titleMedium),
            CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _pregnancy,
                onChanged: _saving
                    ? null
                    : (bool? selected) =>
                        setState(() => _pregnancy = selected ?? false),
                title: Text(copy.pregnancy)),
            CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _condition,
                onChanged: _saving
                    ? null
                    : (bool? selected) =>
                        setState(() => _condition = selected ?? false),
                title: Text(copy.condition)),
            if (_condition)
              Padding(
                key: const Key('nutrition_condition_choices'),
                padding: const EdgeInsets.only(bottom: MayosSpacing.sm),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    Wrap(
                      spacing: MayosSpacing.xs,
                      runSpacing: MayosSpacing.xs,
                      children: <Widget>[
                        for (final String key in _conditionKeys)
                          FilterChip(
                            key: Key('nutrition_condition_$key'),
                            label: Text(
                              copy.conditionName(key),
                              softWrap: true,
                            ),
                            selected: _conditions.contains(key),
                            onSelected: _saving
                                ? null
                                : (bool on) => _toggleCondition(key, on),
                          ),
                      ],
                    ),
                    if (_hasFailureCondition) ...<Widget>[
                      const SizedBox(height: MayosSpacing.xs),
                      Text(
                        key: const Key('nutrition_failure_protein_note'),
                        copy.failureProteinNote,
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    ],
                  ],
                ),
              ),
            CheckboxListTile(
                contentPadding: EdgeInsets.zero,
                value: _eatingDisorder,
                onChanged: _saving
                    ? null
                    : (bool? selected) =>
                        setState(() => _eatingDisorder = selected ?? false),
                title: Text(copy.eatingDisorder)),
            Text(copy.screeningNote,
                style: Theme.of(context).textTheme.bodySmall),
          ]));

  Widget _setupButton(NutritionCopy copy) => TourTarget(
      id: 'guide_nutrition_setup', child: _setupButtonTargets(copy));

  Widget _setupButtonTargets(NutritionCopy copy) => TourTarget(
      // No supplements UI or meals exist before Nutrition setup, so the setup
      // button carries these TourTarget ids the way it carries `food_log`
      // (#748); the Add supplement button (#975), the meal hints button
      // (#974), the day-type switch (#1155), and the first swap/undo button
      // (#1156) own them again once the day view loads; the first food name
      // in the meal table owns `food_profile` (#999).
      id: 'supplements',
      child: TourTarget(
          id: 'nutrition_food_budget',
          child: TourTarget(
          id: 'nutrition_shopping_list',
          child: TourTarget(
              id: 'nutrition_today_swap',
          child: TourTarget(
              id: 'nutrition_day_switch',
              child: TourTarget(
                  id: 'meal_part_hints',
                  child: TourTarget(
                      id: 'food_profile',
                      child: TourTarget(
                          id: 'meal_setup',
                          child: TourTarget(
                              id: 'food_log',
                              child: FilledButton(
                                  key: const Key('food_log_entry_point'),
                                  onPressed: _saving || _sex == null ? null : _save,
                                  child: Text(_saving
                                      ? copy.saving
                                      : copy.showTargets)))))))))));

  void _openBlockedChat({String? prefill}) {
    if (prefill != null && prefill.isNotEmpty) {
      ref.read(chatComposerPrefillProvider.notifier).state = prefill;
    }
    unawaited(context.push(chatPath));
  }

  Widget _blocked(BuildContext context, NutritionCopy copy) {
    final String? reason =
        _plan?.state == 'under_18' ? null : _plan?.blockedReason;
    final String? title = copy.blockedTitle(reason);
    final String? body = copy.blockedBody(reason);
    final String? actionLabel = copy.blockedActionLabel(reason);
    final Widget content = title != null && body != null
        ? NutritionCard(
            key: const Key('nutrition_blocked_card'),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Semantics(
                  header: true,
                  child: Text(
                    title,
                    style: Theme.of(context).textTheme.titleLarge,
                    textAlign: TextAlign.center,
                  ),
                ),
                const SizedBox(height: MayosSpacing.sm),
                Text(
                  body,
                  style: Theme.of(context).textTheme.bodyMedium,
                  textAlign: TextAlign.center,
                ),
                if (actionLabel != null) ...<Widget>[
                  const SizedBox(height: MayosSpacing.md),
                  FilledButton(
                    key: const Key('nutrition_blocked_action'),
                    onPressed: () => _openBlockedChat(
                      prefill: switch (reason) {
                        'doctor_number_missing' => copy.doctorNumberChatPrefill,
                        'plan_above_doctor_number' =>
                          copy.rebuildPlanChatPrefill,
                        _ => null,
                      },
                    ),
                    child: Text(actionLabel, textAlign: TextAlign.center),
                  ),
                ],
              ],
            ),
          )
        : Text(
            _plan?.state == 'under_18' ? copy.under18 : copy.dietitian,
            textAlign: TextAlign.center,
          );
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        final double minHeight = constraints.hasBoundedHeight
            ? (constraints.maxHeight - MayosSpacing.lg * 2)
                .clamp(0.0, double.infinity)
            : 0.0;
        return SingleChildScrollView(
          padding: const EdgeInsets.all(MayosSpacing.lg),
          child: ConstrainedBox(
            constraints: BoxConstraints(minHeight: minHeight),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: content,
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _targets(BuildContext context, NutritionCopy copy) {
    if (widget.targetsOnly) return _targetDetails(copy);
    return FoodLogDayView(
        targets: _plan!.targets,
        dayTypeSwitches: _dayTypeSwitches,
        mealOffer: _mealOfferCard(),
        onTodayWaterLoaded: (int count) {
          if (!_waterSaving) setState(() => _waterGlasses = count);
        },
        checkInBuilder: (FoodLogDay day, VoidCallback refreshFoodLog) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                if (_plan!.healthNote != null)
                  Padding(
                    key: const Key('nutrition_health_note'),
                    padding: const EdgeInsets.only(bottom: MayosSpacing.sm),
                    child: Text(_plan!.healthNote!,
                        style: Theme.of(context).textTheme.bodySmall),
                  ),
                NutritionCheckInCard(
                    day: day,
                    plan: _plan!,
                    copy: copy,
                    todayWaterGlasses: _waterGlasses,
                    saving: _saving,
                    // The buttons stay live while taps are in flight (#906).
                    onWaterChanged: (bool undo) => _changeWater(undo, copy),
                    onVerdict: (String verdict) => _logAdherence(verdict,
                        entryDate: day.date == day.today
                            ? null
                            : day.date.toIso8601String().substring(0, 10)),
                    onAnswerYesterday: (String date) =>
                        _answerPastDay(date, copy),
                    onOpenReminders: _openReminders,
                    remindersLabel: SupplementsCopy(copy.languageCode)
                        .waterReminders),
                // Supplements for today and yesterday, the days that can change (#975).
                if (day.editable) ...<Widget>[
                  const SizedBox(height: MayosSpacing.md),
                  SupplementsCard(
                      entryDate: day.date.toIso8601String().substring(0, 10),
                      onFoodLogChanged: refreshFoodLog),
                ],
                if (_shoppingList?.state == 'ready') ...<Widget>[
                  const SizedBox(height: MayosSpacing.md),
                  TourTarget(
                      id: 'nutrition_shopping_list',
                      child: ShoppingListCard(
                          data: _shoppingList!,
                          copy: ShoppingListCopy(ref.watch(displayLanguageProvider)),
                          onTap: _openShoppingList)),
                ],
                if (_budget != null && _budget!.isReady) ...<Widget>[
                  const SizedBox(height: MayosSpacing.md),
                  _budgetCard(),
                ],
              ],
            ),
        onShowTargets: () => _showTargets(copy),
        onShowNumber: _plan!.explanation?[copy.isArabic ? 'ar' : 'en'] is Map
            ? () => _showTargets(copy, openNumberCard: true)
            : null);
  }

  /// Reminder settings: Sleep hours, water, supplements and workouts (#975).
  Future<void> _openReminders() async {
    final SupplementsCopy copy =
        SupplementsCopy(ref.read(displayLanguageProvider));
    await Navigator.of(context).push<void>(MaterialPageRoute<void>(
        builder: (_) => Directionality(
            textDirection: copy.arabic ? TextDirection.rtl : TextDirection.ltr,
            child: Scaffold(
                appBar: AppBar(title: Text(copy.remindersTitle)),
                body: ListView(
                    padding: const EdgeInsets.all(MayosSpacing.md),
                    children: const <Widget>[PushSettingsCard()])))));
  }

  Future<void> _showTargets(NutritionCopy copy,
      {bool openNumberCard = false}) async {
    await Navigator.of(context).push<void>(MaterialPageRoute<void>(
        builder: (_) => Directionality(
            textDirection:
                copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
            child: Scaffold(
                appBar: AppBar(title: Text(copy.targetsTitle)),
                body: NutritionTab(
                    targetsOnly: true, openNumberCard: openNumberCard)))));
    if (mounted) await _load();
  }

  Widget _targetDetails(NutritionCopy copy) => NutritionTargetsView(
      plan: _plan!,
      copy: copy,
      openNumberCard: widget.openNumberCard,
      onAdjust: _saving ? null : _adjustGoal,
      onActivity: _saving || _plan!.authority == 'coach'
          ? null
          : () => _editActivity(copy),
      offers: Column(children: <Widget>[
        if (_plan!.pendingGoal != null && _plan!.authority != 'coach')
          NutritionCard(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                Text(copy.updateOffer),
                Wrap(
                    alignment: WrapAlignment.end,
                    spacing: 8,
                    children: <Widget>[
                      TextButton(
                          onPressed: _saving ? null : _dismissGoalOffer,
                          child: Text(copy.dismiss)),
                      FilledButton(
                          onPressed: _saving
                              ? null
                              : () =>
                                  _adjustGoal(initialGoal: _plan!.pendingGoal),
                          child: Text(copy.accept)),
                    ]),
              ])),
        if (_plan!.paceProposal != null)
          PaceProposalCard(
              proposal: _plan!.paceProposal!,
              canDecide: _plan!.authority != 'coach',
              busy: _saving,
              onDecision: _decidePaceProposal),
        if (_cost?.state == 'ready' && _cost!.lines.isNotEmpty)
          Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.sm),
              child: WeeklyCostCard(
                  cost: _cost!, copy: copy, onSetPrice: _setFoodPrice)),
        if (_shoppingList?.state == 'ready')
          Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.sm),
              child: TourTarget(
                  id: 'nutrition_shopping_list',
                  child: ShoppingListCard(
                      data: _shoppingList!,
                      copy: ShoppingListCopy(ref.watch(displayLanguageProvider)),
                      onTap: _openShoppingList))),
        if (_budget != null && _budget!.isReady)
          Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.sm),
              child: _budgetCard()),
      ]));

  Future<void> _adjustGoal({String? initialGoal}) async {
    final NutritionPlanState? saved = await Navigator.of(context)
        .push<NutritionPlanState>(MaterialPageRoute<NutritionPlanState>(
            builder: (_) =>
                NutritionPaceDial(plan: _plan!, initialGoal: initialGoal)));
    if (saved != null && mounted) setState(() => _plan = saved);
  }

  Future<void> _answerPastDay(String entryDate, NutritionCopy copy) async {
    final String? answer = await showDialog<String>(
        context: context,
        builder: (BuildContext dialogContext) =>
            SimpleDialog(title: Text(entryDate), children: <Widget>[
              for (final String verdict in <String>[
                'on_target',
                'roughly',
                'off'
              ])
                SimpleDialogOption(
                    onPressed: () => Navigator.pop(dialogContext, verdict),
                    child: Text(copy.adherenceLabel(verdict))),
            ]));
    if (answer != null && mounted)
      await _logAdherence(answer, entryDate: entryDate);
  }

  Future<void> _decidePaceProposal(String decision) async {
    final Object? rawId = _plan?.paceProposal?['id'];
    final int? proposalId =
        rawId is num ? rawId.toInt() : int.tryParse('$rawId');
    if (proposalId == null || _saving) return;
    if (decision == 'accepted' &&
        (!await confirmReplacingOwnMeals(context, ref) || !mounted)) {
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final NutritionPlanState plan = await ref
          .read(apiClientProvider)
          .decideNutritionPaceProposal(proposalId, decision);
      if (mounted)
        setState(() {
          _plan = plan;
          _saving = false;
        });
    } on ApiException catch (error) {
      if (mounted)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
    }
  }

  Future<void> _dismissGoalOffer() async {
    setState(() => _saving = true);
    try {
      final NutritionPlanState dismissed =
          await ref.read(apiClientProvider).dismissNutritionGoalOffer();
      if (mounted)
        setState(() {
          _plan = dismissed;
          _saving = false;
        });
    } on ApiException catch (error) {
      if (mounted)
        setState(() {
          _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
          _saving = false;
        });
    }
  }

  Widget _loadError(BuildContext context, NutritionCopy copy) => Center(
      child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            Text(_error ?? '', textAlign: TextAlign.center),
            const SizedBox(height: 12),
            OutlinedButton(
                onPressed: () {
                  setState(() {
                    _loading = true;
                    _error = null;
                  });
                  _load();
                },
                child: Text(copy.retry)),
          ])));

  Widget _incomplete(BuildContext context, NutritionCopy copy) => Center(
      child: Padding(
          padding: const EdgeInsets.all(24),
          child: Text(_plan?.message ?? copy.incomplete,
              textAlign: TextAlign.center)));
}
