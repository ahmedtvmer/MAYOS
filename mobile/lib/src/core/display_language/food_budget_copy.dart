/// English and Egyptian Arabic copy for the weekly food budget (#1192).
class FoodBudgetCopy {
  const FoodBudgetCopy(this.language);

  final String language;
  bool get isArabic => language == 'ar';

  String get title => isArabic ? 'ميزانية الأكل' : 'Food budget';
  String get lowBudget => isArabic ? 'ميزانية قليلة' : 'Low budget';
  String get yourBudget => isArabic ? 'ميزانيتك' : 'Your budget';
  String get notSet => isArabic ? 'لسه متحددتش' : 'Not set';
  String get planCost => isArabic ? 'تكلفة خطتك' : 'Your plan costs';
  String get lowestFullRule => isArabic
      ? 'أقل تكلفة ببروتين حيواني في كل وجبة'
      : 'Lowest cost with animal protein in every meal';
  String get lowestLowBudget => isArabic
      ? 'أقل تكلفة مع «ميزانية قليلة»'
      : 'Lowest cost with Low budget';
  String get offNote => isArabic
      ? 'خطتك بتفضل على قد ميزانيتك، والبروتين الحيواني في كل وجبة أساسية. لو ميزانيتك مش كفاية لكده، شغّلها: البروتين الحيواني يفضل في وجبة واحدة على الأقل كل يوم.'
      : 'Your plan stays within your budget, with animal protein in every main meal. If your budget is not enough for that, turn this on: animal protein stays in at least one meal a day.';
  String get oneMealNote => isArabic
      ? 'البروتين الحيواني في وجبة واحدة على الأقل كل يوم، وأكتر على قد ما ميزانيتك تسمح. اقفلها عشان يرجع في كل وجبة أساسية.'
      : 'Animal protein in at least one meal a day, and in more when your budget allows. Turn it off to bring it back to every main meal.';
  String get fullRuleNote => isArabic
      ? 'أرخص خطة ببروتين حيواني في كل وجبة أساسية.'
      : 'The cheapest plan with animal protein in every main meal.';
  String get withinBudgetNote => isArabic
      ? 'خطة على قد ميزانيتك، ببروتين حيواني في كل وجبة أساسية.'
      : 'A plan that fits your budget, with animal protein in every main meal.';
  String get targetsStay => isArabic
      ? 'سعراتك وهدف البروتين مش بيتغيّروا. لما الخطة تتبني من جديد، التبديلات اللي تعدّي ميزانيتك بتتشال.'
      : 'Your calories and protein target stay the same. When your plan is rebuilt, food swaps that would pass your budget are taken out.';
  String get fullRuleOverBudget => isArabic
      ? 'ميزانيتك مش كفاية لبروتين حيواني في كل وجبة أساسية. دي أرخص خطة كده. شغّل «ميزانية قليلة» لو عايز أرخص.'
      : 'Your budget is not enough for animal protein in every main meal. This is the cheapest plan with it. Turn on Low budget to go lower.';
  String get ownChangesOverBudget => isArabic
      ? 'خطتك عدّت ميزانيتك بسبب تبديلاتك أو الكميات اللي حددتها. اطلب وجبات مختلفة من الشات عشان ترجع على قد الميزانية.'
      : 'Your own swaps or amounts take this plan over your budget. Ask for different meals in chat to bring it back.';
  String get cheapestReached => isArabic
      ? 'دي أرخص خطة قدرنا نوصلها من غير ما نقلل سعراتك أو البروتين.'
      : 'This is the cheapest plan we could reach without cutting your calories or protein.';
  String get proNote => isArabic
      ? 'خطة أرخص على قد ميزانيتك، بنفس سعراتك وهدف البروتين. متاحة في Lifter Pro.'
      : 'A cheaper plan that fits your budget, with the same calories and protein target. Part of Lifter Pro.';
  String get change => isArabic ? 'غيّر الميزانية' : 'Change budget';
  String get setBudget => isArabic ? 'حدد ميزانيتك' : 'Set your budget';
  String get building =>
      isArabic ? 'بنجهّز وجباتك…' : 'Building your meals…';
  String get unpriced => isArabic
      ? 'فيه أكل من غير سعر، فالتكلفة الحقيقية أعلى شوية.'
      : 'Some foods have no price, so the real cost is a bit higher.';
  String get stale => isArabic
      ? 'فيه أسعار ممكن تكون قديمة.'
      : 'Some prices may be out of date.';

  // --- The amount screen ---
  String get optionalStep => isArabic
      ? 'خطوة اختيارية. تقدر تغيّرها بعدين من صفحة التغذية.'
      : 'Optional. You can change it later in the Nutrition tab.';
  String get field =>
      isArabic ? 'ميزانية الأكل في الأسبوع' : 'Food budget per week';
  String get fieldHint => isArabic ? 'اكتب المبلغ' : 'Enter an amount';
  String get currency => isArabic ? 'جنيه' : 'EGP';
  String get calculating => isArabic ? 'بنحسبها…' : 'Calculating…';
  String get basedOn => isArabic
      ? 'محسوبة على أهدافك وعدد وجباتك.'
      : 'Based on your targets and number of meals.';
  String get invalidAmount => isArabic
      ? 'اكتب مبلغ من 50 لـ 20,000 جنيه.'
      : 'Enter an amount from 50 to 20,000 EGP.';
  String get saveAndContinue => isArabic ? 'احفظ وكمّل' : 'Save and continue';
  String get save => isArabic ? 'احفظ' : 'Save';
  String get saving => isArabic ? 'بنحفظ…' : 'Saving…';
  String get skip => isArabic ? 'تخطّي' : 'Skip';
  String get remove => isArabic ? 'شيل الميزانية' : 'Remove budget';

  String optionBelow(double lowest) => isArabic
      ? 'ميزانيتك أقل من كده؟ فيه اختيار اسمه «ميزانية قليلة»، بيبدأ من حوالي ${amount(lowest)}: بروتين حيواني في وجبة واحدة على الأقل كل يوم، بنفس سعراتك وهدف البروتين.'
      : 'Is your budget lower than that? The Low budget option starts at about ${amount(lowest)}: animal protein in at least one meal a day, with the same calories and protein target.';

  String budgetIsBelow(double gap) => isArabic
      ? 'ميزانيتك أقل بـ ${amount(gap)}. شغّل «ميزانية قليلة» من صفحة التغذية، وهنعمل لك خطة أرخص بنفس سعراتك وهدف البروتين.'
      : 'Your budget is ${amount(gap)} lower. Turn on Low budget in the Nutrition tab for a cheaper plan with the same calories and protein target.';

  String amount(double egp) {
    final String digits = egp.round().toString().replaceAllMapped(
        RegExp(r'(\d)(?=(\d{3})+$)'), (Match match) => '${match[1]},');
    return '$digits $currency';
  }

  String perWeek(double egp) =>
      isArabic ? '${amount(egp)} في الأسبوع' : '${amount(egp)} a week';

  /// The typed amount, in Western or Arabic digits; null when it is not one
  /// the server accepts.
  static double? parse(String input) {
    final String western = input
        .replaceAllMapped(RegExp('[٠-٩]'),
            (Match match) => '${match[0]!.codeUnitAt(0) - 0x0660}')
        .replaceAll(RegExp(r'[,٬\s]'), '');
    final int? value = int.tryParse(western);
    return value == null || value < 50 || value > 20000
        ? null
        : value.toDouble();
  }
}
