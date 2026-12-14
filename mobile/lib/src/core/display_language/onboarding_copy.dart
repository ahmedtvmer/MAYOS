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
            ? 'عايز تمرينك يركّز على إيه؟'
            : 'Which specialization should shape your training?',
        'proportions' => isArabic
            ? 'أنهي وصف شبه جسمك؟'
            : 'Which best describes your body proportions?',
        'age' => isArabic ? 'عندك كام سنة؟' : 'How old are you?',
        'height_cm' => isArabic ? 'طولك كام؟' : 'How tall are you?',
        'weight_kg' => isArabic ? 'وزنك كام؟' : 'What do you weigh?',
        'target_weight_kg' =>
          isArabic ? 'عندك وزن عايز توصله؟' : 'Do you have a target weight?',
        'training_age_years' =>
          isArabic ? 'بقالك قد إيه بتتمرن؟' : 'How long have you been training?',
        'current_goal' => isArabic
            ? 'هدفك إيه دلوقتي؟'
            : "What's your main goal right now?",
        'long_term_goal' => isArabic
            ? 'هدفك إيه على المدى الطويل؟'
            : 'Where do you want to be long term?',
        'weekly_frequency' => isArabic
            ? 'تقدر تتمرن كام يوم في الأسبوع؟'
            : 'How many days a week can you train?',
        'equipment_access' =>
          isArabic ? 'بتتمرن فين؟' : 'What can you train with?',
        'injuries_or_limitations' => isArabic
            ? 'في إصابة أو حاجة لازم ناخد بالنا منها؟'
            : 'Anything to work around?',
        'stress_and_sleep' =>
          isArabic ? 'الريكفري عندك عامل إزاي؟' : "How's your recovery?",
        'rep_preference' => isArabic
            ? 'بتحب العدّات تكون عاملة إزاي؟'
            : 'What rep range do you prefer?',
        'weak_points' => isArabic
            ? 'أنهي عضلتين عايز تركّز عليهم؟'
            : 'Which Weak points do you want to focus on?',
        'birthday' => isArabic ? 'عيد ميلادك إمتى؟' : 'When is your birthday?',
        'training_experience' =>
          isArabic ? 'بقالك قد إيه بتتمرن؟' : 'How long have you been training?',
        'session_minutes' => isArabic
            ? 'بتقعد في الجيم قد إيه كل مرة؟'
            : 'How long is each gym session?',
        'injury_areas' => isArabic
            ? 'عندك إصابة أو وجع؟'
            : 'Do you have an injury or pain?',
        'stress_level' =>
          isArabic ? 'التوتر عندك عامل إزاي الفترة دي؟' : 'How stressed are you lately?',
        'sleep_hours' => isArabic
            ? 'بتنام كام ساعة بالليل؟'
            : 'How many hours do you sleep a night?',
        'skipped_exercises' => isArabic
            ? 'في تمارين مش عايز تعملها؟'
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
          isArabic ? 'جيم' : 'Commercial gym',
        ('equipment_access', 'Home gym') =>
          isArabic ? 'أدوات في البيت' : 'Home gym',
        ('equipment_access', 'Bodyweight only') =>
          isArabic ? 'وزن الجسم بس' : 'Bodyweight only',
        ('rep_preference', 'low') => isArabic ? 'قليل' : 'Low',
        ('rep_preference', 'high') => isArabic ? 'عالي' : 'High',
        ('current_goal', 'lose_fat') => isArabic ? 'خسارة دهون' : 'Lose fat',
        ('current_goal', 'build_muscle') =>
          isArabic ? 'بناء عضل' : 'Build muscle',
        ('current_goal', 'stay_fit') =>
          isArabic ? 'لياقة وصحة' : 'Stay fit and healthy',
        ('training_experience', 'under_2') =>
          isArabic ? 'أقل من سنتين' : 'Under 2 years',
        ('training_experience', '2_to_5') =>
          isArabic ? 'من سنتين لـ 5 سنين' : '2 to 5 years',
        ('training_experience', '5_plus') =>
          isArabic ? '5 سنين أو أكتر' : '5 years or more',
        ('session_minutes', '30') => isArabic ? '30 دقيقة' : '30 minutes',
        ('session_minutes', '45') => isArabic ? '45 دقيقة' : '45 minutes',
        ('session_minutes', '60') => isArabic ? '60 دقيقة' : '60 minutes',
        ('session_minutes', '75_plus') =>
          isArabic ? '75 دقيقة أو أكتر' : '75 minutes or more',
        ('stress_level', 'low') => isArabic ? 'قليل' : 'Low',
        ('stress_level', 'moderate') => isArabic ? 'متوسط' : 'Moderate',
        ('stress_level', 'high') => isArabic ? 'عالي' : 'High',
        ('sleep_hours', 'under_6') =>
          isArabic ? 'أقل من 6 ساعات' : 'Under 6 hours',
        ('sleep_hours', '6_to_7') =>
          isArabic ? 'من 6 لـ 7 ساعات' : '6 to 7 hours',
        ('sleep_hours', '8_plus') =>
          isArabic ? '8 ساعات أو أكتر' : '8 hours or more',
        ('injury_areas', 'none') => isArabic ? 'لأ' : 'No',
        ('injury_areas', 'back') => isArabic ? 'الضهر' : 'Back',
        ('injury_areas', 'knee') => isArabic ? 'الركبة' : 'Knee',
        ('injury_areas', 'shoulder') => isArabic ? 'الكتف' : 'Shoulder',
        ('injury_areas', 'hip') => isArabic ? 'الورك' : 'Hip',
        ('injury_areas', 'wrist_or_elbow') =>
          isArabic ? 'الرسغ أو الكوع' : 'Wrist or elbow',
        ('injury_areas', 'neck') => isArabic ? 'الرقبة' : 'Neck',
        ('injury_areas', 'other') => isArabic ? 'مكان تاني' : 'Other',
        _ => null,
      };

  String get injuryYes => isArabic ? 'آه' : 'Yes';
  String get searchExercises =>
      isArabic ? 'دوّر على تمرين' : 'Search exercises';
  String get noSkippedExercises => isArabic ? 'ولا حاجة' : 'None';
  String get injuryAreasLead =>
      isArabic ? 'فين؟ اختار كل اللي عندك.' : 'Where? Pick all that apply.';
  String get pickBirthday =>
      isArabic ? 'اختار تاريخ ميلادك' : 'Pick your birthday';
  String get changeBirthday => isArabic ? 'غيّر' : 'Change';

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
  String get noWeakPoints => isArabic ? 'مفيش' : 'None';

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
          isArabic ? 'مدة التمرينة' : 'Minutes per session',
        'injury_areas' => isArabic ? 'الإصابات' : 'Injuries',
        'stress_level' => isArabic ? 'التوتر' : 'Stress',
        'sleep_hours' => isArabic ? 'النوم' : 'Sleep',
        'skipped_exercises' => isArabic ? 'تمارين مش عايزها' : 'Exercises to skip',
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

  String get notAnswered => isArabic ? 'مفيش إجابة' : 'Not answered';
}
