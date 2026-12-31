import 'food_log_models.dart';
import 'food_swap_models.dart';
import 'planned_meals_models.dart';

/// The planned meal a Player is changing (#1271).
class MealEditTarget {
  const MealEditTarget({required this.plan, required this.meal});

  final PlannedMeals plan;
  final PlannedMeal meal;

  Map<String, dynamic> toJson() => <String, dynamic>{
        'plan_version_id': plan.planVersionId,
        'day_type': plan.dayType,
        'slot': meal.slot,
      };
}

/// One food of the meal, with what 100 g of it holds.
class MealEditFood {
  const MealEditFood({
    required this.id,
    required this.name,
    this.arabicName,
    required this.grams,
    required this.per100g,
  });

  factory MealEditFood.fromJson(Map<String, dynamic> json) {
    final double grams = (json['grams'] as num).toDouble();
    final PlannedMacros macros =
        PlannedMacros.fromJson(json['macros'] as Map<String, dynamic>);
    double per100(double? amount) =>
        grams <= 0 ? 0 : (amount ?? 0) * 100 / grams;
    return MealEditFood(
      id: json['id'] as String,
      name: json['name'] as String,
      arabicName: json['arabic_name'] as String?,
      grams: grams,
      per100g: FoodNutrients(
        kcal: per100(macros.calories),
        protein: per100(macros.protein),
        carbs: per100(macros.carbs),
        fat: per100(macros.fat),
      ),
    );
  }

  final String id;
  final String name;
  final String? arabicName;
  final double grams;
  final FoodNutrients per100g;

  FoodNutrients get nutrients => per100g.forGrams(grams);

  MealEditFood withGrams(double value) => MealEditFood(
        id: id,
        name: name,
        arabicName: arabicName,
        grams: value,
        per100g: per100g,
      );

  String displayName(bool arabic) => arabic ? arabicName ?? name : name;
}

/// The meal as it is for one choice: today only, or for good.
class MealEditVersion {
  const MealEditVersion({
    required this.foods,
    required this.planned,
    required this.dayTotals,
  });

  factory MealEditVersion.fromJson(Map<String, dynamic> json) {
    List<MealEditFood> foods(String key) => (json[key] as List<dynamic>)
        .map((dynamic food) =>
            MealEditFood.fromJson(food as Map<String, dynamic>))
        .toList(growable: false);
    return MealEditVersion(
      foods: foods('foods'),
      planned: foods('planned'),
      dayTotals:
          PlannedMacros.fromJson(json['day_totals'] as Map<String, dynamic>),
    );
  }

  final List<MealEditFood> foods;

  /// The meal MAYOS planned, for "Put back the planned meal".
  final List<MealEditFood> planned;
  final PlannedMacros dayTotals;
}

class MealEditState {
  const MealEditState({required this.today, required this.always});

  factory MealEditState.fromJson(Map<String, dynamic> json) => MealEditState(
        today: MealEditVersion.fromJson(json['today'] as Map<String, dynamic>),
        always:
            MealEditVersion.fromJson(json['always'] as Map<String, dynamic>),
      );

  final MealEditVersion today;
  final MealEditVersion always;

  MealEditVersion of(FoodSwapScope scope) =>
      scope == FoodSwapScope.today ? today : always;
}

/// A food the Player may add, with its cost when a price is known.
class MealEditOption {
  const MealEditOption({required this.food, this.costPer100g});

  factory MealEditOption.fromJson(Map<String, dynamic> json) => MealEditOption(
        food: FoodLibraryItem.fromJson(json['food'] as Map<String, dynamic>),
        costPer100g: (json['cost_per_100g'] as num?)?.toDouble(),
      );

  final FoodLibraryItem food;
  final double? costPer100g;
}

class MealEditChange {
  const MealEditChange({
    required this.name,
    this.arabicName,
    this.gramsBefore,
    this.gramsAfter,
  });

  factory MealEditChange.fromJson(Map<String, dynamic> json) => MealEditChange(
        name: json['name'] as String,
        arabicName: json['arabic_name'] as String?,
        gramsBefore: (json['grams_before'] as num?)?.toDouble(),
        gramsAfter: (json['grams_after'] as num?)?.toDouble(),
      );

  final String name;
  final String? arabicName;

  /// Null when the food was not in the meal before.
  final double? gramsBefore;

  /// Null when the food was deleted.
  final double? gramsAfter;

  String displayName(bool arabic) => arabic ? arabicName ?? name : name;
}

/// What the change does, checked by the server before anything is saved.
class MealEditPreview {
  const MealEditPreview({
    required this.dayTypes,
    required this.changes,
    required this.caloriesBefore,
    required this.caloriesAfter,
    required this.proteinBefore,
    required this.proteinAfter,
    this.costBefore,
    this.costAfter,
    this.weeklyBudget,
    this.overBudget,
    this.noAnimalProtein = false,
    this.unpriced = const <MealEditChange>[],
    this.limitWarnings = const <Map<String, String>>[],
    this.proteinLimit,
    this.limitFromDoctor = false,
    this.blockedProtein,
  });

  factory MealEditPreview.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> day = json['day'] as Map<String, dynamic>;
    int total(String side, String key) =>
        ((day[side] as Map<String, dynamic>)[key] as num).round();
    final Map<String, dynamic>? cost = json['cost'] as Map<String, dynamic>?;
    return MealEditPreview(
      dayTypes: (json['day_types'] as List<dynamic>).cast<String>(),
      changes: (json['changes'] as List<dynamic>)
          .map((dynamic change) =>
              MealEditChange.fromJson(change as Map<String, dynamic>))
          .toList(growable: false),
      caloriesBefore: total('before', 'calories'),
      caloriesAfter: total('after', 'calories'),
      proteinBefore: total('before', 'protein_g'),
      proteinAfter: total('after', 'protein_g'),
      costBefore: (cost?['before'] as num?)?.toDouble(),
      costAfter: (cost?['after'] as num?)?.toDouble(),
      weeklyBudget: (json['weekly_budget'] as num?)?.toDouble(),
      overBudget: (json['over_budget'] as num?)?.round(),
      noAnimalProtein: json['no_animal_protein'] == true,
      unpriced: (json['unpriced'] as List<dynamic>? ?? <dynamic>[])
          .map((dynamic food) =>
              MealEditChange.fromJson(food as Map<String, dynamic>))
          .toList(growable: false),
      limitWarnings: (json['limit_warnings'] as List<dynamic>? ?? <dynamic>[])
          .map((dynamic warning) => <String, String>{
                for (final String language in <String>['en', 'ar'])
                  language: (warning as Map<String, dynamic>)[language]
                      as String,
              })
          .toList(growable: false),
      proteinLimit: json['state'] == 'protein_limit'
          ? (json['limit_g'] as num).round()
          : null,
      limitFromDoctor: json['from_doctor'] == true,
      blockedProtein: (json['protein_g'] as num?)?.round(),
    );
  }

  final List<String> dayTypes;
  final List<MealEditChange> changes;
  final int caloriesBefore;
  final int caloriesAfter;
  final int proteinBefore;
  final int proteinAfter;
  final double? costBefore;
  final double? costAfter;
  final double? weeklyBudget;
  final int? overBudget;
  final bool noAnimalProtein;
  final List<MealEditChange> unpriced;
  final List<Map<String, String>> limitWarnings;

  /// The daily protein number this change would pass; null when it can be saved.
  final int? proteinLimit;
  final bool limitFromDoctor;

  /// The highest day's protein: an "Always" change can pass the limit on the
  /// other day type only.
  final int? blockedProtein;

  bool get blocked => proteinLimit != null;
}
