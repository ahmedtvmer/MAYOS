import '../models.dart';
import 'onboarding_copy.dart';

/// The level exam's question names, in the order they are asked (#1289).
const String levelTrainingTime = 'level_training_time';
const String levelTrainingNow = 'level_training_now';
const String levelProgress = 'level_progress';
const String levelLifts = 'level_lifts';
const List<String> levelQuestions = <String>[
  levelTrainingTime,
  levelTrainingNow,
  levelProgress,
  levelLifts,
];
const Map<String, List<String>> levelChoices = <String, List<String>>{
  levelTrainingTime: <String>['under_2_years', '2_to_3_years', '3_plus_years'],
  levelTrainingNow: <String>[
    'yes',
    'stopped_under_3_months',
    'stopped_over_3_months',
  ],
  levelProgress: <String>['most_weeks', 'most_months', 'rarely'],
};
const List<String> levelLiftNames = <String>['bench_press', 'squat', 'deadlift'];

/// Words for the level exam, its result and the level cards (#1289). The
/// server sends codes only.
class LevelCopy {
  const LevelCopy(this.languageCode);

  final String languageCode;
  bool get isArabic => languageCode == 'ar';

  String _t(String en, String ar) => isArabic ? ar : en;

  // -- questions ------------------------------------------------------------

  String question(String name, {bool bodyweightOnly = false}) => switch (name) {
        levelTrainingTime => _t('How long have you trained regularly?',
            'بقالك قد إيه بتتمرن بانتظام؟'),
        levelTrainingNow => _t('Are you training now?', 'بتتمرن دلوقتي؟'),
        levelProgress => bodyweightOnly
            ? _t('How often do you get stronger?', 'بتقوى كل قد إيه؟')
            : _t('How often do your weights go up?', 'أوزانك بتزيد كل قد إيه؟'),
        _ => _t('Your recent lifts', 'أوزانك في الفترة الأخيرة'),
      };

  String? help(String name, {bool bodyweightOnly = false}) => switch (name) {
        levelTrainingTime => _t(
            'Count the time you trained most weeks. Leave out long breaks.',
            'احسب الوقت اللي كنت بتتمرن فيه معظم الأسابيع، من غير فترات الانقطاع الطويلة.'),
        levelProgress => bodyweightOnly
            ? _t(
                'Count more reps or a harder version of an exercise, over your last 3 months of training.',
                'احسب العدّات الزيادة أو النسخة الأصعب من التمرين، في آخر 3 شهور اتمرنتهم.')
            : _t(
                'Think of your main exercises over your last 3 months of training.',
                'فكّر في تمارينك الأساسية في آخر 3 شهور اتمرنتهم.'),
        levelLifts => _t(
            'One hard set per lift from the last 3 months: 1 to 10 reps with good form. Skip any lift that hurts.',
            'مجموعة تقيلة واحدة لكل تمرين من آخر 3 شهور: من 1 لـ 10 عدّات بأداء سليم. سيب أي تمرين بيوجعك.'),
        _ => null,
      };

  String option(String value) => switch (value) {
        'under_2_years' => _t('Under 2 years', 'أقل من سنتين'),
        '2_to_3_years' => _t('2 to 3 years', 'من سنتين لـ 3 سنين'),
        '3_plus_years' => _t('3 years or more', '3 سنين أو أكتر'),
        'yes' => _t('Yes', 'أيوه'),
        'stopped_under_3_months' =>
          _t('Stopped under 3 months ago', 'لأ، وقفت من أقل من 3 شهور'),
        'stopped_over_3_months' =>
          _t('Stopped over 3 months ago', 'لأ، وقفت من أكتر من 3 شهور'),
        'most_weeks' => _t('Most weeks', 'معظم الأسابيع'),
        'most_months' => _t('Most months', 'معظم الشهور'),
        'rarely' => _t('Rarely', 'نادرًا'),
        _ => value,
      };

  /// The easier start changes only a Program the Player controls.
  String? optionSubtitle(String value, {bool playerControlsProgram = true}) =>
      value == 'stopped_over_3_months' && playerControlsProgram
          ? _t('We start you with an easier block.', 'هنبدأ معاك بفترة أسهل.')
          : null;

  // -- lifts ----------------------------------------------------------------

  String liftName(String lift) => switch (lift) {
        'bench_press' => _t('Barbell bench press', 'بنش بريس بالبار'),
        'squat' => _t('Barbell squat', 'سكوات بالبار'),
        _ => _t('Barbell deadlift', 'ديدليفت بالبار'),
      };

  String unit(String unit) =>
      unit == 'lb' ? _t('lb', 'رطل') : _t('kg', 'كجم');
  String get repsUnit => _t('reps', 'عدّات');
  String weightLabel(String lift) =>
      _t('${liftName(lift)}, weight', '${liftName(lift)}، الوزن');
  String repsLabel(String lift) =>
      _t('${liftName(lift)}, reps', '${liftName(lift)}، العدّات');
  String get twoLiftsNote => _t('We need two lifts or more to check your level.',
      'محتاجين تمرينين على الأقل عشان نراجع مستواك.');
  String unlikelyLift(String weight, String unitCode, int reps) => _t(
      '$weight $unitCode for $reps ${reps == 1 ? 'rep' : 'reps'}. Is this right? '
          '${unitCode == 'kg' ? 'Check the number, or switch to lb.' : 'Check the number.'}',
      '$weight ${unit(unitCode)} لـ ${_arabicReps(reps)}. الرقم ده صح؟ '
          '${unitCode == 'kg' ? 'راجع الرقم أو غيّر الوحدة لرطل.' : 'راجع الرقم.'}');
  String get skipForNow => _t('Skip for now', 'تخطّي دلوقتي');
  String get fixNumber => _t('Fix the number', 'تعديل الرقم');
  String get numberIsRight => _t("It's right", 'الرقم صح');
  String get addMissingWeight =>
      _t('Add the weight too, or clear the reps.', 'ضيف الوزن كمان، أو امسح العدّات.');
  String get addMissingReps =>
      _t('Add the reps too, or clear the weight.', 'ضيف العدّات كمان، أو امسح الوزن.');
  String weightRange(String maximum, String unitCode) => _t(
      'Enter a weight above 0, up to $maximum $unitCode.',
      'اكتب وزن أكبر من 0 ولحد $maximum ${unit(unitCode)}.');
  String get repsRange =>
      _t('Enter 1 to 10 reps.', 'اكتب من 1 لـ 10 عدّات.');

  String _arabicReps(int reps) => switch (reps) {
        1 => 'عدّة واحدة',
        2 => 'عدّتين',
        _ => '$reps عدّات',
      };

  // -- result ---------------------------------------------------------------

  String get yourLevel => _t('Your level', 'مستواك');
  String get why => _t('Why', 'ليه؟');
  String level(String level) => switch (level) {
        'beginner' => _t('Beginner', 'مبتدئ'),
        'advanced' => _t('Advanced', 'متقدم'),
        _ => _t('Intermediate', 'متوسط'),
      };

  /// Why the Player has this level, from the reason code and their answers.
  String reason(
    LevelResult result,
    Map<String, Object?> answers, {
    bool bodyweightOnly = false,
    bool playerControlsProgram = true,
  }) {
    final bool threeYears = answers[levelTrainingTime] == '3_plus_years';
    return switch (result.reason) {
      'under_2_years' => _t(
          'You have trained regularly for under 2 years. You have fast progress ahead.',
          'بتتمرن بانتظام من أقل من سنتين. قدامك تقدّم سريع.'),
      'low_lifts' => _t(
          'Your ${_lifts(result.reasonLifts)} still have a lot of room to grow. You have fast progress ahead.',
          '${_lifts(result.reasonLifts)} عندك لسه قدامهم مساحة كبيرة للزيادة. قدامك تقدّم سريع.'),
      'most_weeks' => bodyweightOnly
          ? _t(
              'You still get stronger most weeks. This level is built for fast progress.',
              'لسه بتقوى معظم الأسابيع. المستوى ده معمول للتقدّم السريع.')
          : _t(
              'Your weights still go up most weeks. This level is built for fast progress.',
              'أوزانك لسه بتزيد معظم الأسابيع. المستوى ده معمول للتقدّم السريع.'),
      'strong_lifts' => _t(
          'You have trained regularly for 3 years or more, and your ${_lifts(result.reasonLifts)} are strong.',
          'بتتمرن بانتظام من 3 سنين أو أكتر، و${_lifts(result.reasonLifts)} عندك أقوياء.'),
      'back_after_break' => _back(threeYears, playerControlsProgram),
      'kept_after_break' => playerControlsProgram
          ? _t(
              'You keep your level after a break. We start you with an easier block.',
              'مستواك زي ما هو بعد فترة الانقطاع. هنبدأ معاك بفترة أسهل.')
          : _t('You keep your level after a break.',
              'مستواك زي ما هو بعد فترة الانقطاع.'),
      'kept_lifts_skipped' => _t(
          'You skipped the lifts, so your level stays the same.',
          'إنت تخطّيت الأوزان، فمستواك زي ما هو.'),
      'kept_level' => _t(
          "These answers don't lower your level, so it stays the same.",
          'إجاباتك دي مش بتقلّل مستواك، فمستواك زي ما هو.'),
      _ => _yearsAndProgress(
          threeYears, answers[levelProgress] == 'rarely', bodyweightOnly),
    };
  }

  String _back(bool threeYears, bool playerControlsProgram) {
    final String years = threeYears
        ? _t('You have trained regularly for 3 years or more.',
            'اتمرنت بانتظام 3 سنين أو أكتر.')
        : _t('You have trained regularly for 2 to 3 years.',
            'اتمرنت بانتظام من سنتين لـ 3 سنين.');
    if (!playerControlsProgram) return years;
    return '$years ${_t(
      'You are coming back from a break, so we start you with an easier block.',
      'إنت راجع بعد فترة انقطاع، فهنبدأ معاك بفترة أسهل.',
    )}';
  }

  String _yearsAndProgress(bool threeYears, bool rarely, bool bodyweightOnly) {
    final String years = threeYears
        ? _t('3 years or more', '3 سنين أو أكتر')
        : _t('2 to 3 years', 'سنتين لـ 3 سنين');
    final String progress = switch ((bodyweightOnly, rarely)) {
      (false, false) => _t('your weights go up most months', 'وأوزانك بتزيد معظم الشهور'),
      (false, true) => _t('your weights rarely go up', 'وأوزانك نادرًا ما بتزيد'),
      (true, false) => _t('you get stronger most months', 'وبتقوى معظم الشهور'),
      (true, true) => _t('you rarely get stronger', 'ونادرًا ما بتقوى'),
    };
    return _t('You have trained regularly for $years, and $progress.',
        'بتتمرن بانتظام من $years، $progress.');
  }

  /// "bench press, squat and deadlift", in the order they are asked.
  String _lifts(List<String> lifts) {
    final List<String> names = <String>[
      for (final String lift in lifts)
        switch (lift) {
          'bench_press' => _t('bench press', 'البنش بريس'),
          'squat' => _t('squat', 'السكوات'),
          _ => _t('deadlift', 'الديدليفت'),
        },
    ];
    if (isArabic) return names.join(' و');
    if (names.length < 2) return names.join();
    return '${names.sublist(0, names.length - 1).join(', ')} and ${names.last}';
  }

  String benefitsTitle(LevelResult result) => result.easierStart
      ? _t('Your first 4 weeks', 'أول 4 أسابيع')
      : _t('What you get', 'هتاخد إيه');

  List<String> benefits(LevelResult result) {
    final String bigLifts =
        _t('Big lifts first in every workout', 'التمارين الكبيرة في أول كل تمرينة');
    final String easier =
        _t('Stop 1 to 2 reps before your limit', 'توقف قبل آخرك بعدّة أو اتنين');
    final String harder = _t('Harder sets: stop 0 to 1 reps before your limit',
        'مجموعات أصعب: توقف قبل آخرك بعدّة أو توصل لآخرك');
    final String moreSets = _t('More sets when a muscle stops progressing',
        'مجموعات أكتر لما عضلة تقف عن التقدّم');
    if (result.easierStart) return <String>[bigLifts, easier];
    return switch (result.level) {
      'beginner' => <String>[bigLifts, easier, moreSets],
      'advanced' => <String>[
          harder,
          _t('The most room for extra weekly sets when a muscle stops progressing',
              'أكبر مساحة لزيادة مجموعات الأسبوع لما عضلة تقف عن التقدّم'),
        ],
      _ => <String>[harder, moreSets],
    };
  }

  String resultFooter(LevelResult result) {
    if (result.easierStart) {
      return _t(
          'After 4 weeks, we offer to rebuild your Program for your level. You decide.',
          'بعد 4 أسابيع هنعرض عليك نعيد إنشاء برنامجك على مستواك، والقرار ليك.');
    }
    if (result.reason == 'kept_lifts_skipped') {
      return _t('You can add your lifts any time in Profile.',
          'تقدر تضيف أوزانك في أي وقت من الملف الشخصي.');
    }
    if (result.level == 'advanced') {
      return _t('You can choose an easier level any time in Profile.',
          'تقدر تختار مستوى أسهل في أي وقت من الملف الشخصي.');
    }
    if (result.liftsCouldRaise) {
      return _t('Add your lifts in Profile to check if you are Advanced.',
          'ضيف أوزانك من الملف الشخصي عشان نشوف لو مستواك متقدم.');
    }
    return _t('You can check your level again any time in Profile.',
        'تقدر تراجع مستواك تاني في أي وقت من الملف الشخصي.');
  }

  /// Shown to a Player whose Coach controls the Program, where the screens
  /// would otherwise promise a Program change.
  String get coachControlsProgram => _t(
      "Your Coach controls your Program, so your level doesn't change it.",
      'الكوتش هو المتحكم في برنامجك، فمستواك مش بيغيّره.');

  // -- Profile --------------------------------------------------------------

  String get addLiftsLine => _t('Add your lifts to check if you are Advanced.',
      'ضيف أوزانك عشان نشوف لو مستواك متقدم.');
  String get checkYourLevel => _t('Check your level', 'راجع مستواك');
  String get chooseEasierLevel =>
      _t('Choose an easier level', 'اختار مستوى أسهل');
  String levelNow(String levelCode) => _t('Your level now: ${level(levelCode)}',
      'مستواك دلوقتي: ${level(levelCode)}');
  String easierLevelDetail(String levelCode) => levelCode == 'beginner'
      ? _t('Big lifts first. Stop 1 to 2 reps before your limit.',
          'التمارين الكبيرة الأول. توقف قبل آخرك بعدّة أو اتنين.')
      : _t('Same hard sets as now. Less room for extra weekly sets.',
          'نفس صعوبة المجموعات. مساحة أقل لزيادة مجموعات الأسبوع.');
  String get easierLevelRebuild => _t(
      'After you save, we offer to rebuild your Program. You decide.',
      'بعد الحفظ هنعرض عليك نعيد إنشاء برنامجك، والقرار ليك.');
  String get easierLevelMoveUp => _t(
      'To move up again later, use “Check your level” in Profile.',
      'لو حبيت ترجع لمستوى أعلى بعدين، استخدم «راجع مستواك» من الملف الشخصي.');
  String get saveLevel => _t('Save level', 'حفظ المستوى');
  String get cancel => _t('Cancel', 'إلغاء');

  // -- answers on cards and on the sign-up review ----------------------------

  String rowLabel(String name,
          {bool bodyweightOnly = false, bool coach = false}) =>
      switch (name) {
        levelTrainingTime => _t('Regular training', 'التمرين بانتظام'),
        levelTrainingNow =>
          _t('Training now', coach ? 'بيتمرن دلوقتي' : 'بتتمرن دلوقتي'),
        levelProgress => bodyweightOnly
            ? _t('You get stronger', 'بتقوى')
            : _t('Weights go up', 'زيادة الأوزان'),
        _ => _t('Recent lifts', 'الأوزان الأخيرة'),
      };

  String get liftsNotAdded => _t('Not added', 'لسه ما اتضافتش');
  String get liftSkipped => _t('Skipped', 'اتخطّى');

  /// "80 kg × 5" for one lift of a saved answer, or null when it was skipped.
  String? liftValue(Object? answer, String lift) {
    if (answer is! Map) return null;
    final Object? entries = answer['lifts'];
    final Object? entry = entries is Map ? entries[lift] : null;
    if (entry is! Map || entry['weight'] is! num || entry['reps'] is! num) {
      return null;
    }
    return '${liftNumber(entry['weight'] as num)} '
        '${unit('${answer['unit'] ?? 'kg'}')} × ${(entry['reps'] as num).round()}';
  }

  /// The lifts the Player gave, one per line, or "Not added".
  String liftsSummary(Object? answer) {
    final List<String> lines = <String>[
      for (final String lift in levelLiftNames)
        if (liftValue(answer, lift) case final String value)
          '${liftName(lift)} $value',
    ];
    return lines.isEmpty ? liftsNotAdded : lines.join('\n');
  }

  /// The rows on the Player's own level card.
  List<(String, String)> profileRows(PlayerLevel level,
          {bool bodyweightOnly = false}) =>
      <(String, String)>[
        if (level.answers.isEmpty) ..._yearsRow(level),
        if (level.answers[levelTrainingTime] case final String value)
          (rowLabel(levelTrainingTime), option(value)),
        if (level.answers[levelProgress] case final String value)
          (
            rowLabel(levelProgress, bodyweightOnly: bodyweightOnly),
            option(value),
          ),
        if (level.answers.containsKey(levelLifts))
          (rowLabel(levelLifts), liftsSummary(level.answers[levelLifts])),
      ];

  List<(String, String)> _yearsRow(PlayerLevel level) {
    final OnboardingCopy years = OnboardingCopy(languageCode);
    final String? value =
        years.option('training_experience', level.trainingExperience ?? '');
    return <(String, String)>[
      if (value != null) (years.reviewLabel('training_experience'), value),
    ];
  }

  // -- Coach ----------------------------------------------------------------

  String get coachTitle => _t('Level', 'المستوى');
  String get coachNoCheck => _t(
      'Based on training experience. No level check yet.',
      'حسب مدة التدريب. لسه ما راجعش مستواه.');
  String get coachChosen =>
      _t('The Player chose this level.', 'اللاعب اختار المستوى ده بنفسه.');
  String get coachProgramNote => _t(
      "The level doesn't change a Program you control.",
      'المستوى مش بيغيّر برنامج إنت المتحكم فيه.');

  List<(String, String)> coachRows(PlayerLevel level) => <(String, String)>[
        if (level.answers.isEmpty) ..._yearsRow(level),
        for (final String name in <String>[
          levelTrainingTime,
          levelTrainingNow,
          levelProgress,
        ])
          if (level.answers[name] case final String value)
            (rowLabel(name, coach: true), _coachOption(value)),
        if (level.answers.containsKey(levelLifts))
          for (final String lift in levelLiftNames)
            (
              liftName(lift),
              liftValue(level.answers[levelLifts], lift) ?? liftSkipped,
            ),
      ];

  /// The Player's "I stopped" reads as "stopped" to their Coach.
  String _coachOption(String value) => switch (value) {
        'stopped_under_3_months' when isArabic => 'لأ، وقف من أقل من 3 شهور',
        'stopped_over_3_months' when isArabic => 'لأ، وقف من أكتر من 3 شهور',
        _ => option(value),
      };
}

/// 80 rather than 80.0; 82.5 stays.
String liftNumber(num value) => value == value.roundToDouble()
    ? value.round().toString()
    : value.toString();
