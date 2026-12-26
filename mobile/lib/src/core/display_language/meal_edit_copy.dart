import '../food_swap_models.dart';
import '../planned_meals_models.dart';

/// Words of the edit meal screens (#1271), in Egyptian Arabic.
class MealEditCopy {
  const MealEditCopy(this.language);
  final String language;

  bool get isArabic => language == 'ar';
  String _t(String english, String arabic) => isArabic ? arabic : english;

  String meal(PlannedMeal meal) {
    if (meal.beforeTrainingSnack) {
      return _t('snack before training', 'سناك قبل التمرين');
    }
    return switch (meal.slot) {
      'breakfast' => _t('breakfast', 'الفطار'),
      'morning_snack' => _t('morning snack', 'سناك الصبح'),
      'lunch' => _t('lunch', 'الغدا'),
      'afternoon_snack' => _t('afternoon snack', 'سناك العصر'),
      'dinner' => _t('dinner', 'العشا'),
      _ => _t('meal', 'الوجبة'),
    };
  }

  String get edit => _t('Edit', 'عدّل');
  String editMeal(PlannedMeal value) =>
      _t('Edit ${meal(value)}', 'عدّل ${meal(value)}');
  String get todayOnly => _t('Today only', 'النهارده بس');
  String get always => _t('Always', 'على طول');
  String get gramsUnit => _t('g', 'جم');
  String gramsOf(String food) => _t('Grams of $food', 'جرامات $food');
  String less(String food) => _t('10 g less $food', '$food أقل 10 جم');
  String more(String food) => _t('10 g more $food', '$food أزيد 10 جم');
  String delete(String food) => _t('Delete $food', 'امسح $food');
  String get addFood => _t('Add a food', 'زوّد أكلة');
  String get thisMeal => _t('This meal', 'الوجبة دي');
  String get yourDay => _t('Your day', 'يومك');
  String get yourTarget => _t("Your day's target", 'هدف يومك');
  String get check => _t('Check changes', 'راجع التغييرات');
  String get putBack =>
      _t('Put back the planned meal', 'رجّع الوجبة الأصلية');
  String get emptyMeal => _t(
      'Keep at least one food in the meal.', 'سيب أكلة واحدة على الأقل في الوجبة.');
  String get wrongGrams => _t('Use from 1 to 1,000 g for each food.',
      'اكتب من 1 لـ 1000 جم لكل أكلة.');
  String get tooManyFoods =>
      _t('A meal can have up to 12 foods.', 'الوجبة آخرها 12 أكلة.');

  String kcal(double value) => _t('${number(value)} kcal', '${number(value)} سعرة');
  String totals(double kcal, double protein) => _t(
      '${number(kcal)} kcal, ${number(protein)} g protein',
      '${number(kcal)} سعرة، ${number(protein)} جم بروتين');

  String addTo(PlannedMeal value) =>
      _t('Add a food to ${meal(value)}', 'زوّد أكلة في ${meal(value)}');
  String get searchFoods => _t('Search foods', 'دوّر على أكلة');
  String get commonFoods => _t('Common foods', 'أكلات منتشرة');
  String kcalIn100(double value) =>
      _t('${number(value)} kcal in 100 g', '${number(value)} سعرة في 100 جم');
  String get noFoods => _t('No foods found. Try another name.',
      'مفيش نتايج. جرّب اسم تاني.');
  String get restrictedHidden => _t(
      "Foods you marked as restricted don't show here.",
      'الأكل اللي إنت مانعه مش بيظهر هنا.');
  String get howMuch => _t('How much?', 'قد إيه؟');
  String optionLine(double kcal, double protein, double? cost) => cost == null
      ? totals(kcal, protein)
      : _t('${totals(kcal, protein)}, about ${number(cost)} EGP',
          '${totals(kcal, protein)}، حوالي ${number(cost)} جنيه');
  String add(PlannedMeal value) =>
      _t('Add to ${meal(value)}', 'زوّدها في ${meal(value)}');

  String get checkTitle => _t('Check your changes', 'راجع تغييراتك');
  String mealFor(PlannedMeal value, FoodSwapScope scope, List<String> days) {
    final String name = meal(value);
    final String title = isArabic
        ? name
        : '${name[0].toUpperCase()}${name.substring(1)}';
    if (scope == FoodSwapScope.today) {
      return _t('$title, today only', '$title، النهارده بس');
    }
    if (days.length > 1) return _t('$title, every day', '$title، كل يوم');
    return days.contains('training_day')
        ? _t('$title, on training days', '$title، في أيام التمرين')
        : _t('$title, on rest days', '$title، في أيام الراحة');
  }

  String change(double? before, double? after) {
    if (after == null) return _t('Deleted', 'اتمسحت');
    if (before == null) {
      return _t('Added, ${grams(after)} g', 'جديدة، ${grams(after)} جم');
    }
    return _t('${grams(before)} to ${grams(after)} g',
        'من ${grams(before)} لـ ${grams(after)} جم');
  }

  String get calories => _t('Calories', 'السعرات');
  String get protein => _t('Protein', 'البروتين');
  String fromTo(num before, num after, {String unit = ''}) {
    final String tail = unit.isEmpty ? '' : ' $unit';
    return _t('${number(before)} to ${number(after)}$tail',
        'من ${number(before)} لـ ${number(after)}$tail');
  }

  String costLabel(FoodSwapScope scope) => scope == FoodSwapScope.today
      ? _t('Food cost this week', 'تكلفة الأكل الأسبوع ده')
      : _t('Food cost a week', 'تكلفة الأكل في الأسبوع');
  String get egp => _t('EGP', 'جنيه');
  String overBudget(num over, num budget) => _t(
      'This goes ${number(over)} EGP over your weekly budget of ${number(budget)} EGP. You can still save it.',
      'كده هتعدّي ميزانية الأسبوع (${number(budget)} جنيه) بـ ${number(over)} جنيه. تقدر تحفظ عادي.');
  String get noAnimalProtein => _t(
      'This meal will have no animal protein. You can still save it.',
      'الوجبة دي مش هيبقى فيها بروتين حيواني. تقدر تحفظ عادي.');
  String unpriced(String foods) => _t(
      'No price yet for $foods, so the cost is higher than shown.',
      'لسه مفيش سعر لـ $foods، فالتكلفة أعلى من اللي ظاهر.');
  String get othersStay =>
      _t('Your other foods stay the same.', 'باقي أكلك زي ما هو.');
  String get alwaysNote => _t(
      'If you change your budget, targets or meal setup later, MAYOS builds new meals and this change is replaced.',
      'لو غيّرت الميزانية أو الأهداف أو إعداد الوجبات بعدين، مايوس هيعمل وجبات جديدة مكان التغيير ده.');
  String get cannotSave => _t("This can't be saved", 'مينفعش يتحفظ');
  String overProtein(int protein, int limit, {required bool fromDoctor}) =>
      fromDoctor
          ? _t(
              "Your day would have $protein g of protein. Your doctor's number is $limit g. Lower a protein food.",
              'يومك هيبقى فيه $protein جم بروتين، ورقم دكتورك $limit جم. قلّل أكلة فيها بروتين.')
          : _t(
              'Your day would have $protein g of protein. Your daily limit is $limit g because of your health condition. Lower a protein food.',
              'يومك هيبقى فيه $protein جم بروتين، وحدّك في اليوم $limit جم بسبب حالتك الصحية. قلّل أكلة فيها بروتين.');
  String save(FoodSwapScope scope) => scope == FoodSwapScope.today
      ? _t('Save for today', 'احفظ النهارده بس')
      : _t('Save in my plan', 'احفظ في خطتي');
  String get keepEditing => _t('Keep editing', 'كمّل تعديل');
  String saved(FoodSwapScope scope) => scope == FoodSwapScope.today
      ? _t('Meal changed for today.', 'الوجبة اتغيرت النهارده بس.')
      : _t('Meal saved in your plan.', 'الوجبة اتحفظت في خطتك.');
  String get retry => _t('Try again', 'حاول تاني');

  String get replaceTitle =>
      _t('This replaces the meals you changed', 'ده هيشيل الوجبات اللي عدّلتها');
  String get replaceBody => _t(
      'MAYOS will build new meals, so the foods and grams you set yourself will be gone.',
      'مايوس هيعمل وجبات جديدة، فالأكل والجرامات اللي حددتهم بنفسك هيروحوا.');
  String get replaceContinue => _t('Build new meals', 'اعمل وجبات جديدة');
  String get replaceKeep => _t('Keep my meals', 'سيب وجباتي');

  /// Grams the way the Player typed them: no ".0", one decimal otherwise.
  static String grams(double value) {
    final double rounded = (value * 10).roundToDouble() / 10;
    return rounded == rounded.roundToDouble()
        ? rounded.round().toString()
        : rounded.toStringAsFixed(1);
  }

  static String number(num value) => value.round().toString().replaceAllMapped(
      RegExp(r'(\d)(?=(\d{3})+$)'), (Match match) => '${match[1]},');

  /// Typed grams, with Arabic digits accepted; null when it is not a number.
  static double? parseGrams(String text) {
    const String arabic = '٠١٢٣٤٥٦٧٨٩';
    final String plain = text.trim().split('').map((String character) {
      final int digit = arabic.indexOf(character);
      if (digit >= 0) return '$digit';
      return character == '٫' || character == ',' ? '.' : character;
    }).join();
    final double? value = double.tryParse(plain);
    return value != null && value.isFinite ? value : null;
  }
}
