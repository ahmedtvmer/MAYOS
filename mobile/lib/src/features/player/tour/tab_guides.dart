import '../../../core/display_language/move_workout_copy.dart';
import '../../../providers.dart';
import 'tour_targets.dart';

/// Accounts created from this Tour version on see the first-visit guides by
/// themselves (#1359). Older accounts open them from Profile.
const int guidesFromTourVersion = 2;

/// One highlighted place in a tab and what the guide says about it.
class GuideSpot {
  const GuideSpot({
    required this.target,
    required this.titleEn,
    required this.sentenceEn,
    required this.titleAr,
    required this.sentenceAr,
    this.progressSection,
  });

  /// The [TourTarget] id. A spot whose target is not on the screen is left out,
  /// so a Coach-assigned Player never sees one for a button they do not have.
  final String target;
  final String titleEn;
  final String sentenceEn;
  final String titleAr;
  final String sentenceAr;

  /// The Progress section this spot is in; the guide opens it first.
  final String? progressSection;

  /// What the card says. On a rest day Home names the day of the next workout.
  String sentence({required bool arabic, int? weekday}) {
    if (target != 'guide_next_workout' || weekday == null) {
      return arabic ? sentenceAr : sentenceEn;
    }
    final String day = MoveWorkoutCopy(isArabic: arabic).weekday(weekday);
    return arabic
        ? 'النهاردة راحة. تمرينك الجاي يوم $day، ودوس «معاينة» لو عايز تشوفه دلوقتي.'
        : 'Today is for rest. Your next workout is on $day; tap Preview to see it now.';
  }
}

/// The short guide a tab shows the first time it is opened. [id] is the name
/// the service saves; never rename one.
class TabGuide {
  const TabGuide({
    required this.id,
    required this.tab,
    required this.spots,
    this.startsAtAnySpot = false,
  });

  final String id;
  final PlayerShellTab tab;
  final List<GuideSpot> spots;

  /// The first spot can be missing for good, not only still loading: a 1-day
  /// program has no day buttons. The guide then starts at the next spot.
  final bool startsAtAnySpot;

  bool canStart(bool Function(GuideSpot spot) onScreen) =>
      startsAtAnySpot ? spots.any(onScreen) : onScreen(spots.first);

  TourTargetLocation get location => TourShellTabLocation(tabIndex: tab.index);
}

const List<TabGuide> tabGuides = <TabGuide>[
  TabGuide(
    id: 'home',
    tab: PlayerShellTab.home,
    spots: <GuideSpot>[
      GuideSpot(
        target: 'guide_next_workout',
        titleEn: 'Your next workout',
        sentenceEn:
            'It\'s always here. At the gym, tap Log workout and write down your sets as you go.',
        titleAr: 'تمرينك الجاي',
        sentenceAr:
            'هتلاقيه هنا دايمًا. في الجيم، دوس «تسجيل حصة تدريبية» واكتب مجموعاتك وأنت بتلعب.',
      ),
      GuideSpot(
        target: 'player_nav',
        titleEn: 'The rest of MAYOS',
        sentenceEn:
            'Program has your training week, the assistant answers your questions, Nutrition plans your food, and Progress shows your results.',
        titleAr: 'باقي MAYOS',
        sentenceAr:
            'البرنامج فيه أسبوع تمرينك، والمساعد بيرد على أسئلتك، والتغذية بتنظم أكلك، والتقدم بيوريك نتايجك.',
      ),
    ],
  ),
  TabGuide(
    id: 'program',
    tab: PlayerShellTab.program,
    startsAtAnySpot: true,
    spots: <GuideSpot>[
      GuideSpot(
        target: 'program_days',
        titleEn: 'Your training week',
        sentenceEn:
            'Each one is a workout. Tap it to see its exercises.',
        titleAr: 'أسبوع تمرينك',
        sentenceAr:
            'كل واحد منهم تمرين. دوس عليه تشوف تمارينه.',
      ),
      GuideSpot(
        target: 'whats_new_add_exercises',
        titleEn: 'Don\'t like an exercise?',
        sentenceEn:
            'Tap Edit day to replace it, or to add and remove exercises.',
        titleAr: 'تمرين مش عاجبك؟',
        sentenceAr:
            'دوس «تعديل اليوم» عشان تبدله، أو تزود تمرين أو تشيله.',
      ),
    ],
  ),
  TabGuide(
    id: 'nutrition_setup',
    tab: PlayerShellTab.nutrition,
    spots: <GuideSpot>[
      GuideSpot(
        target: 'guide_nutrition_setup',
        titleEn: 'Get your food plan',
        sentenceEn:
            'Answer a few questions, and MAYOS works out your calories, protein and meals.',
        titleAr: 'اعمل خطة أكلك',
        sentenceAr:
            'جاوب على كام سؤال، وMAYOS هيحسب لك السعرات والبروتين والوجبات.',
      ),
    ],
  ),
  TabGuide(
    id: 'nutrition_meals',
    tab: PlayerShellTab.nutrition,
    spots: <GuideSpot>[
      GuideSpot(
        target: 'guide_meals',
        titleEn: 'Your meals for today',
        sentenceEn:
            'Log what you eat here. If you don\'t have a food, swap it for another.',
        titleAr: 'وجباتك النهاردة',
        sentenceAr:
            'سجل هنا اللي بتاكله. ولو أكلة مش عندك، بدلها بغيرها.',
      ),
    ],
  ),
  TabGuide(
    id: 'progress',
    tab: PlayerShellTab.progress,
    spots: <GuideSpot>[
      GuideSpot(
        target: 'guide_charts',
        titleEn: 'Watch yourself get stronger',
        sentenceEn:
            'Your charts fill in after your first workouts.',
        titleAr: 'شوف قوتك وهي بتزيد',
        sentenceAr:
            'الرسوم هتبدأ تظهر بعد أول تمارين ليك.',
      ),
      GuideSpot(
        target: 'guide_weight',
        progressSection: 'weight',
        titleEn: 'Start with your weight',
        sentenceEn:
            'Add it today, so you can see how it changes.',
        titleAr: 'ابدأ بوزنك',
        sentenceAr:
            'سجله النهاردة عشان تشوف بيتغير إزاي.',
      ),
    ],
  ),
];
