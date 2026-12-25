import 'food_log_models.dart';
import 'food_profile_models.dart';
import 'planned_meals_models.dart';

/// How long a Player food swap applies (#1156).
enum FoodSwapScope { today, always }

class FoodSwapTarget {
  const FoodSwapTarget({required this.plan, required this.slot, required this.role});
  final PlannedMeals plan;
  final String slot;
  final String role;

  Map<String, dynamic> toJson() => <String, dynamic>{
    'plan_version_id': plan.planVersionId, 'day_type': plan.dayType,
    'slot': slot, 'role': role,
  };
}

class FoodSwapAdjustedFood {
  const FoodSwapAdjustedFood({
    required this.role,
    required this.foodId,
    required this.name,
    this.arabicName,
    required this.gramsBefore,
    required this.gramsAfter,
  });

  static FoodSwapAdjustedFood? maybeFromJson(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    final String? name = _nonBlank(raw['name']);
    final String? arabicName = _nonBlank(raw['arabic_name']);
    if (name == null && arabicName == null) return null;
    final num? before = raw['grams_before'] as num?;
    final num? after = raw['grams_after'] as num?;
    if (before == null || after == null) return null;
    return FoodSwapAdjustedFood(
      role: raw['role'] as String? ?? '',
      foodId: raw['food_id'] as String? ?? '',
      name: name ?? arabicName!,
      arabicName: arabicName,
      gramsBefore: before.toDouble(),
      gramsAfter: after.toDouble(),
    );
  }

  static String? _nonBlank(dynamic value) {
    if (value is! String) return null;
    final String trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  final String role;
  final String foodId;
  final String name;
  final String? arabicName;
  final double gramsBefore;
  final double gramsAfter;

  String displayName(bool arabic) => arabic ? arabicName ?? name : name;
}

/// How far the meal ends from the original after a swap that cannot stay close
/// (#1220): the new meal minus the original meal.
class FoodSwapMealGap {
  const FoodSwapMealGap({
    this.calories = 0,
    this.protein = 0,
    this.carbs = 0,
    this.fat = 0,
  });

  static FoodSwapMealGap? maybeFromJson(dynamic raw) {
    if (raw is! Map<String, dynamic>) return null;
    double value(String key) {
      final dynamic number = raw[key];
      return number is num && number.isFinite ? number.toDouble() : 0;
    }

    return FoodSwapMealGap(
      calories: value('calories'),
      protein: value('protein_g'),
      carbs: value('carbs_g'),
      fat: value('fat_g'),
    );
  }

  final double calories;
  final double protein;
  final double carbs;
  final double fat;
}

class FoodSwapCandidate {
  const FoodSwapCandidate({
    required this.food,
    required this.allowed,
    this.grams,
    this.calories,
    this.protein,
    this.adjustedFoods = const <FoodSwapAdjustedFood>[],
    this.price,
    this.limitWarning = const <String, String>{},
    this.mealGap,
  });
  factory FoodSwapCandidate.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic>? totals = json['totals'] as Map<String, dynamic>?;
    final bool allowed = json['allowed'] as bool;
    final List<dynamic>? rawAdjusted = json['adjusted_foods'] as List<dynamic>?;
    final List<FoodSwapAdjustedFood> adjustedFoods = rawAdjusted == null
        ? const <FoodSwapAdjustedFood>[]
        : List<FoodSwapAdjustedFood>.unmodifiable(
            rawAdjusted
                .map(FoodSwapAdjustedFood.maybeFromJson)
                .whereType<FoodSwapAdjustedFood>(),
          );
    return FoodSwapCandidate(
      food: FoodLibraryItem.fromJson(json['food'] as Map<String, dynamic>),
      allowed: allowed,
      grams: allowed ? (json['grams'] as num).toDouble() : null,
      calories: allowed ? (totals!['calories'] as num).toDouble() : null,
      protein: allowed ? (totals!['protein_g'] as num).toDouble() : null,
      adjustedFoods: adjustedFoods,
      price: FoodPrice.maybe(json['price']),
      limitWarning: <String, String>{
        if (json['limit_warning'] case final Map<String, dynamic> warning)
          for (final String language in <String>['en', 'ar'])
            if (warning[language] case final String text when text.isNotEmpty)
              language: text,
      },
      mealGap: FoodSwapMealGap.maybeFromJson(json['meal_gap']),
    );
  }
  final FoodLibraryItem food;
  final bool allowed;
  final double? grams;
  final double? calories;
  final double? protein;
  final List<FoodSwapAdjustedFood> adjustedFoods;
  /// The resolved price, labeled like the weekly cost (#999); null when unpriced.
  final FoodPrice? price;

  /// Heads-up by language when this food goes over a food limit (#1159);
  /// empty when it does not. The Player can still choose the food.
  final Map<String, String> limitWarning;

  /// Set only when the meal cannot stay close to the original (#1220).
  final FoodSwapMealGap? mealGap;
}

class FoodSwapCandidates {
  const FoodSwapCandidates({required this.staples, required this.search});
  factory FoodSwapCandidates.fromJson(Map<String, dynamic> json) => FoodSwapCandidates(
    staples: (json['staples'] as List<dynamic>)
      .map((dynamic food) => FoodSwapCandidate.fromJson(food as Map<String, dynamic>)).toList(),
    search: (json['search'] as List<dynamic>)
      .map((dynamic food) => FoodSwapCandidate.fromJson(food as Map<String, dynamic>)).toList(),
  );
  final List<FoodSwapCandidate> staples;
  final List<FoodSwapCandidate> search;
}
