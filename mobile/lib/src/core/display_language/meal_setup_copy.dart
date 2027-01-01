import 'food_log_copy.dart';

class MealSetupCopy extends FoodLogCopy {
  const MealSetupCopy(super.languageCode);

  static const List<String> allergens = <String>[
    'milk', 'eggs', 'wheat_gluten', 'peanuts', 'tree_nuts', 'fish', 'shellfish', 'sesame', 'soy',
  ];
  String get mealSetup => isArabic ? 'إعداد الوجبات' : 'Meal setup';
  String get mealCount => isArabic ? 'عدد الوجبات' : 'Meals per day';
  String get trainingTime => isArabic ? 'وقت التدريب المعتاد' : 'Usual training time';
  String get trainingSnackNote => isArabic
    ? 'في أيام التمرين هتلاقي سناك صغير قبل التمرين بساعة تقريبًا، محسوب من سعراتك.'
    : 'On training days you also get a small snack about an hour before training, counted in your calories.';
  String get restrictions => isArabic ? 'القيود الغذائية' : 'Food restrictions';
  String get allergies => isArabic ? 'الحساسية الغذائية' : 'Food allergies';
  String get allergyNote => isArabic
    ? 'تعتمد التنبيهات على مسببات الحساسية المراجعة؛ قد لا تتوفر معلومات لكل طعام، لذا تحقق من مكوناته.'
    : 'Warnings use reviewed allergen tags; information may be missing for some foods, so check their ingredients.';
  String get diet => isArabic ? 'نظام الأكل' : 'What you eat';
  String get eatsEverything => isArabic ? 'باكل كل حاجة' : 'Everything';
  String get eatsEverythingNote => isArabic ? 'لحمة وفراخ وسمك وبيض وألبان.'
    : 'Meat, chicken, fish, eggs and dairy.';
  String get vegetarian => isArabic ? 'نباتي' : 'Vegetarian';
  String get vegetarianNote => isArabic ? 'من غير لحمة أو فراخ أو سمك. فيه بيض ولبن وجبنة.'
    : 'No meat, chicken or fish. Keeps eggs, milk and cheese.';
  String get vegan => isArabic ? 'صيامي / نباتي بالكامل' : 'Fasting / vegan';
  String get veganNote => isArabic
    ? 'من غير أي أكل من أصل حيواني: لا بيض ولا لبن ولا جبنة ولا سمنة ولا عسل.'
    : 'Nothing from animals: no eggs, milk, cheese, ghee or honey.';
  String get veganProteinNote => isArabic
    ? 'أكل البروتين الأساسي هنا: صويا وتوفو وعدس وفول وحمص. الحساسية اللي اخترتها فوق بتتطبّق زي ما هي.'
    : 'Your main protein foods here: soya, tofu, lentils, foul and chickpeas. The allergies you chose above still apply.';
  String get dislikes => isArabic ? 'أطعمة لا تفضلها' : 'Disliked foods';
  String get addDislike => isArabic ? 'اختر طعامًا لا تفضله' : 'Choose a disliked food';
  String get restricted => isArabic ? 'طعام مقيّد' : 'Restricted food';
  String get remove => isArabic ? 'إزالة' : 'Remove';
  String timeLabel(String time) => switch (time) {
    'morning' => isArabic ? 'صباحًا' : 'Morning',
    'afternoon' => isArabic ? 'بعد الظهر' : 'Afternoon',
    _ => isArabic ? 'مساءً' : 'Evening',
  };
  String reason(String tag) => switch (tag) {
    'milk' => isArabic ? 'الحليب' : 'Milk',
    'eggs' => isArabic ? 'البيض' : 'Eggs',
    'wheat_gluten' => isArabic ? 'القمح / الغلوتين' : 'Wheat / gluten',
    'peanuts' => isArabic ? 'الفول السوداني' : 'Peanuts',
    'tree_nuts' => isArabic ? 'المكسرات' : 'Tree nuts',
    'fish' => isArabic ? 'الأسماك' : 'Fish',
    'shellfish' => isArabic ? 'المحار والقشريات' : 'Shellfish',
    'sesame' => isArabic ? 'السمسم' : 'Sesame',
    'soy' => isArabic ? 'الصويا' : 'Soy',
    'vegetarian' => isArabic ? 'غير مناسب للنظام النباتي' : 'Not vegetarian',
    'vegan' => isArabic ? 'غير مناسب للأكل الصيامي / النباتي بالكامل' : 'Not vegan',
    'vegan_unreviewed' => isArabic
      ? 'لسه ما راجعناش إذا كان مناسب للصيامي / النباتي بالكامل' : 'Not yet reviewed as vegan',
    'allergy_food' => isArabic ? 'عندك حساسية منه' : 'Allergy',
    'disliked' => isArabic ? 'طعام لا تفضله' : 'Disliked',
    _ => tag,
  };
  String slotLayout(int count) => <String>[
    mealLabel('breakfast'), if (count == 5) mealLabel('morning_snack'),
    mealLabel('lunch'), if (count >= 4) mealLabel('afternoon_snack'), mealLabel('dinner'),
  ].join(' · ');
}
