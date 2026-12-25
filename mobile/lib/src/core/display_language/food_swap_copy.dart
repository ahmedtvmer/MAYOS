import '../food_swap_models.dart';
import 'meal_setup_copy.dart';

class FoodSwapCopy extends MealSetupCopy {
  const FoodSwapCopy(super.languageCode);

  String get swap => isArabic ? 'تبديل الطعام' : 'Swap food';
  String swapFood(String food) => isArabic ? 'تبديل $food' : 'Swap $food';
  String staysWithin(String meal, int kcal) => isArabic
      ? 'تبقى $meal ضمن نحو $kcal سعرة من خطتها.'
      : '$meal stays within about $kcal kcal of its plan.';
  String get currentFood => isArabic ? 'الطعام الحالي' : 'Current food';
  String optionAmount(double grams, double kcal) => isArabic
      ? '${grams.toStringAsFixed(1)} جم · ${kcal.round()} سعرة'
      : '${grams.toStringAsFixed(1)} g · ${kcal.round()} kcal';
  String get scopeQuestion =>
      isArabic ? 'التبديل ده لإمتى؟' : 'How long is this swap for?';
  String get todayOnly => isArabic ? 'النهارده بس' : 'Today only';
  String get always => isArabic ? 'على طول' : 'Always';
  String get thatDayOnly => isArabic ? 'اليوم ده بس' : 'That day only';
  String todayScopeNote(String food) => isArabic
      ? 'خطتك زي ما هي. من بكرة الوجبة ترجع لـ $food.'
      : 'Your plan stays the same. Tomorrow this meal goes back to $food.';
  String get alwaysScopeNote => isArabic
      ? 'بيتغير في خطتك في أيام التدريب والراحة.'
      : 'Changes your plan on training and rest days.';
  String get saveToday => isArabic ? 'بدّل النهارده بس' : 'Swap for today';
  String get saveAlways => isArabic ? 'احفظ في خطتي' : 'Save in my plan';
  String insteadOf(String food) => isArabic ? 'بدل $food' : 'Instead of $food';
  String undoSwapLabel({
    required String currentFood,
    required String originalFood,
  }) => isArabic ? 'رجّع $originalFood' : 'Undo swap of $currentFood';
  String get savedToday => isArabic ? 'اتبدل النهارده بس.' : 'Swapped for today only.';
  String get undone => isArabic ? 'رجع الأكل الأصلي.' : 'The original food is back.';
  String get nextStaples =>
      isArabic ? 'الأطعمة الأساسية التالية' : 'Next Staple foods';
  String get searchResults => isArabic ? 'نتائج البحث' : 'Search results';
  /// Staples listed under search results (#974); [part] is the shown part label.
  String otherStaples(String part) => part.isEmpty
      ? (isArabic ? 'أطعمة أساسية أخرى' : 'Other Staple foods')
      : (isArabic ? '$part أخرى من أطعمتك الأساسية' : 'Other ${part.toLowerCase()} from your Staples');
  String get searchHint =>
      isArabic ? 'أو ابحث عن طعام آخر' : 'Or search for another food';
  String get noStaples => isArabic
      ? 'لا توجد بدائل أساسية مناسبة؛ ابحث عن طعام آخر.'
      : 'No suitable Staple alternatives; search for another food.';
  String get unavailableSwap => isArabic
      ? 'لا يمكن استخدام هذا الطعام في تبديل الطعام في الخطة.'
      : 'This food cannot be used for a Food swap.';
  String get saved =>
      isArabic ? 'حُفظ تبديل الطعام في خطتك.' : 'Food swap saved in your plan.';
  String preview(double grams, double calories, double protein) => isArabic
      ? '${grams.toStringAsFixed(1)} غ · إجمالي الوجبة: ${calories.round()} سعرة · ${protein.toStringAsFixed(1)} غ بروتين'
      : '${grams.toStringAsFixed(1)} g · Meal total: ${calories.round()} kcal · ${protein.toStringAsFixed(1)} g protein';

  String get limitWarningNote => isArabic
      ? 'التنبيه للعلم بس. تقدر تختار الأكل عادي.'
      : 'The note is just so you know. You can still choose the food.';

  String get adjustedFoodsLabel => isArabic
      ? 'عشان الوجبة تفضل زي ما هي، دول كمان هيتغيروا:'
      : 'To keep the meal the same, these change too:';

  /// One line on how far the meal ends from the original (#1220); null when
  /// the difference is too small to name.
  String? mealGapLine(FoodSwapMealGap gap) {
    final int kcal = (gap.calories.abs() / 5).round() * 5;
    final bool lower = gap.calories < 0;
    final List<(String, String, double)> macros = <(String, String, double)>[
      ('protein', 'البروتين', gap.protein),
      ('carbs', 'الكارب', gap.carbs),
      ('fat', 'الدهون', gap.fat),
    ]..sort(((String, String, double) a, (String, String, double) b) =>
        b.$3.abs().compareTo(a.$3.abs()));
    final (String english, String arabic, double grams) = macros.first;
    final String? macro = grams.abs() <= 10
        ? null
        : isArabic
            ? '$arabic ${grams < 0 ? 'أقل' : 'أزيد'} بحوالي ${grams.abs().round()} جم'
            : 'about ${grams.abs().round()} g ${grams < 0 ? 'less' : 'more'} $english';
    if (kcal == 0) {
      if (macro == null) return null;
      return isArabic ? 'في الوجبة دي، $macro.' : 'This meal ends with $macro.';
    }
    if (isArabic) {
      final String calories =
          'الوجبة هتبقى ${lower ? 'أقل' : 'أزيد'} بحوالي $kcal سعرة';
      return macro == null ? '$calories.' : '$calories، و$macro.';
    }
    final String calories =
        'This meal ends about $kcal kcal ${lower ? 'lower' : 'higher'}';
    return macro == null ? '$calories.' : '$calories, with $macro.';
  }

  /// Zero grams before means a small side was added to the meal; zero after
  /// means an earlier side was taken out (#1220).
  String adjustedFoodLine(String name, double beforeGrams, double afterGrams) {
    final String before = _formatGrams(beforeGrams);
    final String after = _formatGrams(afterGrams);
    if (beforeGrams <= 0) {
      return isArabic ? 'هنضيف $name: $after جم' : '$name: $after g added';
    }
    if (afterGrams <= 0) {
      return isArabic ? 'هنشيل $name' : '$name: removed';
    }
    return isArabic
        ? '$name: من $before جم لـ $after جم'
        : '$name: $before g → $after g';
  }

  String adjustedFoodSemantics(
    String name,
    double beforeGrams,
    double afterGrams,
  ) {
    final String before = _formatGrams(beforeGrams);
    final String after = _formatGrams(afterGrams);
    if (beforeGrams <= 0) {
      return isArabic
          ? 'هنضيف $name للوجبة، $after جرام.'
          : '$name is added to the meal, $after grams.';
    }
    if (afterGrams <= 0) {
      return isArabic
          ? 'هنشيل $name من الوجبة.'
          : '$name is removed from the meal.';
    }
    return isArabic
        ? '$name بيتغير من $before جرام إلى $after جرام.'
        : '$name changes from $before grams to $after grams.';
  }

  String _formatGrams(double grams) {
    final double rounded = (grams * 10).roundToDouble() / 10;
    return rounded == rounded.roundToDouble()
        ? rounded.toStringAsFixed(0)
        : rounded.toStringAsFixed(1);
  }
}
