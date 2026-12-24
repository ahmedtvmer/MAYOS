import 'food_swap_copy.dart';

/// Copy for the food profile (#999).
class FoodProfileCopy extends FoodSwapCopy {
  const FoodProfileCopy(super.languageCode);

  String get title => foodProfile;
  String get nutrition => isArabic ? 'القيم الغذائية' : 'Nutrition';
  String get per100gHeading => isArabic ? 'لكل 100 جم' : 'Per 100 g';
  String yourPortion(double grams) => isArabic
      ? 'حصتك (${grams.round()} جم)'
      : 'Your portion (${grams.round()} g)';
  String get kcal => isArabic ? 'السعرات' : 'Calories';
  @override
  String get protein => isArabic ? 'بروتين' : 'Protein';
  @override
  String get carbs => isArabic ? 'نشويات' : 'Carbs';
  @override
  String get fat => isArabic ? 'دهون' : 'Fat';
  String gramsValue(double value) =>
      isArabic ? '${_number(value)} جم' : '${_number(value)} g';
  String kcalValue(double value) =>
      isArabic ? '${value.round()} سعرة' : '${value.round()} kcal';
  String get portions => isArabic ? 'الحصص المعتادة' : 'Usual portions';
  String get price => isArabic ? 'السعر' : 'Price';
  String priceValue(double egp, String unit) => isArabic
      ? '${_number(egp)} جنيه ${unit == 'unit' ? 'للوحدة' : 'للكيلو'}'
      : '${_number(egp)} EGP ${unit == 'unit' ? 'per unit' : 'per kg'}';
  String priceAsBought(String buyName) => isArabic
      ? 'سعر $buyName زي ما بتشتريه'
      : 'Price of $buyName, as you buy it';
  String get noPrice => isArabic
      ? 'لا يوجد سعر لهذا الطعام بعد. حدد سعرك ليدخل في تكلفة الأسبوع.'
      : 'No price for this food yet. Set your price to count it in the weekly cost.';
  String source(String text) => isArabic ? 'المصدر: $text' : 'Source: $text';
  String get alternatives => isArabic ? 'بدائل في خطتك' : 'Alternatives in your plan';
  String get noAlternatives => isArabic
      ? 'لا توجد بدائل مناسبة في خطتك.'
      : 'No suitable alternatives in your plan.';
  String get swapThisFood => isArabic ? 'بدّل هذا الطعام' : 'Swap this food';
  // Short tab labels (Thomas, 2026-12-07).
  String get nutritionTab => isArabic ? 'القيم الغذائية' : 'Nutrition';
  String get portionsTab => isArabic ? 'الحصص' : 'Portions';
  String get alternativesTab => isArabic ? 'البدائل' : 'Alternatives';
  String get allergensTitle => isArabic ? 'مسببات الحساسية' : 'Allergens';
  String get loadFailed => isArabic
      ? 'تعذر تحميل ملف الطعام.'
      : 'The food profile could not be loaded.';
  String alternativeLine(double grams, double kcal, double protein) => isArabic
      ? '${grams.round()} جم · ${kcal.round()} سعرة · ${protein.round()} جم بروتين'
      : '${grams.round()} g · ${kcal.round()} kcal · ${protein.round()} g protein';

  static String _number(double value) => value == value.roundToDouble()
      ? value.toStringAsFixed(0)
      : value.toStringAsFixed(1);
}
