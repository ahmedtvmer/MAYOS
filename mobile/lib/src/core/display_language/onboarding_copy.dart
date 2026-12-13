import 'arabic_count.dart';

/// Hand-written labels for app-owned onboarding questions and choices.
/// Intake explanations, hints, examples, and option descriptions come from the
/// server and are rendered without modification.
class OnboardingCopy {
  const OnboardingCopy(this.languageCode);
  final String languageCode;
  bool get isArabic => languageCode == 'ar';

  String question(String field, {String? serverLabel}) => switch (field) {
        'gender' => isArabic
            ? 'أي تخصص تريد أن يوجّه تدريبك؟'
            : 'Which specialization should shape your training?',
        'proportions' => isArabic
            ? 'أي وصف يناسب نسب جسمك؟'
            : 'Which best describes your body proportions?',
        'age' => isArabic ? 'كم عمرك؟' : 'How old are you?',
        'height_cm' => isArabic ? 'ما طولك؟' : 'How tall are you?',
        'weight_kg' => isArabic ? 'ما وزنك؟' : 'What do you weigh?',
        'target_weight_kg' =>
          isArabic ? 'هل لديك وزن مستهدف؟' : 'Do you have a target weight?',
        'training_age_years' =>
          isArabic ? 'منذ متى وأنت تتدرب؟' : 'How long have you been training?',
        'current_goal' => isArabic
            ? 'ما هدفك الأساسي الآن؟'
            : "What's your main goal right now?",
        'long_term_goal' => isArabic
            ? 'ما هدفك على المدى الطويل؟'
            : 'Where do you want to be long term?',
        'weekly_frequency' => isArabic
            ? 'كم يومًا في الأسبوع يمكنك التدريب؟'
            : 'How many days a week can you train?',
        'equipment_access' =>
          isArabic ? 'ما المعدات المتاحة لك؟' : 'What can you train with?',
        'injuries_or_limitations' => isArabic
            ? 'هل هناك إصابة أو أمر يجب مراعاته؟'
            : 'Anything to work around?',
        'stress_and_sleep' =>
          isArabic ? 'كيف هو تعافيك؟' : "How's your recovery?",
        'rep_preference' => isArabic
            ? 'ما نطاق التكرارات الذي تفضله؟'
            : 'What rep range do you prefer?',
        'weak_points' => isArabic
            ? 'ما نقطتا الضعف اللتان تريد التركيز عليهما؟'
            : 'Which Weak points do you want to focus on?',
        'birthday' => isArabic ? 'متى عيد ميلادك؟' : 'When is your birthday?',
        'training_experience' =>
          isArabic ? 'منذ متى وأنت تتدرب؟' : 'How long have you been training?',
        'session_minutes' => isArabic
            ? 'كم دقيقة تقضيها في الجيم في كل مرة؟'
            : 'How long is each gym session?',
        'injury_areas' => isArabic
            ? 'هل عندك إصابة أو ألم؟'
            : 'Do you have an injury or pain?',
        'stress_level' =>
          isArabic ? 'ما مستوى التوتر لديك؟' : 'How stressed are you lately?',
        'sleep_hours' => isArabic
            ? 'كم ساعة تنام في الليلة؟'
            : 'How many hours do you sleep a night?',
        'skipped_exercises' => isArabic
            ? 'هل هناك تمارين تفضّل ألا تؤديها؟'
            : "Any exercises you'd rather skip?",
        _ => serverLabel ?? (isArabic ? 'السؤال' : 'Question'),
      };

  /// Localized copy for the enumerated onboarding choices owned by the app.
  /// Returns null for API-provided choices so the widget can render its server
  /// label directly without routing arbitrary text through this catalog.
  String? option(String field, String value) => switch ((field, value)) {
        ('gender', 'male') => isArabic ? 'ذكر' : 'Male',
        ('gender', 'female') => isArabic ? 'أنثى' : 'Female',
        ('proportions', 'long_legs') =>
          isArabic ? 'الساقان أطول من الجذع' : 'Legs longer than torso',
        ('proportions', 'long_torso') =>
          isArabic ? 'الجذع أطول من الساقين' : 'Torso longer than legs',
        ('proportions', 'balanced') ||
        ('rep_preference', 'balanced') =>
          isArabic ? 'متوازن' : 'Balanced',
        ('equipment_access', 'Commercial gym') =>
          isArabic ? 'صالة رياضية تجارية' : 'Commercial gym',
        ('equipment_access', 'Home gym') =>
          isArabic ? 'معدات منزلية' : 'Home gym',
        ('equipment_access', 'Bodyweight only') =>
          isArabic ? 'وزن الجسم فقط' : 'Bodyweight only',
        ('rep_preference', 'low') => isArabic ? 'منخفض' : 'Low',
        ('rep_preference', 'high') => isArabic ? 'مرتفع' : 'High',
        ('current_goal', 'lose_fat') => isArabic ? 'خسارة الدهون' : 'Lose fat',
        ('current_goal', 'build_muscle') =>
          isArabic ? 'بناء العضلات' : 'Build muscle',
        ('current_goal', 'stay_fit') =>
          isArabic ? 'لياقة وصحة' : 'Stay fit and healthy',
        ('training_experience', 'under_2') =>
          isArabic ? 'أقل من سنتين' : 'Under 2 years',
        ('training_experience', '2_to_5') =>
          isArabic ? 'من سنتين إلى 5 سنوات' : '2 to 5 years',
        ('training_experience', '5_plus') =>
          isArabic ? '5 سنوات أو أكثر' : '5 years or more',
        ('session_minutes', '30') => isArabic ? '30 دقيقة' : '30 minutes',
        ('session_minutes', '45') => isArabic ? '45 دقيقة' : '45 minutes',
        ('session_minutes', '60') => isArabic ? '60 دقيقة' : '60 minutes',
        ('session_minutes', '75_plus') =>
          isArabic ? '75 دقيقة أو أكثر' : '75 minutes or more',
        ('stress_level', 'low') => isArabic ? 'منخفض' : 'Low',
        ('stress_level', 'moderate') => isArabic ? 'متوسط' : 'Moderate',
        ('stress_level', 'high') => isArabic ? 'مرتفع' : 'High',
        ('sleep_hours', 'under_6') =>
          isArabic ? 'أقل من 6 ساعات' : 'Under 6 hours',
        ('sleep_hours', '6_to_7') =>
          isArabic ? 'من 6 إلى 7 ساعات' : '6 to 7 hours',
        ('sleep_hours', '8_plus') =>
          isArabic ? '8 ساعات أو أكثر' : '8 hours or more',
        ('injury_areas', 'none') => isArabic ? 'لا' : 'No',
        ('injury_areas', 'back') => isArabic ? 'الظهر' : 'Back',
        ('injury_areas', 'knee') => isArabic ? 'الركبة' : 'Knee',
        ('injury_areas', 'shoulder') => isArabic ? 'الكتف' : 'Shoulder',
        ('injury_areas', 'hip') => isArabic ? 'الورك' : 'Hip',
        ('injury_areas', 'wrist_or_elbow') =>
          isArabic ? 'الرسغ أو الكوع' : 'Wrist or elbow',
        ('injury_areas', 'neck') => isArabic ? 'الرقبة' : 'Neck',
        ('injury_areas', 'other') => isArabic ? 'مكان آخر' : 'Other',
        _ => null,
      };

  String get injuryYes => isArabic ? 'نعم' : 'Yes';
  String get searchExercises =>
      isArabic ? 'ابحث عن تمرين' : 'Search exercises';
  String get noSkippedExercises => isArabic ? 'لا شيء' : 'None';
  String get injuryAreasLead =>
      isArabic ? 'أين؟ اختر كل ما ينطبق.' : 'Where? Pick all that apply.';
  String get pickBirthday =>
      isArabic ? 'اختر تاريخ ميلادك' : 'Pick your birthday';
  String get changeBirthday => isArabic ? 'تغيير' : 'Change';

  /// A birthday as the Player reads it: day, month name and year.
  String birthdayValue(DateTime date) {
    const List<String> en = <String>[
      'January', 'February', 'March', 'April', 'May', 'June', 'July',
      'August', 'September', 'October', 'November', 'December',
    ];
    const List<String> ar = <String>[
      'يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو',
      'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر',
    ];
    final String month = (isArabic ? ar : en)[date.month - 1];
    return isArabic
        ? '\u2066${date.day}\u2069 $month \u2066${date.year}\u2069'
        : '${date.day} $month ${date.year}';
  }

  String get unknownOption => isArabic ? 'خيار' : 'Option';
  String get noWeakPoints => isArabic ? 'لا توجد نقاط ضعف' : 'None';

  String reviewLabel(String field, {String? serverLabel}) => switch (field) {
        'gender' => isArabic ? 'التخصص' : 'Specialization',
        'proportions' => isArabic ? 'نسب الجسم' : 'Proportions',
        'age' => isArabic ? 'العمر' : 'Age',
        'height_cm' => isArabic ? 'الطول' : 'Height',
        'weight_kg' => isArabic ? 'الوزن' : 'Weight',
        'target_weight_kg' => isArabic ? 'الوزن المستهدف' : 'Target weight',
        'training_age_years' => isArabic ? 'سنوات التدريب' : 'Training age',
        'current_goal' => isArabic ? 'الهدف الحالي' : 'Current goal',
        'long_term_goal' => isArabic ? 'الهدف طويل المدى' : 'Long-term goal',
        'weekly_frequency' =>
          isArabic ? 'عدد أيام التدريب أسبوعيًا' : 'Weekly frequency',
        'equipment_access' => isArabic ? 'المعدات' : 'Equipment',
        'injuries_or_limitations' =>
          isArabic ? 'الإصابات أو القيود' : 'Injuries or limitations',
        'stress_and_sleep' => isArabic ? 'التوتر والنوم' : 'Stress and sleep',
        'rep_preference' => isArabic ? 'تفضيل التكرارات' : 'Rep preference',
        'weak_points' => isArabic ? 'نقاط الضعف' : 'Weak points',
        'birthday' => isArabic ? 'عيد الميلاد' : 'Birthday',
        'training_experience' => isArabic ? 'مدة التدريب' : 'Training experience',
        'session_minutes' =>
          isArabic ? 'مدة الحصة' : 'Minutes per session',
        'injury_areas' => isArabic ? 'الإصابات' : 'Injuries',
        'stress_level' => isArabic ? 'التوتر' : 'Stress',
        'sleep_hours' => isArabic ? 'النوم' : 'Sleep',
        'skipped_exercises' => isArabic ? 'تمارين تتجنبها' : 'Exercises to skip',
        _ => serverLabel ?? (isArabic ? 'السؤال' : 'Question'),
      };

  String? unitFor(String fieldName) => switch (fieldName) {
        'height_cm' => 'cm',
        'weight_kg' => 'kg',
        'target_weight_kg' => 'kg',
        'age' || 'training_age_years' => isArabic ? 'سنوات' : 'years',
        _ => null,
      };

  String measurementValue(String number, String unit) =>
      isArabic ? '\u2066$number $unit\u2069' : '$number $unit';

  String measurementUnit(String unit) => isArabic && _isLatinUnit(unit)
      ? '\u2066$unit\u2069'
      : unit;

  String measurementRange(String range, String? unit) {
    if (!isArabic) return unit == null ? range : '$range $unit';
    if (unit == null) return '\u2066$range\u2069';
    if (_isLatinUnit(unit)) return '\u2066$range $unit\u2069';
    return '\u2066$range\u2069 $unit';
  }

  String yearsValue(String number) {
    final num? numericValue = num.tryParse(number);
    if (!isArabic || numericValue == null) return '$number ${unitFor('age')}';
    if (numericValue == numericValue.roundToDouble()) {
      return arabicCountPhrase(
        numericValue.round(),
        ArabicCountNoun.year,
      );
    }
    return '$number سنة';
  }

  String frequencyAnswer(int days) => isArabic
      ? '${arabicCountPhrase(days, ArabicCountNoun.day)} في الأسبوع'
      : '$days ${days == 1 ? 'day' : 'days'}/week';

  String numericRangeHint(int minimum, int maximum) => isArabic
      ? '${_ltr('$minimum')} إلى ${_ltr('$maximum')}'
      : '$minimum to $maximum';

  bool _isLatinUnit(String unit) => unit == 'kg' || unit == 'cm';

  String _ltr(String value) => '\u2066$value\u2069';

  String get notAnswered => isArabic ? 'لم تتم الإجابة' : 'Not answered';
}
