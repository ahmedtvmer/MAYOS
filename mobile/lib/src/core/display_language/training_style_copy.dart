import 'package:flutter/widgets.dart';

import '../models.dart';
import 'arabic_count.dart';
import 'copy_context.dart';

TrainingStyleCopy trainingStyleCopyOf(BuildContext context) =>
    TrainingStyleCopy(displayCopyOf(context).languageCode);

/// Words for the Training style and the stretches that finish a workout
/// (#1339). The server sends codes only.
class TrainingStyleCopy {
  const TrainingStyleCopy(this.languageCode);

  final String languageCode;
  bool get isArabic => languageCode == 'ar';

  String get title => isArabic ? 'أسلوب التمرين' : 'Training style';
  String style(String style) => switch (style) {
        trainingStyleHybrid => isArabic ? 'هايبرد' : 'Hybrid',
        _ => isArabic ? 'جيم' : 'Gym',
      };
  String get gymBody => isArabic ? 'حديد بس.' : 'Lifting only.';
  String get hybridBody => isArabic
      ? 'حديد، ومعاه أيام كارديو وإطالة قصيرة بعد كل تمرين.'
      : 'Lifting, plus cardio days and a short stretch after each workout.';
  String get hybridBodyFatLoss => isArabic
      ? 'حديد وكارديو، وإطالة قصيرة بعد كل تمرين.'
      : 'Lifting, cardio and a short stretch after each workout.';
  String get cardioDays =>
      isArabic ? 'أيام الكارديو في الأسبوع' : 'Cardio days a week';
  String get cardioDaysBody => isArabic
      ? 'بنبعدها عن أيام الرجل على قد ما نقدر.'
      : 'We keep them off leg days when we can.';
  String fatLossCardio(int trainingDays) => trainingDays < 3
      ? (isArabic ? 'الكارديو: كل يوم تمرين' : 'Cardio: every training day')
      : (isArabic
          ? 'الكارديو: كل أيام التمرين الـ$trainingDays'
          : 'Cardio: all $trainingDays training days');
  String get fatLossCardioBody => isArabic
      ? 'هدفك خسارة دهون، فالكارديو بيفضل في كل يوم تمرين.'
      : 'Your goal is fat loss, so cardio stays on every training day.';
  String get coachChooses => isArabic
      ? 'مدربك هو اللي بيختار أسلوب تمرينك.'
      : 'Your Coach chooses your training style.';

  String get offerTitle => isArabic
      ? 'عايز لياقتك تبقى زي قوتك؟'
      : 'Want to be fit as well as strong?';
  String offerBody({required bool fatLoss}) => fatLoss
      ? (isArabic
          ? 'هايبرد بيسيب الحديد والكارديو زي ما هم، وبيزوّد إطالة قصيرة بعد كل تمرين.'
          : 'Hybrid keeps your lifting and your cardio, and adds a short stretch after each workout.')
      : (isArabic
          ? 'هايبرد بيسيب الحديد زي ما هو، وبيزوّد أيام كارديو وإطالة قصيرة بعد كل تمرين.'
          : 'Hybrid keeps your lifting and adds cardio days and a short stretch after each workout.');
  String get tryHybrid => isArabic ? 'جرّب هايبرد' : 'Try Hybrid';
  String get stayWithGym => isArabic ? 'خليني على الجيم' : 'Stay with Gym';
  String get changeLater => isArabic
      ? 'تقدر تغيّره في أي وقت من الملف الشخصي.'
      : 'You can change this any time in Profile.';

  String changed(String style) => switch (style) {
        trainingStyleHybrid => isArabic
            ? 'أسلوب تمرينك بقى هايبرد. نعمل برنامج جديد يناسبه؟'
            : 'Your training style is now Hybrid. Make a new program to match it?',
        _ => isArabic
            ? 'أسلوب تمرينك بقى جيم. نعمل برنامج جديد يناسبه؟'
            : 'Your training style is now Gym. Make a new program to match it?',
      };
  String get newProgram => isArabic ? 'برنامج جديد' : 'New program';
  String get keepThisOne => isArabic ? 'خليني على ده' : 'Keep this one';

  String cardioDaysAWeek(int days) => isArabic
      ? '${arabicCountPhrase(days, ArabicCountNoun.day)} في الأسبوع'
      : '$days ${days == 1 ? 'day' : 'days'} a week';
  String get afterEachWorkout =>
      isArabic ? 'بعد كل تمرين' : 'After each workout';

  String get stretches => isArabic ? 'إطالات' : 'Stretches';
  String get finishTitle =>
      isArabic ? 'إطالة قبل ما تمشي' : 'Stretch before you go';
  String finishBody(int count) => count == 1
      ? (isArabic
          ? 'حوالي دقيقة، للعضلات اللي مرّنتها النهارده.'
          : 'About 1 minute, for the muscles you trained today.')
      : (isArabic
          ? 'حوالي دقيقتين، للعضلات اللي مرّنتها النهارده.'
          : 'About 2 minutes, for the muscles you trained today.');
  String hold(ProgramStretch stretch) => stretch.perSide
      ? (isArabic
          ? '${stretch.seconds} ثانية لكل ناحية'
          : '${stretch.seconds} seconds each side')
      : (isArabic ? '${stretch.seconds} ثانية' : '${stretch.seconds} seconds');
  String get stopIfItHurts =>
      isArabic ? 'لو وجعتك، وقّف.' : 'Stop if it hurts.';
  String get skip => isArabic ? 'تخطي' : 'Skip';

  /// The stretches this app version can explain; it skips any other.
  static List<ProgramStretch> known(List<ProgramStretch> stretches) =>
      <ProgramStretch>[
        for (final ProgramStretch stretch in stretches)
          if (_words.containsKey(stretch.muscle)) stretch,
      ];

  String muscle(String muscle) => _word(muscle, 0);
  String name(String muscle) => _word(muscle, 1);
  String steps(String muscle) => _word(muscle, 2);
  String _word(String muscle, int index) {
    final (List<String> en, List<String> ar) = _words[muscle]!;
    return (isArabic ? ar : en)[index];
  }

  /// Muscle, stretch name and steps, in English and Arabic.
  static const Map<String, (List<String>, List<String>)> _words =
      <String, (List<String>, List<String>)>{
    'quads': (
      <String>[
        'Quads',
        'Side-lying quad stretch',
        'Lie on your side. Hold your top foot and pull your heel toward your glutes.',
      ],
      <String>[
        'الفخد الأمامي',
        'إطالة الفخد وإنت نايم على جنبك',
        'نام على جنبك. امسك رجلك اللي فوق وقرّب كعبك من المؤخرة.',
      ],
    ),
    'hamstrings': (
      <String>[
        'Hamstrings',
        'Lying hamstring stretch',
        'Lie on your back. Hold one thigh and slowly straighten that leg up.',
      ],
      <String>[
        'الفخد الخلفي',
        'إطالة الفخد الخلفي وإنت نايم',
        'نام على ضهرك. امسك فخدك وافرد رجلك لفوق بالراحة.',
      ],
    ),
    'glutes': (
      <String>[
        'Glutes',
        'Seated glute stretch',
        'Sit down. Put one ankle on your other knee and bring your chest closer to your leg.',
      ],
      <String>[
        'المؤخرة',
        'إطالة المؤخرة وإنت قاعد',
        'اقعد على الأرض. حط كاحلك على ركبتك التانية وقرّب صدرك من رجلك.',
      ],
    ),
    'calves': (
      <String>[
        'Calves',
        'Wall calf stretch',
        'Put your hands on a wall and one leg behind you. Keep that heel down and lean forward.',
      ],
      <String>[
        'السمانة',
        'إطالة السمانة على الحيطة',
        'سند إيديك على الحيطة ورجّع رجل لورا. خلي كعبها على الأرض وميل لقدام.',
      ],
    ),
    'chest': (
      <String>[
        'Chest',
        'Open-arm chest stretch',
        'Stand tall. Open your arms wide at shoulder height until you feel your chest stretch.',
      ],
      <String>[
        'الصدر',
        'إطالة الصدر بفتح الدراعين',
        'اقف مفرود. افتح دراعاتك على مستوى الكتف لحد ما تحس بشدّة في صدرك.',
      ],
    ),
    'back': (
      <String>[
        'Back',
        'Kneeling back stretch',
        'Kneel with your hands on the floor. Slide your hands forward and lower your chest.',
      ],
      <String>[
        'الضهر',
        'إطالة الضهر على الركب',
        'انزل على ركبك وإيديك على الأرض. زحلق إيديك لقدام ونزّل صدرك.',
      ],
    ),
    'shoulders': (
      <String>[
        'Shoulders',
        'Cross-body shoulder stretch',
        'Bring one arm across your chest. Pull it closer with your other hand.',
      ],
      <String>[
        'الكتف',
        'إطالة الكتف',
        'عدّي دراعك قدام صدرك، وقرّبه بإيدك التانية.',
      ],
    ),
    'triceps': (
      <String>[
        'Triceps',
        'Overhead triceps stretch',
        'Raise one arm and bend it behind your head. Gently pull the elbow with your other hand.',
      ],
      <String>[
        'التراي',
        'إطالة التراي فوق الراس',
        'ارفع دراعك واتنيه ورا راسك. شد كوعك بالراحة بإيدك التانية.',
      ],
    ),
  };
}
