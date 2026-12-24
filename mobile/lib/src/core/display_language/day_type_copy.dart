import 'profile_copy.dart';

/// Bilingual copy for the Nutrition day-type switch, comparison sheet and
/// training-days sheet (#1155).
class DayTypeCopy {
  const DayTypeCopy(this.language);

  final String language;
  bool get arabic => language == 'ar';

  /// Saturday-first ISO weekday order (Sat=6, Sun=7, Mon=1..Fri=5).
  static const List<int> saturdayFirstWeekdays = <int>[6, 7, 1, 2, 3, 4, 5];

  String get todayLabel => arabic ? 'النهارده' : 'Today';
  String get trainingDay => arabic ? 'يوم تدريب' : 'Training day';
  String get restDay => arabic ? 'يوم راحة' : 'Rest day';

  String get trainingLine => arabic
      ? 'كارب أكتر قبل التمرين وبعده، وكوبايتين ماية زيادة.'
      : 'More carbs before and after your workout, and 2 more glasses of water.';

  String get restLine => arabic
      ? 'الكارب متوزع بالتساوي على الوجبات، والماية أقل كوبايتين.'
      : 'Carbs spread evenly over your meals, and 2 fewer glasses of water.';

  String get whatIsTheDifference => arabic ? 'إيه الفرق؟' : 'What is the difference?';

  String changedNote({required bool isTrainingDay, required bool isCoachPlan}) {
    if (isCoachPlan) {
      if (isTrainingDay) {
        return arabic
            ? 'يوم تدريب، النهارده بس. الوجبات والأهداف بقت اللي الكوتش حددها ليوم التدريب. جدول التمرين والستريك زي ما هم.'
            : 'Training day, for today only. Meals and targets are now the ones your Coach set for training days. Training schedule and streak stay as they are.';
      }
      return arabic
          ? 'يوم راحة، النهارده بس. الوجبات والأهداف بقت اللي الكوتش حددها ليوم الراحة. جدول التمرين والستريك زي ما هم.'
          : 'Rest day, for today only. Meals and targets are now the ones your Coach set for rest days. Training schedule and streak stay as they are.';
    }
    if (isTrainingDay) {
      return arabic
          ? 'يوم تدريب، النهارده بس. السعرات والبروتين والكارب والدهون زي ما هم. جدول التمرين والستريك زي ما هم.'
          : "Training day, for today only. Calories, protein, carbs and fat stay the same. Training schedule and streak don't change.";
    }
    return arabic
        ? 'يوم راحة، النهارده بس. السعرات والبروتين والكارب والدهون زي ما هم. جدول التمرين والستريك زي ما هم.'
        : "Rest day, for today only. Calories, protein, carbs and fat stay the same. Training schedule and streak don't change.";
  }

  String get undo => arabic ? 'رجّع' : 'Undo';

  String get noDaysNote => arabic
      ? 'كل يوم محسوب يوم راحة لأنك لسه ما حددتش أيام تمرينك.'
      : 'Every day counts as a rest day because you have not set your training days.';

  String get setMyTrainingDays => arabic ? 'حدد أيام تمريني' : 'Set my training days';

  String get comparisonTitle =>
      arabic ? 'يوم التدريب ويوم الراحة' : 'Training day and rest day';

  String get comparisonLead => arabic
      ? 'إجمالي اليوم ثابت. اللي بيتغير هو توزيع الكارب والدهون، والماية.'
      : 'Your day total is the same. Only how carbs and fat are spread, and the water, change.';

  String get calories => arabic ? 'السعرات' : 'Calories';
  String get protein => arabic ? 'البروتين' : 'Protein';
  String get carbs => arabic ? 'الكارب' : 'Carbs';
  String get fat => arabic ? 'الدهون' : 'Fat';
  String get water => arabic ? 'الماية' : 'Water';

  String slotCarbsRow(String slotName) =>
      arabic ? 'كارب $slotName' : '$slotName carbs';

  String formatNumber(num value) {
    final String digits = value.round().toString();
    final StringBuffer out = StringBuffer();
    for (int i = 0; i < digits.length; i++) {
      if (i > 0 && (digits.length - i) % 3 == 0 && digits[i - 1] != '-') {
        out.write(',');
      }
      out.write(digits[i]);
    }
    return out.toString();
  }

  String gramsValue(num value) =>
      '${formatNumber(value)} ${arabic ? 'جم' : 'g'}';

  String waterGlasses(int count) {
    if (arabic) {
      final String unit = (count >= 3 && count <= 10) ? 'كوبايات' : 'كوباية';
      return '$count $unit';
    }
    return count == 1 ? '1 glass' : '$count glasses';
  }

  String? timeSentence(String? trainingTime, List<String> boostedMealNames) {
    if (trainingTime == null || boostedMealNames.isEmpty) return null;
    if (arabic) {
      final String? timeAr = switch (trainingTime) {
        'morning' => 'الصبح',
        'afternoon' => 'الضهر',
        'evening' => 'بالليل',
        _ => null,
      };
      if (timeAr == null) return null;
      final String joined = _joinMealsAr(boostedMealNames);
      return 'إنت بتتمرن $timeAr، فالكارب بيزيد والدهون بتقل في $joined.';
    }
    final String? timeEn = switch (trainingTime) {
      'morning' => 'in the morning',
      'afternoon' => 'in the afternoon',
      'evening' => 'in the evening',
      _ => null,
    };
    if (timeEn == null) return null;
    final List<String> lowered = boostedMealNames
        .map((String name) => name.toLowerCase())
        .toList();
    final String joined = _joinMealsEn(lowered);
    final String verb = lowered.length == 1 ? 'gets' : 'get';
    return 'You train $timeEn, so $joined $verb more carbs and less fat.';
  }

  String _joinMealsEn(List<String> names) {
    if (names.length == 1) return names.single;
    if (names.length == 2) return '${names[0]} and ${names[1]}';
    return '${names.sublist(0, names.length - 1).join(', ')} and ${names.last}';
  }

  String _joinMealsAr(List<String> names) {
    if (names.length == 1) return names.single;
    if (names.length == 2) return '${names[0]} و${names[1]}';
    return '${names.sublist(0, names.length - 1).join('، ')} و${names.last}';
  }

  String daysSentence(List<int> trainingDays) {
    final ProfileCopy profile = ProfileCopy(language);
    final List<String> ordered = <String>[
      for (final int day in saturdayFirstWeekdays)
        if (trainingDays.contains(day)) profile.weekday(day),
    ];
    if (arabic) {
      return 'بيتحدد لوحده من أيام تمرينك: ${ordered.join('، ')}.';
    }
    return 'Set automatically from your training days: ${ordered.join(', ')}.';
  }

  String get changeMyTrainingDays =>
      arabic ? 'غيّر أيام تمريني' : 'Change my training days';

  String get sheetTitle =>
      arabic ? 'بتتمرن أيام إيه؟' : 'Which days do you train?';

  String get sheetLead => arabic
      ? 'من غيرها MAYOS بيحسب كل يوم يوم راحة، فوجباتك مش بتزود الكارب حوالين التمرين.'
      : 'Without them, MAYOS treats every day as a rest day, so your meals never add carbs around your workout.';

  String get sheetFoot => arabic
      ? 'الأيام دي بتتحسب كمان في الستريك والتذكيرات. تقدر تغيرها في أي وقت من البروفايل.'
      : 'These days also count for your streak and reminders. Change them any time in Profile.';

  String saveDays(int count) {
    if (arabic) {
      if (count <= 0) return 'احفظ';
      if (count == 1) return 'احفظ يوم واحد';
      if (count == 2) return 'احفظ يومين';
      return 'احفظ $count أيام';
    }
    if (count <= 0) return 'Save';
    if (count == 1) return 'Save 1 day';
    return 'Save $count days';
  }

  String get later => arabic ? 'بعدين' : 'Later';
  String get close => arabic ? 'إغلاق' : 'Close';
  String get retry => arabic ? 'إعادة المحاولة' : 'Retry';
}
