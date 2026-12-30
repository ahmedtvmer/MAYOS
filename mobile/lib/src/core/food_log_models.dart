import 'planned_meals_models.dart';

class FoodNutrients {
  const FoodNutrients({
    required this.kcal,
    required this.protein,
    required this.carbs,
    required this.fat,
  });

  factory FoodNutrients.fromJson(Map<String, dynamic> json) => FoodNutrients(
        kcal: (json['energy_kcal'] as num? ?? 0).toDouble(),
        protein: (json['protein_g'] as num? ?? 0).toDouble(),
        carbs: (json['carbohydrate_g'] as num? ?? 0).toDouble(),
        fat: (json['fat_g'] as num? ?? 0).toDouble(),
      );

  final double kcal;
  final double protein;
  final double carbs;
  final double fat;

  FoodNutrients forGrams(double grams) => FoodNutrients(
        kcal: kcal * grams / 100,
        protein: protein * grams / 100,
        carbs: carbs * grams / 100,
        fat: fat * grams / 100,
      );
}

class FoodLibraryItem {
  const FoodLibraryItem({
    required this.id,
    required this.name,
    this.arabicName,
    required this.nutrients,
    this.portionLabel,
    this.portionGrams,
    this.staple = false,
    this.recipe = false,
    this.loggedCount = 0,
    this.restrictionReasons = const <String>[],
  });

  factory FoodLibraryItem.fromJson(
    Map<String, dynamic> json,
  ) =>
      FoodLibraryItem(
        id: json['id'] as String,
        name: json['name'] as String,
        arabicName:
            json['reviewed'] == true ? json['arabic_name'] as String? : null,
        nutrients: FoodNutrients.fromJson(
          json['nutrients'] as Map<String, dynamic>,
        ),
        portionLabel: json['portion_label'] as String?,
        portionGrams: (json['portion_grams'] as num?)?.toDouble(),
        staple:
            (json['staple_roles'] as List<dynamic>? ?? <dynamic>[]).isNotEmpty,
        recipe:
            (json['ingredients'] as List<dynamic>? ?? <dynamic>[]).isNotEmpty,
        loggedCount: (json['logged_count'] as num? ?? 0).toInt(),
        restrictionReasons:
            (json['restriction_reasons'] as List<dynamic>? ?? <dynamic>[])
                .cast<String>(),
      );

  final String id;
  final String name;
  final String? arabicName;
  final FoodNutrients nutrients;
  final String? portionLabel;
  final double? portionGrams;
  final bool staple;
  final bool recipe;
  final int loggedCount;
  final List<String> restrictionReasons;

  String displayName(bool arabic) => arabic ? arabicName ?? name : name;
}

class FoodLogEntry {
  const FoodLogEntry({
    required this.id,
    required this.food,
    required this.nutrients,
    required this.grams,
    required this.quantity,
    required this.unit,
    required this.mealLabel,
    required this.loggedTime,
    this.mealSlot,
    this.kind = 'library_food',
    this.blankMacros = const <String>{},
  });

  factory FoodLogEntry.fromJson(Map<String, dynamic> json) => FoodLogEntry(
        id: json['id'] as String,
        food: FoodLibraryItem(
          id: json['food_id'] as String? ?? '',
          name: json['name'] as String,
          arabicName: json['arabic_name'] as String?,
          nutrients: FoodNutrients.fromJson(
            json['nutrients_per_100g'] as Map<String, dynamic>? ??
                <String, dynamic>{},
          ),
          portionLabel: json['portion_label'] as String?,
          portionGrams: (json['portion_grams'] as num?)?.toDouble(),
        ),
        nutrients: FoodNutrients.fromJson(
          json['nutrients'] as Map<String, dynamic>,
        ),
        grams: (json['grams'] as num? ?? 0).toDouble(),
        quantity: (json['quantity'] as num? ?? 0).toDouble(),
        unit: json['unit'] as String? ?? 'grams',
        mealLabel: json['meal_label'] as String,
        loggedTime: json['logged_time'] as String,
        mealSlot: json['meal_slot'] as String?,
        kind: json['kind'] as String? ?? 'library_food',
        blankMacros: <String>{
          for (final String key in <String>[
            'protein_g',
            'carbohydrate_g',
            'fat_g'
          ])
            if ((json['nutrients'] as Map<String, dynamic>)[key] == null) key,
        },
      );

  /// The name a Quick add shows: a food saved from chat keeps its own name
  /// (#1053); a typed Quick add has none and shows "Quick add".
  String? get quickAddName {
    if (kind != 'quick_add') return null;
    final String name = food.name.trim();
    return name.isEmpty || name == 'quick_add' || name == 'Quick add' ? null : name;
  }

  final String id;
  final FoodLibraryItem food;
  final FoodNutrients nutrients;
  final double grams;
  final double quantity;
  final String unit;
  final String mealLabel;
  final String loggedTime;
  final String? mealSlot;
  final String kind;
  final Set<String> blankMacros;
}

/// One Cardio entry behind the day's burned calories (#739).
class DayCardioEntry {
  const DayCardioEntry({required this.machine, this.minutes});

  factory DayCardioEntry.fromJson(Map<String, dynamic> json) => DayCardioEntry(
      machine: json['machine'] as String,
      minutes: (json['minutes'] as num?)?.toInt());

  final String machine;
  final int? minutes;
}

class FoodLogDay {
  const FoodLogDay({
    required this.date,
    required this.today,
    required this.editable,
    required this.entries,
    required this.totals,
    this.cardioBurnedKcal = 0,
    this.cardioAdjustmentKcal = 0,
    this.cardioEntries = const <DayCardioEntry>[],
    this.remaining,
    this.targets,
    this.waterGlasses,
    this.adherence,
    this.plannedMeals,
    this.nutritionState,
    this.blockedReason,
  });

  factory FoodLogDay.fromJson(Map<String, dynamic> json) => FoodLogDay(
        date: DateTime.parse(json['date'] as String),
        today: DateTime.parse(json['today'] as String),
        editable: json['editable'] == true,
        entries: (json['entries'] as List<dynamic>)
            .map(
              (dynamic entry) =>
                  FoodLogEntry.fromJson(entry as Map<String, dynamic>),
            )
            .toList(),
        totals: FoodNutrients.fromJson(json['totals'] as Map<String, dynamic>),
        cardioBurnedKcal: (json['cardio_burned_kcal'] as num? ?? 0).toInt(),
        cardioAdjustmentKcal:
            (json['cardio_adjustment_kcal'] as num? ?? 0).toInt(),
        cardioEntries: (json['cardio_entries'] as List<dynamic>? ?? <dynamic>[])
            .map((dynamic entry) =>
                DayCardioEntry.fromJson(entry as Map<String, dynamic>))
            .toList(),
        remaining: json['remaining'] == null
            ? null
            : FoodNutrients.fromJson(json['remaining'] as Map<String, dynamic>),
        targets: json['targets'] as Map<String, dynamic>?,
        waterGlasses: (json['water_glasses'] as num?)?.toInt(),
        adherence: json['adherence'] as String?,
        plannedMeals: json['planned_meals'] == null
            ? null
            : PlannedMeals.fromJson(
                json['planned_meals'] as Map<String, dynamic>),
        nutritionState: json['nutrition_state'] as String?,
        blockedReason: json['blocked_reason'] as String?,
      );

  final DateTime date;
  final DateTime today;
  final bool editable;
  final List<FoodLogEntry> entries;
  final FoodNutrients totals;
  final int cardioBurnedKcal;
  final int cardioAdjustmentKcal;
  final List<DayCardioEntry> cardioEntries;
  final FoodNutrients? remaining;
  final Map<String, dynamic>? targets;
  final int? waterGlasses;
  final String? adherence;
  final PlannedMeals? plannedMeals;
  final String? nutritionState;
  final String? blockedReason;
}
