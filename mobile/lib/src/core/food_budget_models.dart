/// The weekly food budget and the Low budget button (#1192). Every number is
/// computed by the server.
class FoodBudget {
  const FoodBudget({
    required this.available,
    required this.state,
    this.weeklyBudget,
    this.lowBudget = false,
    this.planWeeklyCost,
    this.minimumFullRule,
    this.minimumLowBudget,
    this.oneMealRule = false,
    this.overBudgetBy,
    this.unpricedCount = 0,
    this.stalePrices = false,
    this.calculating = false,
  });

  factory FoodBudget.fromJson(Map<String, dynamic> json) => FoodBudget(
        available: json['available'] == true,
        state: json['state'] as String? ?? 'no_plan',
        weeklyBudget: (json['weekly_budget_egp'] as num?)?.toDouble(),
        lowBudget: json['low_budget'] == true,
        planWeeklyCost: (json['plan_weekly_cost'] as num?)?.toDouble(),
        minimumFullRule: (json['minimum_full_rule'] as num?)?.toDouble(),
        minimumLowBudget: (json['minimum_low_budget'] as num?)?.toDouble(),
        oneMealRule: json['rule_in_force'] == 'one_meal',
        overBudgetBy: (json['over_budget_by'] as num?)?.toDouble(),
        unpricedCount: (json['unpriced'] as List<dynamic>?)?.length ?? 0,
        stalePrices: json['stale_prices'] == true,
        calculating: json['calculating'] == true,
      );

  /// False for a Lifter without Pro, a Coach's plan, or when the feature is off.
  final bool available;
  final String state;
  final double? weeklyBudget;
  final bool lowBudget;
  final double? planWeeklyCost;

  /// Lowest weekly cost with animal protein in every main meal.
  final double? minimumFullRule;

  /// Lowest weekly cost the Low budget button can reach.
  final double? minimumLowBudget;

  /// Animal protein is required in at least one meal a day instead of all.
  final bool oneMealRule;
  final double? overBudgetBy;
  final int unpricedCount;
  final bool stalePrices;

  /// The server is still working out the two lowest costs (#1240).
  final bool calculating;

  /// The same budget once the app no longer waits for the lowest costs.
  FoodBudget settled() => FoodBudget(
        available: available,
        state: state,
        weeklyBudget: weeklyBudget,
        lowBudget: lowBudget,
        planWeeklyCost: planWeeklyCost,
        minimumFullRule: minimumFullRule,
        minimumLowBudget: minimumLowBudget,
        oneMealRule: oneMealRule,
        overBudgetBy: overBudgetBy,
        unpricedCount: unpricedCount,
        stalePrices: stalePrices,
      );

  /// The plan costs at least a whole pound more than the budget.
  bool get isOverBudget => (overBudgetBy ?? 0) >= 1;

  /// The budget is lower than any plan under the rule in use can cost (#1267).
  /// Null while the lowest costs are not known.
  bool? get budgetIsTooLow {
    final double? lowest = lowBudget ? minimumLowBudget : minimumFullRule;
    return lowest == null || weeklyBudget == null
        ? null
        : weeklyBudget! < lowest;
  }

  bool get isReady => state == 'ready' && planWeeklyCost != null;

  /// The button reaches a lower cost than the full rule allows.
  bool get hasCheaperOption =>
      minimumFullRule != null &&
      minimumLowBudget != null &&
      minimumLowBudget!.round() < minimumFullRule!.round();
}
