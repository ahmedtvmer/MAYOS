class PlannedMeals {
  const PlannedMeals({
    required this.status,
    required this.meals,
    this.reason,
    this.missingSlot,
    this.missingRole,
    this.date,
    this.planVersionId,
    this.author,
    this.enabled = false,
    this.canEnable = false,
    this.canSwap = false,
    this.canRequestSwap = false,
    this.canEditMeals = false,
    this.hasOwnMeals = false,
    this.targetsChanged = false,
    this.dayType,
    this.scheduledDayType,
    this.dayTypeChanged = false,
    this.hasTrainingSchedule,
    this.trainingDaysPromptSeen = true,
    this.dayTotals = const PlannedMacros(),
    this.targets = const PlannedMacros(),
    this.gapNote = const <String, String>{},
  });

  factory PlannedMeals.fromJson(Map<String, dynamic> json) => PlannedMeals(
    status: json['status'] as String,
    reason: json['reason'] as String?,
    missingSlot: json['missing_slot'] as String?,
    missingRole: json['missing_role'] as String?,
    date: json['date'] as String?,
    planVersionId: (json['plan_version_id'] as num?)?.toInt(),
    author: json['author'] as String?,
    enabled: json['enabled'] == true,
    canEnable: json['can_enable'] as bool? ?? false,
    canSwap: json['can_swap'] as bool? ?? false,
    canRequestSwap: json['can_request_swap'] as bool? ?? false,
    canEditMeals: json['can_edit_meals'] == true,
    hasOwnMeals: json['has_own_meals'] == true,
    targetsChanged: json['targets_changed'] as bool? ?? false,
    dayType: json['day_type'] as String?,
    scheduledDayType: json['scheduled_day_type'] as String?,
    dayTypeChanged: json['day_type_changed'] == true,
    hasTrainingSchedule: json['has_training_schedule'] as bool?,
    trainingDaysPromptSeen: json['training_days_prompt_seen'] as bool? ?? true,
    dayTotals: PlannedMacros.fromJson(
      json['day_totals'] as Map<String, dynamic>? ?? <String, dynamic>{},
    ),
    targets: PlannedMacros.fromJson(
      json['targets'] as Map<String, dynamic>? ?? <String, dynamic>{},
    ),
    gapNote: (json['gap_note'] as Map<String, dynamic>? ?? <String, dynamic>{})
        .map(
          (String key, dynamic value) =>
              MapEntry<String, String>(key, value as String),
        ),
    meals: (json['meals'] as List<dynamic>? ?? <dynamic>[])
        .map(
          (dynamic meal) => PlannedMeal.fromJson(meal as Map<String, dynamic>),
        )
        .toList(),
  );

  final String status;
  final String? reason;

  /// The meal and part left without a food when [reason] is `staples` (#966).
  final String? missingSlot;
  final String? missingRole;
  final String? date;
  final int? planVersionId;
  final String? author;
  final bool enabled;
  final bool canEnable;
  final bool canSwap;
  final bool canRequestSwap;

  /// The Player may change the foods of a meal (#1271).
  final bool canEditMeals;

  /// A meal was changed for good, so building new meals would replace it.
  final bool hasOwnMeals;
  final bool targetsChanged;
  final String? dayType;
  final String? scheduledDayType;
  final bool dayTypeChanged;
  final bool? hasTrainingSchedule;
  final bool trainingDaysPromptSeen;
  final PlannedMacros dayTotals;
  final PlannedMacros targets;
  final List<PlannedMeal> meals;
  final Map<String, String> gapNote;
}

class NutritionDayComparison {
  const NutritionDayComparison({
    required this.trainingDays,
    required this.trainingDay,
    required this.restDay,
    this.trainingTime,
  });

  factory NutritionDayComparison.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> days =
        json['days'] as Map<String, dynamic>? ?? <String, dynamic>{};
    return NutritionDayComparison(
      trainingDays: (json['training_days'] as List<dynamic>? ?? <dynamic>[])
          .map((dynamic day) => (day as num).toInt())
          .toList(),
      trainingTime: json['training_time'] as String?,
      trainingDay: NutritionDayComparisonDay.fromJson(
        days['training_day'] as Map<String, dynamic>? ?? <String, dynamic>{},
      ),
      restDay: NutritionDayComparisonDay.fromJson(
        days['rest_day'] as Map<String, dynamic>? ?? <String, dynamic>{},
      ),
    );
  }

  final List<int> trainingDays;
  final String? trainingTime;
  final NutritionDayComparisonDay trainingDay;
  final NutritionDayComparisonDay restDay;
}

class NutritionDayComparisonDay {
  const NutritionDayComparisonDay({
    this.calories,
    this.proteinG,
    this.carbsG,
    this.fatG,
    this.waterMl,
    this.waterGlasses,
    this.slots = const <NutritionDayComparisonSlot>[],
  });

  factory NutritionDayComparisonDay.fromJson(Map<String, dynamic> json) =>
      NutritionDayComparisonDay(
        calories: (json['calories'] as num?)?.toDouble(),
        proteinG: (json['protein_g'] as num?)?.toDouble(),
        carbsG: (json['carbs_g'] as num?)?.toDouble(),
        fatG: (json['fat_g'] as num?)?.toDouble(),
        waterMl: (json['water_ml'] as num?)?.toInt(),
        waterGlasses: (json['water_glasses'] as num?)?.toInt(),
        slots: (json['slots'] as List<dynamic>? ?? <dynamic>[])
            .map(
              (dynamic slot) => NutritionDayComparisonSlot.fromJson(
                slot as Map<String, dynamic>,
              ),
            )
            .toList(),
      );

  final double? calories;
  final double? proteinG;
  final double? carbsG;
  final double? fatG;
  final int? waterMl;
  final int? waterGlasses;
  final List<NutritionDayComparisonSlot> slots;
}

class NutritionDayComparisonSlot {
  const NutritionDayComparisonSlot({
    required this.slot,
    required this.carbsG,
  });

  factory NutritionDayComparisonSlot.fromJson(Map<String, dynamic> json) =>
      NutritionDayComparisonSlot(
        slot: json['slot'] as String,
        carbsG: (json['carbs_g'] as num).round(),
      );

  final String slot;
  final int carbsG;
}

class PlannedMacros {
  const PlannedMacros({this.calories, this.protein, this.carbs, this.fat});

  factory PlannedMacros.fromJson(Map<String, dynamic> json) => PlannedMacros(
    calories: (json['calories'] as num?)?.toDouble(),
    protein: (json['protein_g'] as num?)?.toDouble(),
    carbs: (json['carbs_g'] as num?)?.toDouble(),
    fat: (json['fat_g'] as num?)?.toDouble(),
  );

  final double? calories;
  final double? protein;
  final double? carbs;
  final double? fat;
}

class PlannedMeal {
  const PlannedMeal({
    required this.slot,
    required this.foods,
    required this.calories,
    this.name = '',
    this.note = '',
    this.totals = const PlannedMacros(),
    this.targetDeviation = const <String, double>{},
    this.beforeTrainingSnack = false,
    this.editedToday = false,
  });
  factory PlannedMeal.fromJson(Map<String, dynamic> json) => PlannedMeal(
    slot: json['slot'] as String,
    beforeTrainingSnack: json['before_training_snack'] == true,
    editedToday: json['edited_today'] != null,
    name: json['name'] as String? ?? '',
    note: json['note'] as String? ?? '',
    totals: PlannedMacros.fromJson(
      json['totals'] as Map<String, dynamic>? ?? <String, dynamic>{},
    ),
    targetDeviation:
        (json['target_deviation'] as Map<String, dynamic>? ??
                <String, dynamic>{})
            .map(
              (String key, dynamic amount) =>
                  MapEntry<String, double>(key, (amount as num).toDouble()),
            ),
    foods: (json['foods'] as List<dynamic>)
        .map(
          (dynamic food) => PlannedFood.fromJson(food as Map<String, dynamic>),
        )
        .toList(),
    calories: (json['totals']['calories'] as num).toDouble(),
  );
  final String slot;
  final String name;
  final String note;
  final PlannedMacros totals;
  final Map<String, double> targetDeviation;
  final List<PlannedFood> foods;
  final double calories;

  /// The snack added about an hour before evening training (#1176).
  final bool beforeTrainingSnack;

  /// The Player changed this meal for that day only (#1271).
  final bool editedToday;
}

class PlannedFoodTodaySwap {
  const PlannedFoodTodaySwap({
    required this.originalId,
    required this.originalName,
    this.originalArabicName,
  });

  factory PlannedFoodTodaySwap.fromJson(Map<String, dynamic> json) =>
      PlannedFoodTodaySwap(
        originalId: json['original_id'] as String? ?? '',
        originalName: json['original_name'] as String? ?? '',
        originalArabicName: json['original_arabic_name'] as String?,
      );

  final String originalId;
  final String originalName;
  final String? originalArabicName;

  String displayName(bool isArabic) =>
      isArabic ? (originalArabicName ?? originalName) : originalName;
}

class PlannedFood {
  const PlannedFood({
    required this.name,
    required this.grams,
    this.arabicName,
    this.portionLabel,
    this.portionGrams,
    this.id = '',
    this.role = '',
    this.part = '',
    this.macros = const PlannedMacros(),
    this.todaySwap,
  });
  factory PlannedFood.fromJson(Map<String, dynamic> json) => PlannedFood(
    name: json['name'] as String,
    arabicName: json['arabic_name'] as String?,
    id: json['id'] as String? ?? '',
    role: json['role'] as String? ?? '',
    part: json['part'] as String? ?? '',
    grams: (json['grams'] as num).toDouble(),
    portionLabel: json['portion_label'] as String?,
    portionGrams: (json['portion_grams'] as num?)?.toDouble(),
    macros: PlannedMacros.fromJson(
      json['macros'] as Map<String, dynamic>? ?? <String, dynamic>{},
    ),
    todaySwap: json['today_swap'] is Map
        ? PlannedFoodTodaySwap.fromJson(
            Map<String, dynamic>.from(json['today_swap'] as Map),
          )
        : null,
  );
  final String name;
  final String id;
  final String role;

  /// protein, carb, fat or fiber, shown as a beginner's label (#974).
  final String part;
  final String? arabicName;
  final double grams;
  final String? portionLabel;
  final double? portionGrams;
  final PlannedMacros macros;
  final PlannedFoodTodaySwap? todaySwap;
}
