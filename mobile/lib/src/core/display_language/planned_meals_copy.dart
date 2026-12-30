import '../planned_meals_models.dart';

class PlannedMealsCopy {
  const PlannedMealsCopy(this.language);
  final String language;
  bool get arabic => language == 'ar';
  String get title => arabic ? 'الوجبات المخططة' : 'Planned meals';
  String get loggedLabel => arabic ? 'مسجلة' : 'Logged';
  String get foodColumn => arabic ? 'الطعام' : 'Food';
  String get amountColumn => arabic ? 'الكمية' : 'Amount';
  String get dayTotal => arabic ? 'إجمالي اليوم' : 'Day total';
  /// Under the Target row when extra cardio raised it (#739).
  String targetFromCardio(int kcal) => arabic
      ? 'الهدف زاد $kcal سعرة من الكارديو'
      : 'Target includes +$kcal kcal from cardio';
  String get target => arabic ? 'الهدف' : 'Target';
  String get logAction => arabic ? 'سجّل' : 'Log';
  String logMeal(String name) => arabic ? 'سجّل وجبة $name' : 'Log $name';
  String get turnOn => arabic ? 'تفعيل الوجبات' : 'Turn on meals';
  String get introduction => arabic
      ? 'وجبات من أطعمة أساسية بحصص واقعية تراعي قيودك الغذائية. '
          'نقارن مجموع اليوم بالأهداف: ٥٪ للسعرات والبروتين و١٠٪ '
          'للكربوهيدرات والدهون، ونوضح أي فرق خارج هذه الحدود.'
      : 'Staple foods in realistic portions that respect your Food restrictions. '
          'We check the day against targets: 5% for calories and protein, '
          '10% for carbs and fat, and explain any gap outside those ranges.';
  /// Part labels under each food (#974).
  String partLabel(String part) => switch (part) {
    'protein' => arabic ? 'بروتين' : 'Protein',
    'carb' => arabic ? 'نشويات' : 'Carb',
    'fat' => arabic ? 'دهون' : 'Fat',
    'fiber' => arabic ? 'ألياف' : 'Fibers',
    _ => '',
  };
  String get hintsButton =>
      arabic ? 'معنى السعرات والبروتين والنشويات والدهون' : 'What kcal, P, C and F mean';
  String get hintKcal => arabic ? 'الطاقة في الأكل.' : 'Energy in the food.';
  String get hintProtein =>
      arabic ? 'بروتين بالجرام. يبني العضل.' : 'Protein, grams. Builds muscle.';
  String get hintCarb =>
      arabic ? 'نشويات بالجرام. وقود التمرين.' : 'Carbs, grams. Fuel for training.';
  String get hintFat =>
      arabic ? 'دهون بالجرام. مهمة للصحة.' : 'Fat, grams. Needed for health.';
  String get hintWeighing => arabic
      ? 'اوزن الأكل بعد الطبخ. السلطة والفاكهة: اوزنها نيّة.'
      : 'Weigh after cooking. Salad and fruit: weigh raw.';
  String get swapHint => arabic
      ? 'اضغط على ⇄ لتبديل الطعام بطعام مشابه.'
      : 'Tap ⇄ to swap a food for a similar one.';
  String get unavailable => arabic
      ? 'الوجبات غير متاحة بعد. نحتاج إلى أطعمة أساسية معتمدة ذات بيانات غذائية كاملة تسمح بها قيودك الغذائية.'
      : "Meals aren't available yet. We need reviewed Staple foods with complete nutrients that your Food restrictions allow.";
  String get proteinLimit => arabic
      ? 'معرفناش نعمل وجبات تفضل تحت رقم البروتين بتاع دكتورك. أهدافك لسه ماشية عليه. جرّب أكلات تانية في إعداد الوجبات، أو اسأل دكتورك أو أخصائي التغذية.'
      : "We could not build meals that stay under your doctor's protein number. Your targets still follow it. Try other foods in Meal setup, or ask your doctor or dietitian.";
  String get limitsReached => arabic
      ? 'معرفناش نعمل وجبات تناسب قيودك الغذائية وحدود الأكل الأسبوعية. جرّب تشيل أكلة من اللي مش بتحبها في إعداد الوجبات.'
      : 'We could not build meals that fit your Food restrictions and the weekly food limits. Try removing a disliked food in Meal setup.';
  String get beforeTraining => arabic
      ? 'مفيش وجبة قبل التمرين تناسب قيودك الغذائية. جرّب تغيّر وقت التمرين أو الأكل اللي مش بتحبه في إعداد الوجبات.'
      : 'No meal before training fits your Food restrictions. Try another training time or fewer disliked foods in Meal setup.';
  String missingFood(String slotName, String role) {
    final String meal = slot(slotName);
    final String part = switch (role) {
      'protein' => arabic ? 'بروتين' : 'protein',
      'carb' => arabic ? 'كربوهيدرات' : 'carb',
      _ => arabic ? 'خضار أو دهون' : 'vegetable or fat',
    };
    return arabic
        ? 'لا يوجد $part يناسب قيودك الغذائية في $meal. احذف طعامًا لا تحبه أو حساسية، أو اختر عددًا أقل من الوجبات.'
        : 'No $part fits your Food restrictions for $meal. Remove a dislike or allergy, or choose fewer meals.';
  }
  String get targetsNeeded => arabic
      ? 'أعدّ الأهداف الغذائية أولًا.'
      : 'Set up Nutrition targets first.';
  String get coachTargetsOnly => arabic
      ? 'حدد مدربك الأهداف فقط؛ لا توجد وجبات في هذه الخطة.'
      : 'Your coach set targets only; this plan has no meals.';
  String get log => arabic ? 'تسجيل هذه الوجبة' : 'Log this meal';
  String get logged =>
      arabic ? 'أُضيفت الوجبة إلى سجل الطعام.' : 'Meal added to your Food log.';
  String get coach => arabic ? 'حددها مدربك' : 'Set by your coach';
  String get targetsChanged => arabic
      ? 'تغيّرت الأهداف؛ الوجبات بانتظار تحديث مدربك.'
      : 'Targets changed; your coach needs to update these meals.';
  String get setup => arabic
      ? 'إعداد الوجبات والقيود الغذائية'
      : 'Meal setup and Food restrictions';
  String get retry => arabic ? 'إعادة المحاولة' : 'Retry';
  String get trainingDay => arabic ? 'يوم تدريب' : 'Training day';
  String get restDay => arabic ? 'يوم راحة' : 'Rest day';
  String deviation(Map<String, double> amounts) {
    final Map<String, String> labels = <String, String>{
      'calories': arabic ? 'السعرات' : 'Calories',
      'protein_g': arabic ? 'البروتين' : 'protein',
      'carbs_g': arabic ? 'الكربوهيدرات' : 'carbs',
      'fat_g': arabic ? 'الدهون' : 'fat',
    };
    final String differences = labels.entries
        .where((entry) => amounts.containsKey(entry.key))
        .map((entry) {
      final double amount = amounts[entry.key]!;
      final String unit = entry.key == 'calories'
          ? (arabic ? 'سعرة' : 'kcal')
          : (arabic ? 'غ' : 'g');
      return '${entry.value} ${amount >= 0 ? '+' : ''}${amount.toStringAsFixed(1)} $unit';
    }).join(arabic ? '، ' : ', ');
    return arabic
        ? 'فرق الحصص العملية عن هدف الوجبة: $differences.'
        : 'Practical portions compared with the meal target: $differences.';
  }

  String slot(String slot) => switch (slot) {
        'breakfast' => arabic ? 'الإفطار' : 'Breakfast',
        'morning_snack' => arabic ? 'وجبة خفيفة صباحًا' : 'Morning snack',
        'lunch' => arabic ? 'الغداء' : 'Lunch',
        'afternoon_snack' => arabic ? 'وجبة خفيفة عصرًا' : 'Afternoon snack',
        'dinner' => arabic ? 'العشاء' : 'Dinner',
        _ => arabic ? 'وجبة' : 'Meal',
      };

  /// A Coach's own name first, then the added snack, then the Meal slot.
  String mealName(PlannedMeal meal) {
    if (meal.name.isNotEmpty) return meal.name;
    if (meal.beforeTrainingSnack) {
      return arabic ? 'سناك قبل التمرين' : 'Snack before training';
    }
    return slot(meal.slot);
  }

  String amount(double grams) =>
      '${grams.toStringAsFixed(grams == grams.roundToDouble() ? 0 : 1)} ${arabic ? 'غ' : 'g'}';
  String foodAmount(double grams, String? portionLabel, double? portionGrams) {
    final String? label = portionLabel?.trim();
    if (label == null || label.isEmpty) return amount(grams);
    if (portionGrams == null || portionGrams <= 0) return '${amount(grams)} · $label';
    final String count = (grams / portionGrams).toStringAsFixed(1);
    return '${amount(grams)} · $count $label';
  }

}
