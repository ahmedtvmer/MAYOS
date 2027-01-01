import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../router.dart';
import 'tour_targets.dart';

/// The shared Feature list used by the Tour and later discovery surfaces.
const int currentFeatureRelease = 25;
const int kReleaseShareCard = 3;
const int kReleasePrCelebration = 3;
const int kReleaseDurationCheck = 4;

class FeatureEntry {
  const FeatureEntry({
    required this.id,
    required this.titleEn,
    required this.sentenceEn,
    required this.titleAr,
    required this.sentenceAr,
    required this.target,
    required this.location,
    required this.release,
    required this.audience,
    this.requiresProgramControl = false,
  });

  final String id;
  final String titleEn;
  final String sentenceEn;
  final String titleAr;
  final String sentenceAr;
  final String target;
  final TourTargetLocation location;
  final int release;
  final String audience;
  final bool requiresProgramControl;
}

List<String> validateFeatureEntries(
  List<FeatureEntry> entries, {
  required Set<String> validTargetIds,
}) {
  final List<String> errors = <String>[];
  final Set<String> seenIds = <String>{};
  for (final FeatureEntry entry in entries) {
    if (!seenIds.add(entry.id)) errors.add('${entry.id}: duplicate id');
    if (entry.titleEn.trim().isEmpty) errors.add('${entry.id}: titleEn is empty');
    if (entry.sentenceEn.trim().isEmpty) errors.add('${entry.id}: sentenceEn is empty');
    if (entry.titleAr.trim().isEmpty) errors.add('${entry.id}: titleAr is empty');
    if (entry.sentenceAr.trim().isEmpty) errors.add('${entry.id}: sentenceAr is empty');
    if (!validTargetIds.contains(entry.target)) {
      errors.add('${entry.id}: unknown target ${entry.target}');
    }
    if (entry.release < 0) errors.add('${entry.id}: release is negative');
    if (entry.audience != 'lifter') errors.add('${entry.id}: audience is not lifter');
  }
  return errors;
}

const List<FeatureEntry> featureList = <FeatureEntry>[
  FeatureEntry(
    id: 'saved_facts',
    titleEn: 'The assistant remembers what you tell it',
    sentenceEn:
        'Tell it something lasting, like your work shifts, and it is saved under the answer with Undo. Health details are saved only if you say yes, and a food allergy also leaves that food out of your meals.',
    titleAr: 'المساعد بيفتكر اللي بتقوله',
    sentenceAr:
        'قوله حاجة ثابتة عنك، زي مواعيد شغلك، وهتتحفظ تحت الرد وتقدر تتراجع عنها. المعلومات الصحية بتتحفظ بس لو وافقت، ولو عندك حساسية من أكلة بتتشال من وجباتك كمان.',
    target: 'player_facts',
    location: TourRouteLocation(settingsPath),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'training_style',
    titleEn: 'Try Hybrid',
    sentenceEn:
        'Want to be fit as well as strong? Choose Hybrid in Profile to add cardio days and a short stretch after each workout.',
    titleAr: 'جرّب هايبرد',
    sentenceAr:
        'عايز لياقتك تبقى زي قوتك؟ اختار هايبرد من الملف الشخصي، وهيتزوّد أيام كارديو وإطالة قصيرة بعد كل تمرين.',
    target: 'profile_training_style',
    location: TourRouteLocation(profilePath),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'number_card',
    titleEn: 'See how we got your number',
    sentenceEn:
        'Your Nutrition targets now show the steps behind your calories: your body at rest, your day and training, then your target.',
    titleAr: 'اعرف حسبنا رقمك إزاي',
    sentenceAr:
        'أهداف التغذية بقت بتوضح خطوات حساب سعراتك: جسمك وهو مرتاح، بعدين يومك وتمرينك، وبعدين هدفك.',
    target: 'nutrition',
    location: TourShellTabLocation(tabIndex: 2),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'first_visit_guides',
    titleEn: 'A short guide for each tab',
    sentenceEn:
        'New to a tab? Tap Show the guides again in Profile, and each tab explains itself the next time you open it.',
    titleAr: 'شرح سريع لكل صفحة',
    sentenceAr:
        'دوس «شوف الشرح تاني» في الملف الشخصي، وكل صفحة هتشرحلك نفسها أول ما تفتحها.',
    target: 'show_guides_again',
    location: TourRouteLocation(profilePath),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_welcome',
    titleEn: 'See what the assistant can do',
    sentenceEn:
        'An empty chat now shows examples you can tap, like how to use a gym machine; later, tap the question mark at the top of the chat.',
    titleAr: 'شوف المساعد يقدر يعمل إيه',
    sentenceAr:
        'الشات الفاضي بقى فيه أمثلة تدوس عليها، زي إزاي تستعمل جهاز في الجيم؛ وبعد كده دوس على علامة الاستفهام فوق في الشات.',
    target: 'assistant_welcome',
    location: TourRouteLocation(chatPath),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'program_day_buttons',
    titleEn: 'Find your workout faster',
    sentenceEn:
        'Program opens on your next workout, with a button for each day at the top: green is done, red is next. Log workout is always at the bottom.',
    titleAr: 'وصّل لتمرينك أسرع',
    sentenceAr:
        'البرنامج بيفتح على تمرينك الجاي، وفوق زرار لكل يوم: الأخضر خلصته والأحمر هو الجاي. وتسجيل الحصة تحت دايمًا.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 25,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'cardio_steps',
    titleEn: 'Cardio that fits you',
    sentenceEn:
        'Losing fat? Your cardio walk starts at a level that suits you, and gets harder or easier from how it felt.',
    titleAr: 'كارديو على قدّك',
    sentenceAr:
        'هدفك تخس؟ مشي الكارديو بيبدأ بمستوى يناسبك، وبعدها بيزيد أو يخف حسب إحساسك بيه.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 24,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'level_check',
    titleEn: 'Check your training level',
    sentenceEn:
        'Answer up to four short questions in Profile; MAYOS tells you your level, why, and what it changes in your program.',
    titleAr: 'راجع مستواك في التمرين',
    sentenceAr:
        'جاوب على 4 أسئلة قصيرة بالكتير من ملفك التدريبي، وMAYOS هيقولك مستواك وليه وهيغيّر إيه في برنامجك.',
    target: 'profile_level',
    location: TourRouteLocation(profilePath),
    release: 24,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'cardio_burned',
    titleEn: 'See what your cardio burned',
    sentenceEn:
        'Log cardio and Nutrition shows the calories you burned, and whether they changed your target for the day.',
    titleAr: 'شوف الكارديو حرق كام',
    sentenceAr:
        'سجّل الكارديو، والتغذية هتوريك حرقت كام سعرة، وهل هدفك في اليوم ده اتغيّر ولا لأ.',
    target: 'nutrition',
    location: TourShellTabLocation(tabIndex: 2),
    release: 23,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'focus_extra',
    titleEn: 'See why a Focus exercise is there',
    sentenceEn:
        'Extra exercises for your weak points now carry a Focus tag in Program and in the workout logger; tap it to read why it is on that day.',
    titleAr: 'اعرف تمرين التركيز موجود ليه',
    sentenceAr:
        'التمارين الإضافية لنقاط ضعفك بقى عليها علامة تركيز في البرنامج وفي تسجيل التمرين؛ دوس عليها وهتعرف هي في اليوم ده ليه.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 22,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'starting_weight',
    titleEn: 'Help with your first weight',
    sentenceEn:
        'New to an exercise? The workout screen tells you how to pick a starting weight, then what to try after your first set.',
    titleAr: 'مساعدة في اختيار أول وزن',
    sentenceAr:
        'أول مرة تلعب تمرين؟ شاشة الحصة هتقولك تختار وزن البداية إزاي، وبعد أول مجموعة هتقولك تجرّب كام.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 22,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'test_notification',
    titleEn: 'Send yourself a test notification',
    sentenceEn:
        'In Notifications, send a test to this device; MAYOS tells you if it was shown, and what to try if it was not.',
    titleAr: 'ابعت لنفسك إشعار تجربة',
    sentenceAr:
        'من الإشعارات، ابعت إشعار تجربة للجهاز ده، وMAYOS هيقولك ظهر ولا لأ، وتعمل إيه لو ماظهرش.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 22,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'profile_training_experience',
    titleEn: 'Update your training level',
    sentenceEn:
        'Update your level in Profile; if it changes, MAYOS offers to rebuild your program.',
    titleAr: 'حدّث مستواك في التدريب',
    sentenceAr:
        'حدّث مستواك من ملفك التدريبي، وإذا تغيّر يعرض عليك MAYOS إعادة إنشاء برنامجك.',
    target: 'profile_level',
    location: TourRouteLocation(profilePath),
    release: 21,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'volume_review_fat_loss',
    titleEn: 'Holding strength while losing fat counts as a win',
    sentenceEn:
        'If your goal is to lose fat and your strength stays the same, your volume review keeps your sets instead of adding more.',
    titleAr: 'الحفاظ على قوتك أثناء خسارة الدهون نجاح',
    sentenceAr:
        'إذا كان هدفك خسارة الدهون وبقيت قوتك كما هي، تُبقي مراجعة مجموعات التدريب مجموعاتك كما هي بدلًا من زيادتها.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 21,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'volume_review_edits',
    titleEn: 'Edits no longer delay your whole volume review',
    sentenceEn:
        'Swap an exercise or change its sets and only the muscles it trains wait four weeks; the rest are reviewed on time.',
    titleAr: 'تعديل البرنامج لا يؤخر مراجعة مجموعات التدريب كلها',
    sentenceAr:
        'عند تبديل تمرين أو تغيير مجموعاته، تنتظر العضلات التي يدربها فقط أربعة أسابيع، وتُراجع باقي العضلات في موعدها.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 21,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'home_festive_look',
    titleEn: 'MAYOS for New Year',
    sentenceEn:
        'Home and the opening screen are dressed up for New Year until 10 January, then go back to normal by themselves.',
    titleAr: 'مايوس في السنة الجديدة',
    sentenceAr:
        'الرئيسية وشاشة فتح التطبيق متزينين للسنة الجديدة لحد 10 يناير، وبعدها بيرجعوا لشكلهم العادي لوحدهم.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_everyday_goals',
    titleEn: 'Tell chat your goal in your own words',
    sentenceEn:
        'Say your goal is to lose fat, build muscle or stay fit and it is saved. If you only mention a wish, chat asks first.',
    titleAr: 'قول هدفك للشات بكلامك',
    sentenceAr:
        'قول إن هدفك تخس أو تبني عضل أو تحافظ على لياقتك وهيتسجل. ولو قلت إنك نفسك في حاجة، الشات هيسألك الأول.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_arabic_requests',
    titleEn: 'Chat understands more Arabic requests',
    sentenceEn:
        'Ask in Arabic to find exercises for a muscle, tell it you saw your doctor about an open injury, or remove an exercise from a day.',
    titleAr: 'الشات بيفهم طلبات أكتر بالعربي',
    sentenceAr:
        'اطلب تمارين لعضلة معينة، أو قول إنك رحت للدكتور لو عندك إصابة مسجلة، أو شيل تمرين من يوم في برنامجك.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_new_meals',
    titleEn: 'Ask for different meals',
    sentenceEn:
        'Bored of your meals? Ask the assistant for a new eating plan and get different meals for the same calories and protein target. Nothing changes until you say yes.',
    titleAr: 'اطلب وجبات مختلفة',
    sentenceAr:
        'زهقت من وجباتك؟ اطلب من المساعد خطة أكل جديدة وهتاخد وجبات مختلفة بنفس السعرات وهدف البروتين. ومفيش حاجة بتتغير غير لما توافق.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_meal_amounts',
    titleEn: 'Set your own meal amounts',
    sentenceEn:
        'Tell the assistant the grams you want, like "make lunch 200 g rice and 150 g chicken". You see the new calories and protein first, and nothing changes until you say yes.',
    titleAr: 'حدد كميات وجباتك بنفسك',
    sentenceAr:
        'قول للمساعد الجرامات اللي عايزها، زي «خلي الغدا 200 جرام رز و 150 جرام فراخ». هتشوف السعرات والبروتين الجداد الأول، ومفيش حاجة بتتغير غير لما توافق.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_edit_meal',
    titleEn: 'Change the foods in a meal yourself',
    sentenceEn:
        'Tap the name of a planned meal, next to the pencil, to change grams, delete a food or add one, for today only or for good. You see the new day total before you save.',
    titleAr: 'عدّل أكل الوجبة بنفسك',
    sentenceAr:
        'دوس على اسم أي وجبة جنب القلم عشان تغيّر الجرامات أو تمسح أكلة أو تزوّد أكلة، النهارده بس أو على طول. هتشوف إجمالي يومك قبل ما تحفظ.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_training_snack',
    titleEn: 'A snack before evening training',
    sentenceEn:
        'With three meals a day and evening training, your training days now include a small snack about an hour before, such as a banana or dates, counted in your calories.',
    titleAr: 'سناك قبل التمرين بالليل',
    sentenceAr:
        'لو بتاكل 3 وجبات وبتتمرن بالليل، أيام التمرين بقى فيها سناك صغير قبلها بساعة تقريبًا، زي موزة أو بلح، ومحسوب من سعراتك.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_better_meals',
    titleEn: 'Better meals, only if you want them',
    sentenceEn:
        'If your saved meals are from before our new meal rules, Nutrition offers new ones with the same calories and protein target, and tells you what it is working on while it makes them. Food swaps also tell you when a food goes over a weekly limit.',
    titleAr: 'وجبات أحسن، لو تحب',
    sentenceAr:
        'لو وجباتك معمولة قبل قواعد الوجبات الجديدة، صفحة التغذية بتعرض عليك وجبات جديدة بنفس سعراتك وهدف البروتين، وبتقولك شغالة على إيه وهي بتجهّزها. وتبديل الأكل بينبهك لو الأكل عدّى الحد الأسبوعي.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_fasting_vegan',
    titleEn: 'Fasting / vegan meals',
    sentenceEn:
        'Choose Fasting / vegan in Meal setup for a plan with nothing from animals. Vegetarian keeps eggs, milk and cheese.',
    titleAr: 'وجبات صيامي / نباتي بالكامل',
    sentenceAr:
        'اختار «صيامي / نباتي بالكامل» من إعداد الوجبات وهتاخد خطة من غير أي أكل من أصل حيواني. واختيار «نباتي» فيه بيض ولبن وجبنة.',
    target: 'meal_setup',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_food_budget',
    titleEn: 'A plan that fits your food budget',
    sentenceEn:
        'Set what you spend on food each week and your plan stays within it, with the same calories and protein target. If it is not enough, turn on Low budget. Part of Lifter Pro.',
    titleAr: 'خطة على قد ميزانية أكلك',
    sentenceAr:
        'حدد هتصرف كام على الأكل في الأسبوع وخطتك هتفضل على قده، بنفس سعراتك وهدف البروتين. لو مش كفاية، شغّل «ميزانية قليلة». متاحة في Lifter Pro.',
    target: 'nutrition_food_budget',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'home_notifications_card',
    titleEn: 'Turn on reminders from Home',
    sentenceEn:
        'After your first workout, Home offers to turn on workout reminders — or lets you say Not now — and asks once if you want MAYOS news by email.',
    titleAr: 'شغّل التذكيرات من الرئيسية',
    sentenceAr:
        'بعد أول تمرين ليك، الرئيسية بتعرض عليك تشغّل تذكيرات التمرين أو تقول مش دلوقتي، وبتسألك مرة واحدة لو تحب أخبار مايوس توصلك بالإيميل.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'kidney_liver_safety',
    titleEn: 'Safer plans for kidney or liver failure',
    sentenceEn:
        "Tell MAYOS in Nutrition setup or in chat, and it waits for your doctor's daily protein number before setting targets or meals, then stays under it.",
    titleAr: 'خطط أأمن لمرضى الكلى والكبد',
    sentenceAr:
        'قول لمايوس في إعداد التغذية أو في الشات، وهيستنى رقم البروتين اليومي من دكتورك قبل ما يحدد أهداف أو وجبات، وبعدها مش هيعدّيه.',
    target: 'nutrition',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_players_prices',
    titleEn: 'Prices players really pay',
    sentenceEn:
        'When you set no price, MAYOS uses what at least five players paid in the last 60 days. Nobody sees your price or your name. Press See more under Weekly food cost to see every price.',
    titleAr: 'أسعار اللاعيبة الحقيقية',
    sentenceAr:
        'لو ما حطيتش سعر، مايوس بيستخدم اللي دفعه خمس لاعيبة على الأقل في آخر 60 يوم. ومحدش بيشوف سعرك ولا اسمك. دوس شوف أكتر تحت تكلفة الأكل في الأسبوع عشان تشوف كل الأسعار.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_animal_protein_meals',
    titleEn: 'Real protein in every main meal',
    sentenceEn:
        "Breakfast comes with eggs, or dairy if you don't eat eggs. Lunch and dinner come with meat, chicken, fish, eggs or dairy. Swaps keep that too.",
    titleAr: 'بروتين حيواني في كل وجبة أساسية',
    sentenceAr:
        'الفطار فيه بيض، أو ألبان لو مش بتاكل بيض. والغدا والعشا فيهم لحمة أو فراخ أو سمك أو بيض أو ألبان. والتبديل بيحافظ على ده.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_balanced_swap',
    titleEn: "Swaps keep your meal's calories",
    sentenceEn:
        'Swap one food and MAYOS adjusts the others, and may add one small side, so the meal stays close to its calories and macros. If it cannot get close, you see the difference first.',
    titleAr: 'التبديل بيحافظ على سعرات وجبتك',
    sentenceAr:
        'بدّل أكلة واحدة ومايوس بيظبّط كميات الباقي، وممكن يضيف حاجة صغيرة جنبها، عشان الوجبة تفضل قريبة من سعراتها وماكروزها. ولو مش هتقرب، هتشوف الفرق قبل ما تأكد.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'home_move_workout',
    titleEn: "Move today's workout, and undo it",
    sentenceEn:
        "Busy day? Move today's workout to the next day from Home or the notification, meals included, and undo it any time that day; or tap 20 min for a short session without cardio.",
    titleAr: 'انقل تمرين النهارده، وارجع فيها لو حبيت',
    sentenceAr:
        'يومك زحمة؟ انقل تمرين النهارده لليوم اللي بعده من الرئيسية أو من الإشعار، بوجباته، وتقدر تتراجع في أي وقت في نفس اليوم؛ أو دوس 20 دقيقة لتمرينة سريعة من غير كارديو.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 22,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_shopping_list',
    titleEn: 'Your shopping list for the week',
    sentenceEn:
        'Everything your meals need for 7 days, with amounts as you buy them and the cost; it says when days that passed still count from your earlier plan.',
    titleAr: 'قايمة مشتريات الأسبوع',
    sentenceAr:
        'كل اللي وجباتك محتاجاه لمدة 7 أيام، بالكميات اللي هتشتريها وتكلفتها؛ وبتقولك لو فيها أيام فاتت من خطتك القديمة.',
    target: 'nutrition_shopping_list',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_today_swap',
    titleEn: 'Swap a food for today only',
    sentenceEn:
        'Out of chicken? Swap it just for today, and tomorrow your plan is back as it was.',
    titleAr: 'بدّل أكلة النهارده بس',
    sentenceAr:
        'الفراخ خلصت؟ بدّلها النهارده بس، وبكرة خطتك ترجع زي ما كانت.',
    target: 'nutrition_today_swap',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition_day_switch',
    titleEn: 'Change today to a rest or training day',
    sentenceEn:
        'Plans changed? One tap on the Nutrition tab switches right away to the right meals and water for today; your training schedule stays the same.',
    titleAr: 'غيّر النهارده ليوم راحة أو تدريب',
    sentenceAr:
        'يومك اتغير؟ دوسة واحدة في التغذية تديك على طول وجبات وماية النهارده الصح؛ وجدول تمرينك زي ما هو.',
    target: 'nutrition_day_switch',
    location: TourShellTabLocation(tabIndex: 2),
    release: 20,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'bodyweight_full_coverage',
    titleEn: 'Bodyweight programs train every muscle',
    sentenceEn:
        'Bodyweight-only programs now include side and rear delts, forearms and a hip hinge, using a backpack or water bottles for load.',
    titleAr: 'برامج وزن الجسم بتمرّن كل عضلة',
    sentenceAr:
        'برامج وزن الجسم بقت فيها كتف جانبي وخلفي وساعد وتمرين مفصل الحوض، وبتستخدم شنطة ضهر أو إزايز ماية كوزن.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 19,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'recovery_email_weekly',
    titleEn: 'A calmer recovery email reminder',
    sentenceEn:
        'If you have no recovery email, MAYOS now asks you to add one, at most once a week; you can add it any time in Settings.',
    titleAr: 'تذكير أهدى ببريد الاسترداد',
    sentenceAr:
        'لو مفيش عندك بريد إلكتروني للاسترداد، MAYOS هيطلب منك تضيفه مرة واحدة في الأسبوع بالكتير؛ وتقدر تضيفه في أي وقت من الإعدادات.',
    target: 'settings_recovery_email',
    location: TourRouteLocation(settingsPath),
    release: 19,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_swaps_exact_exercise',
    titleEn: 'Chat swaps the exercise you mean',
    sentenceEn:
        'Ask the assistant to swap an exercise and it picks the one you named; if two fit, it asks which one before changing anything.',
    titleAr: 'الشات بيبدّل التمرين اللي تقصده',
    sentenceAr:
        'لما تطلب من المساعد يبدّل تمرين، بيختار اللي سمّيته بالظبط؛ ولو في اتنين شبه بعض، بيسألك الأول قبل ما يغيّر حاجة.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 19,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_doctor_advice_arabic',
    titleEn: "Tell the assistant your doctor's advice in Arabic",
    sentenceEn:
        "Write what your doctor said about an exercise in Arabic and it is saved; if you mention mild pain, you get advice to ease the day and a reminder to see a doctor.",
    titleAr: 'قول للمساعد كلام الدكتور',
    sentenceAr:
        'اكتب الدكتور قالك إيه عن أي تمرين وهيتسجّل؛ ولو عندك وجع بسيط، هيقولك تخفف إزاي ويفكّرك تكشف لو الوجع كمّل.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 19,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'health_conditions_chat',
    titleEn: 'Tell the assistant about a health condition',
    sentenceEn:
        'Say "I have a herniated disc" and it asks a few questions to fit your program; say "I have diabetes" and it gives a safety tip and asks before saving it, so your plan and your Coach take it into account.',
    titleAr: 'قول للمساعد على حالتك الصحية',
    sentenceAr:
        'قول «عندي ديسك» وهيسألك كام سؤال عشان برنامجك يناسبك؛ وقول «عندي سكر» وهيديك نصيحة أمان ويسألك قبل ما يحفظها، عشان خطتك ومدربك ياخدوها في الاعتبار.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'physique_notes',
    titleEn: 'Your physique check-ins compare',
    sentenceEn:
        'When you send a physique photo, the assistant keeps a short written note of its rating, so the next photo is compared with your last ones; see or delete the notes in What I know about you.',
    titleAr: 'صور جسمك بتتقارن ببعض',
    sentenceAr:
        'لما تبعت صورة لجسمك، المساعد بيحتفظ بملاحظة مكتوبة صغيرة عن تقييمه، عشان الصورة الجاية تتقارن باللي قبلها؛ وتقدر تشوف الملاحظات أو تمسحها في ما أعرفه عنك.',
    target: 'player_facts',
    location: TourRouteLocation(settingsPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'pr_challenge_push',
    titleEn: 'Your PRs in your reminders',
    sentenceEn:
        'After a couple of days off, the nudge names a PR of yours that is waiting to be beaten, and once a week the workout reminder shows the PR on a lift in that day\'s session.',
    titleAr: 'الـ PR بتاعك في التذكيرات',
    sentenceAr:
        'بعد كام يوم راحة، التنبيه بيفكرك بـ PR بتاعك مستنيك تكسره، ومرة في الأسبوع تذكير التمرين بيوريك الـ PR في تمرين من جلسة اليوم.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'photo_matches_program',
    titleEn: 'Photos match your own program',
    sentenceEn:
        'Send a photo of a machine or ask what an exercise or food is: the assistant checks your program first, asks when it is not sure, and adds a button that opens its profile.',
    titleAr: 'الصور بتتطابق مع برنامجك',
    sentenceAr:
        'صوّر جهاز أو اسأل عن تمرين أو أكلة: المساعد بيدوّر في برنامجك الأول، ويسألك لو مش متأكد، ويحطلك زرار يفتح صفحتها.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_choice_buttons',
    titleEn: 'Tap to answer, change your reps in chat',
    sentenceEn:
        'When the assistant asks a question with set answers, tap a button instead of typing; ask "change my reps" to pick Low, Balanced or High reps and your program updates.',
    titleAr: 'رد بضغطة، وغيّر عدّاتك من الشات',
    sentenceAr:
        'لما المساعد يسألك سؤال إجاباته محددة، دوس على زرار بدل ما تكتب؛ وقول «غيّر عدّاتي» واختار عدّات قليلة أو متوازن أو كتير وبرنامجك يتعدّل.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'update_banner',
    titleEn: 'Know when an update is out',
    sentenceEn:
        'When a newer MAYOS is on Google Play, Home shows a small banner with an Update button; hide it with X until the next update.',
    titleAr: 'اعرف لما يكون فيه تحديث',
    sentenceAr:
        'لما يكون فيه إصدار أحدث من MAYOS على Google Play، هيظهرلك شريط صغير في الرئيسية فيه زرار حدّث، وتقدر تخفيه بـ X لحد التحديث اللي بعده.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'notifications_one_place',
    titleEn: 'Reminders live in Notifications',
    sentenceEn:
        'Settings → Notifications now holds your reminder settings, folded under one summary, with Notices, Program changes and Check-ins showing the newest 3 each.',
    titleAr: 'التذكيرات بقت في الإشعارات',
    sentenceAr:
        'من الإعدادات ← الإشعارات هتلاقي إعدادات التذكيرات متجمعة تحت ملخص واحد، والإشعارات وتغييرات البرنامج وسجلات التواصل بيظهر أحدث 3 من كل واحدة.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'notification_language',
    titleEn: 'Notifications in Egyptian Arabic',
    sentenceEn:
        'Reminders and updates now speak Egyptian Arabic; switch them to English in Settings under Notification language, whatever language the app uses.',
    titleAr: 'الإشعارات بالمصري',
    sentenceAr:
        'التذكيرات والأخبار بقت بالمصري، ولو عايزها إنجليزي غيّرها من الإعدادات في لغة الإشعارات، مهما كانت لغة التطبيق.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 17,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'birthday_push',
    titleEn: 'A happy birthday from MAYOS',
    sentenceEn: 'Add your birthday in Training profile and MAYOS sends you one warm message on the day, '
        'in the voice you picked for notifications.',
    titleAr: 'كل سنة وانت طيب من MAYOS',
    sentenceAr: 'ضيف عيد ميلادك في ملفك التدريبي وMAYOS هيبعتلك رسالة حلوة واحدة في اليوم ده، '
        'بنفس الأسلوب اللي اخترته للإشعارات.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'skipped_exercises',
    titleEn: 'Exercises you skip stay out',
    sentenceEn: 'In Training profile, pick exercises you would rather not do; '
        'your program uses another exercise for the same muscles instead.',
    titleAr: 'تمارين مش بتحبها؟ مش هتظهر',
    sentenceAr: 'من ملفك التدريبي اختار التمارين اللي مش عايز تعملها، '
        'وبرنامجك هيحط مكانها تمرين تاني لنفس العضلات.',
    target: 'profile_skipped_exercises',
    location: TourRouteLocation(profilePath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'intake_choices',
    titleEn: 'Your goal, birthday and session length',
    sentenceEn: 'In Training profile, pick Lose fat, Build muscle or Stay fit and healthy, '
        'add your birthday, and set how long each gym visit is, warm-up and cardio included.',
    titleAr: 'هدفك وعيد ميلادك ومدة التمرين',
    sentenceAr: 'من ملفك التدريبي اختار خسارة دهون أو بناء عضل أو لياقة وصحة، '
        'وضيف عيد ميلادك، وحدد مدة زيارتك للجيم ومعاها الإحماء والكارديو.',
    target: 'profile_goal_choices',
    location: TourRouteLocation(profilePath),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'injury_followup',
    titleEn: 'Injury questions in chat',
    sentenceEn: 'If you pick an injury at sign-up, the assistant asks a few questions with buttons '
        'and keeps the movements that hurt out of your program. If your doctor says stop, '
        'training pauses until you tap "My doctor cleared me". If you write about chest pain, '
        'fainting or trouble breathing, it tells you right away when to call an ambulance.',
    titleAr: 'أسئلة الإصابة في الشات',
    sentenceAr: 'لو اخترت إصابة في التسجيل، المساعد هيسألك كام سؤال بزراير '
        'ويشيل الحركات اللي بتوجعك من برنامجك. ولو الدكتور قالك توقف، '
        'التمرين بيقف لحد ما تدوس "الدكتور سمحلي". ولو كتبت عن ألم في الصدر أو إغماء أو ضيق نفس، '
        'هيقولك فورًا إمتى تتصل بالإسعاف.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 18,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_food_log',
    titleEn: 'Log food from chat',
    sentenceEn:
        'Ask the assistant in chat to log a food or meal — with or without grams — and confirm or edit the card before it saves to your Food log, using Food library values first.',
    titleAr: 'سجّل طعامك من المحادثة',
    sentenceAr:
        'اطلب من المساعد في المحادثة تسجيل طعام أو وجبة — بالجرام أو بدونه — ثم راجع البطاقة أو عدّلها قبل حفظها في سجل الطعام، بالاعتماد على مكتبة الأطعمة أولًا.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 16,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_answer_buttons',
    titleEn: 'Tap to answer the assistant',
    sentenceEn:
        'Offers to change or rebuild your Training program or Nutrition plan show Yes and No buttons, and choice questions show one button per option, while typed replies keep working.',
    titleAr: 'أجب المساعد بضغطة واحدة',
    sentenceAr:
        'تظهر أزرار نعم ولا لكل عرض لتعديل أو إعادة بناء برنامجك التدريبي أو خطة التغذية، وزر لكل خيار في أسئلة التوضيح، مع استمرار عمل الإجابات المكتوبة.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 16,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_hype',
    titleEn: 'Your assistant hypes your wins and photos',
    sentenceEn:
        'It matches your tone when rating progress photos, celebrating PRs, streaks and rank-ups, or backing you up after a tough day — in clean Egyptian gym wording with zero blame.',
    titleAr: 'المساعد بيشجعك على إنجازاتك وصورك',
    sentenceAr:
        'بيشجعك بنفس أسلوبك في تقييم صور التقدم والـ PR والستريك والرانك، وبيدعمك في الأيام الصعبة من غير لوم وبكلام جيم مصري مظبوط.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 16,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'android_push',
    titleEn: 'Reminders and updates even when MAYOS is closed',
    sentenceEn: 'Turn on notifications in Settings: workout reminders, good news and Coach updates reach your phone even when MAYOS is closed, never in your Sleep hours.',
    titleAr: 'تذكيرات وأخبار حتى لو MAYOS مقفول',
    sentenceAr: 'شغّل الإشعارات من الإعدادات: تذكير التمرين والأخبار الحلوة وتحديثات مدربك هتوصلك على الموبايل حتى لو MAYOS مقفول، ومفيش حاجة في ساعات نومك.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 15,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'kind_push',
    titleEn: 'Reminders in your voice, never blame',
    sentenceEn: "Pick Gentle, Buddy or Strict. If a workout doesn't happen you get a 20-minute option or Tomorrow, at most 3 nudges a week, and a streak shield saves a busy week.",
    titleAr: 'تذكيرات بأسلوبك، من غير لوم',
    sentenceAr: 'اختار هادي أو صاحبك أو حازم. لو التمرينة متعملتش هيجيلك اختيار 20 دقيقة أو بكرة، 3 تنبيهات في الأسبوع بالكتير، ودرع الستريك بيحمي أسبوعك الزحمة.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 15,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'web_sources',
    titleEn: 'The assistant checks the web — with sources',
    sentenceEn:
        "Ask about a machine MAYOS doesn't know or a food price: the assistant can search the web and always shows its sources under the answer.",
    titleAr: 'المساعد بيدوّر على النت — وبالمصادر',
    sentenceAr:
        'اسأله عن جهاز مش في المكتبة أو عن سعر أكل: المساعد ممكن يدوّر على النت، ويعرض مصادره تحت الإجابة دايمًا.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 14,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat-photos',
    titleEn: 'Photos in chat',
    sentenceEn:
        'Attach a photo of a meal, a food label, a machine, a cardio screen or an InBody sheet, and your assistant reads it. Check the numbers on the card, then save them to your Food log, your workout or Progress.',
    titleAr: 'صور في الشات',
    sentenceAr:
        'ابعت صورة أكلة أو ليبل أكل أو جهاز أو شاشة كارديو أو ورقة InBody، والمساعد يقراها. راجع الأرقام في الكارت، وبعدين احفظها في سجل الأكل أو تمرينك أو التقدم.',
    target: 'chat_photos',
    location: TourRouteLocation(chatPath),
    release: 13,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'budget_nutrition',
    titleEn: 'Make your Nutrition plan cheaper',
    sentenceEn:
        'Ask the assistant for a cheaper plan or to swap one food for another in chat: it uses your prices, keeps your calories and macros, and shows the change before anything saves.',
    titleAr: 'خلّي خطة الأكل أرخص',
    sentenceAr:
        'اطلب من المساعد خطة أرخص أو تبديل أكلة بأكلة تانية في الشات: بيستخدم أسعارك، ويحافظ على سعراتك وماكروزك، وبيوريك التغيير قبل أي حفظ.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 13,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'supplements',
    titleEn: 'Supplements and water reminders',
    sentenceEn: 'Add the supplements you take, tick them each day and get a reminder at their times; water reminders come every 1 to 3 hours, and no reminder fires in your Sleep hours.',
    titleAr: 'المكملات وتذكير الماية',
    sentenceAr: 'ضيف المكملات اللي بتاخدها، وعلّم عليها كل يوم، وهيجيلك تذكير في مواعيدها؛ وتذكير الماية كل ساعة لـ 3 ساعات، ومفيش أي تذكير في ساعات نومك.',
    target: 'supplements',
    location: TourShellTabLocation(tabIndex: 2),
    release: 13,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'food_profile',
    titleEn: 'Food profile',
    sentenceEn:
        'Tap a food in your meals to see its full name, nutrition per 100 g and for your portion, usual portions, price with its source, and the foods that can replace it; set your own price or swap it from there.',
    titleAr: 'ملف الأكلة',
    sentenceAr:
        'دوس على أي أكلة في وجباتك تشوف اسمها كامل، وقيمها لكل 100 جرام ولحصتك، والحصص المعتادة، وسعرها ومصدره، والأكلات اللي ممكن تبدلها بيها؛ وتقدر تحط سعرك أو تبدلها من هناك.',
    target: 'food_profile',
    location: TourShellTabLocation(tabIndex: 2),
    release: 13,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'meal_part_hints',
    titleEn: 'Meals say what each food is for',
    sentenceEn: 'Each food in your meals shows its part: Protein, Carb, Fat or Fibers; tap i for what kcal, P, C and F mean, the table fits your screen, and Swap shows your search results first.',
    titleAr: 'الوجبات بتقولك كل أكلة بتاعة إيه',
    sentenceAr: 'كل أكلة في وجباتك مكتوب تحتها نوعها: بروتين أو نشويات أو دهون أو ألياف؛ دوس i عشان تعرف يعني إيه kcal و P و C و F، والجدول بقى على قد الشاشة، والتبديل بيعرض نتايج البحث الأول.',
    target: 'meal_part_hints',
    location: TourShellTabLocation(tabIndex: 2),
    release: 13,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'chat_one_word_changes',
    titleEn: 'Change your program with one word',
    sentenceEn: 'When the assistant suggests a swap or writes out your own program, answer yes or tap Yes and it is done; no message to copy. You can also select and copy any chat text.',
    titleAr: 'غيّر برنامجك بكلمة واحدة',
    sentenceAr: 'لما المساعد يقترح تبديل تمرين أو يكتبلك برنامجك، رد بـ آه أو دوس آه ويتنفّذ؛ من غير رسالة تنسخها. وتقدر كمان تحدد وتنسخ أي كلام في الشات.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 12,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'player_facts',
    titleEn: 'Your assistant talks like a gym buddy',
    sentenceEn: 'It talks the way you write, uses your name and asks before remembering something lasting, like your work shifts; see or change both in Settings.',
    titleAr: 'المساعد بقى بيكلمك زي صاحبك في الجيم',
    sentenceAr: 'بيكلمك بنفس طريقتك، وبيناديك باسمك، وبيسألك قبل ما يفتكر معلومة ثابتة عنك زي مواعيد شغلك؛ وتقدر تشوف ده وتغيّره من الإعدادات.',
    target: 'player_facts',
    location: TourRouteLocation(settingsPath),
    release: 12,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'new_look',
    titleEn: 'A new look',
    sentenceEn: 'New red-on-charcoal colours, a new logo and clearer headings; everything else stays where it was.',
    titleAr: 'شكل جديد',
    sentenceAr: 'ألوان جديدة بالأحمر على الفحمي، وشعار جديد وعناوين أوضح؛ وكل شيء آخر في مكانه.',
    target: 'brand_mayos',
    location: TourShellTabLocation(tabIndex: 0),
    audience: 'lifter',
    release: 11,
  ),
  FeatureEntry(
    id: 'rebuild_nutrition_chat',
    titleEn: 'Rebuild your Nutrition plan from chat',
    sentenceEn: 'Ask the assistant to rebuild your Nutrition plan: it shows your new targets from your current profile and changes nothing until you say yes.',
    titleAr: 'أعد بناء خطة التغذية عبر المحادثة',
    sentenceAr: 'اطلب من المساعد إعادة بناء خطة التغذية: يعرض أهدافك الجديدة حسب بياناتك الحالية ولا يغيّر شيئًا حتى توافق.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 10,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'android_offline_reminders',
    titleEn: 'Workout reminders on Android',
    sentenceEn: 'Turn on workout reminders in Settings on Android: they arrive on your training days at your time, outside quiet hours, even offline.',
    titleAr: 'تذكيرات التدريب على أندرويد',
    sentenceAr: 'شغّل تذكيرات التدريب من الإعدادات على أندرويد: تصلك في أيام تدريبك في الوقت الذي تختاره، خارج ساعات الهدوء، حتى دون اتصال.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 9,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'meal_switch_reasons',
    titleEn: 'Why planned meals are off',
    sentenceEn: "When planned meals can't be built, the Meals switch stays off and says what is missing: your targets, reviewed Staple foods or practical portions.",
    titleAr: 'سبب إيقاف الوجبات المخططة',
    sentenceAr: 'عندما يتعذر إنشاء الوجبات المخططة، يبقى مفتاح الوجبات متوقفًا ويوضح ما ينقص: أهدافك، أو أطعمة أساسية معتمدة، أو حصص عملية.',
    target: 'meal_setup',
    location: TourShellTabLocation(tabIndex: 2),
    release: 9,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'one_row_of_working_sets',
    titleEn: 'One row of working sets',
    sentenceEn: 'New programs give each exercise one row of working sets, and an exercise trained before a related compound stops 2 reps short of failure.',
    titleAr: 'صف واحد من المجموعات الأساسية',
    sentenceAr: 'البرامج الجديدة تعطي كل تمرين صفًا واحدًا من المجموعات الأساسية، والتمرين الذي يسبق تمرينًا مركبًا لنفس العضلة يتوقف قبل الفشل بتكرارين.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 9,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'program_edit_keeps_changes',
    titleEn: 'Day edits that keep your changes',
    sentenceEn: "Give each exercise 1 to 4 sets when you edit a day, and if a change can't be saved, your edits stay open with the exercise named.",
    titleAr: 'تعديلات اليوم تحتفظ بتغييراتك',
    sentenceAr: 'اختر من مجموعة واحدة إلى أربع مجموعات لكل تمرين عند تعديل اليوم، وإذا تعذّر حفظ تغيير تبقى تعديلاتك مفتوحة مع اسم التمرين.',
    target: 'whats_new_add_exercises',
    location: TourShellTabLocation(tabIndex: 1),
    release: 9,
    audience: 'lifter',
    requiresProgramControl: true,
  ),
  FeatureEntry(
    id: 'exercise_alternatives',
    titleEn: 'Alternatives and a preview before you swap',
    sentenceEn: 'Open an exercise to see its Alternatives tab, and preview any exercise in the swap list before you use it.',
    titleAr: 'البدائل ومعاينة قبل التبديل',
    sentenceAr: 'افتح تمرينًا لترى تبويب البدائل، وعاين أي تمرين في قائمة التبديل قبل أن تستخدمه.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 9,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'reverse_curl_forearms',
    titleEn: 'Reverse curls for forearms',
    sentenceEn: 'New programs start forearm work with a reverse curl, and reverse curls now count as forearm work, not biceps.',
    titleAr: 'الكيرل العكسي للساعدين',
    sentenceAr: 'البرامج الجديدة تبدأ تمارين الساعدين بالكيرل العكسي، ويُحسب الكيرل العكسي الآن تمرينًا للساعدين وليس للعضلة ذات الرأسين.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 9,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'xp_ranks',
    titleEn: 'XP, ranks and your weekly streak',
    sentenceEn: 'Earn XP for training the way your plan says, climb from Rookie to Legend, and keep a weekly streak with one workout a week.',
    titleAr: 'XP والرتب وسلسلتك الأسبوعية',
    sentenceAr: 'اكسب XP عندما تتدرب كما تقول خطتك، وارتقِ من مبتدئ إلى أسطورة، وحافظ على سلسلتك الأسبوعية بتمرين واحد في الأسبوع.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 8,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'simpler_home',
    titleEn: 'A simpler Home',
    sentenceEn: "Home now opens on today's session, with your last workout to share and short Nutrition, Program, weekly sets and PR summaries below.",
    titleAr: 'رئيسية أبسط',
    sentenceAr: 'تبدأ الرئيسية الآن بحصة اليوم، مع آخر تمرين لمشاركته، وملخصات قصيرة للتغذية والبرنامج ومجموعات الأسبوع والأرقام القياسية.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 8,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'ai_assistant_tab',
    titleEn: 'AI Assistant in the bottom bar',
    sentenceEn: 'Open the AI Assistant from the middle of the bottom bar; Checkpoint reviews now wait in Progress, marked with a dot.',
    titleAr: 'المساعد الذكي في الشريط السفلي',
    sentenceAr: 'افتح المساعد الذكي من منتصف الشريط السفلي؛ ومراجعات محطات التقدم تنتظرك الآن في التقدم مع نقطة تنبيه.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 8,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'web_push',
    titleEn: 'Encouragement when it suits you',
    sentenceEn: 'Turn on training reminders, alerts and coach updates in the installed web app, with quiet hours you choose.',
    titleAr: 'تشجيع في الوقت المناسب لك',
    sentenceAr: 'شغّل تذكيرات التدريب والتنبيهات وتحديثات المدرب في تطبيق الويب المثبّت، مع ساعات هدوء تختارها.',
    target: 'push_notifications',
    location: TourRouteLocation(playerNotificationsPath),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'cable_y_raise_demo',
    titleEn: 'Cable Y-Raise demo',
    sentenceEn: 'See a still image and animated demo of the Cable Y-Raise.',
    titleAr: 'عرض Cable Y-Raise',
    sentenceAr: 'شاهد صورة ثابتة وصورة متحركة توضّحان تمرين Cable Y-Raise.',
    target: 'exercise_demo_media',
    location: TourRouteLocation('$exerciseDetailPath/mayos:3'),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'isolation_first_order',
    titleEn: 'A clearer exercise order',
    sentenceEn:
        'When a day allows, up to two isolation sets may come before a later compound for the same muscle; the main lift stays first in the day.',
    titleAr: 'ترتيب أوضح للتمارين',
    sentenceAr:
        'عندما يسمح اليوم، قد تسبق مجموعتا عزل على الأكثر تمرينًا مركبًا لاحقًا للعضلة نفسها؛ ويظل تمرين القوة الأساسي أولًا في اليوم.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 7,
    audience: 'lifter',
    requiresProgramControl: true,
  ),
  FeatureEntry(
    id: 'assistant_feedback',
    titleEn: 'Rate assistant replies',
    sentenceEn:
        'Tap 👍 or 👎 under an assistant reply, add what went wrong from the '
        'menu, or report a reply so the team reviews it; your vote or report '
        'is private and hides a reported reply until you show it again.',
    titleAr: 'قيّم إجابات المساعد',
    sentenceAr:
        'اضغط 👍 أو 👎 تحت إجابة المساعد، وبيّن الخطأ من القائمة، أو أبلغ عن '
        'إجابة ليراجعها الفريق؛ تقييمك وإبلاغك خاصان، وتُخفى الإجابة المُبلّغ '
        'عنها حتى تعرضها مجددًا.',
    target: 'assistant_feedback_vote_buttons',
    location: TourRouteLocation(chatPath),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_exercise_lookup',
    titleEn: 'Search exercises by the name you know',
    sentenceEn:
        'Search by nicknames, singular or plural forms, and common spelling variations; choose from close matches when a name could mean more than one exercise.',
    titleAr: 'ابحث عن التمرين بالاسم الذي تعرفه',
    sentenceAr:
        'ابحث بالأسماء البديلة والمفرد والجمع واختلافات الكتابة الشائعة، واختر من الخيارات الأقرب عندما يحتمل الاسم أكثر من تمرين.',
    target: 'whats_new_assistant_why',
    location: TourRouteLocation(chatPath),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'offline_start',
    titleEn: 'Open your saved training offline',
    sentenceEn:
        'After opening the installed app online once, reopen it without a '
        'connection to view saved Home, Program, workout targets and Nutrition '
        'data. During startup, a localized banner distinguishes a connection '
        'problem from a MAYOS service problem.',
    titleAr: 'افتح بيانات تدريبك المحفوظة دون اتصال',
    sentenceAr:
        'بعد فتح التطبيق المثبّت عبر الإنترنت مرة واحدة، أعد فتحه دون اتصال '
        'للاطّلاع على بيانات الرئيسية والبرنامج التدريبي وأهداف التمرين والتغذية '
        'المحفوظة. توضّح رسالة منفصلة أثناء البدء ما إذا كانت هناك مشكلة '
        'في الاتصال أو مشكلة في MAYOS.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_volume',
    titleEn: 'Ask about training volume',
    sentenceEn:
        'Ask about weekly sets for lats, traps and other main muscle groups '
        'using each exercise’s credits, logged volume, and clearly labelled '
        'estimates with their basis.',
    titleAr: 'اسأل عن مجموعات التدريب',
    sentenceAr:
        'اسأل عن مجموعات اللاتس (الظهر العريض) والترابيس والمجموعات العضلية '
        'الرئيسية الأخرى، مع رصيد كل تمرين والحجم المسجل والتقديرات المعلّمة '
        'مع أساس حسابها.',
    target: 'whats_new_assistant_why',
    location: TourRouteLocation(chatPath),
    release: 6,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'set_effort',
    titleEn: 'Ease into each exercise',
    sentenceEn: 'New generated programs start each exercise with more reps in reserve when it has multiple sets; follow the RIR on each row.',
    titleAr: 'ابدأ كل تمرين بجهد أخف',
    sentenceAr: 'تبدأ البرامج التدريبية الجديدة كل تمرين بتكرارات أكثر في الاحتياط عند وجود عدة مجموعات؛ اتبع RIR في كل صف.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 6,
    audience: 'lifter',
    requiresProgramControl: true,
  ),
  FeatureEntry(
    id: 'home',
    titleEn: 'Home',
    sentenceEn: 'See your next workout and start training.',
    titleAr: 'الرئيسية',
    sentenceAr: 'اطّلع على تمرينك التالي وابدأ التدريب.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'program',
    titleEn: 'Program',
    sentenceEn: 'Edit a day, add exercises, or Replace a movement.',
    titleAr: 'البرنامج التدريبي',
    sentenceAr: 'عدّل يومًا، وأضف تمارين، أو استبدل حركة بخيار آخر.',
    target: 'program',
    location: TourShellTabLocation(tabIndex: 1),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant',
    titleEn: 'Assistant',
    sentenceEn: 'Ask about your Program days, Exercises and working sets, program changes or recent food; profile answers use only the facts your question needs.',
    titleAr: 'المساعد',
    sentenceAr: 'اسأل عن أيام برنامجك التدريبي وتمارينه ومجموعاته، أو تغييرات برنامجك، أو طعامك مؤخرًا؛ وتستخدم إجابات الملف الشخصي البيانات المطلوبة لسؤالك فقط.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'nutrition',
    titleEn: 'Nutrition',
    sentenceEn:
        'Review each day’s calories, meals and Food log, log water and Nutrition adherence together, and open Targets beside the date for your goals and weight. Setup uses your sign-up answers, so it only asks about your daily activity and health.',
    titleAr: 'التغذية',
    sentenceAr:
        'راجع سعرات كل يوم ووجباته وسجل الطعام، وسجّل الماء والالتزام الغذائي معًا، وافتح الأهداف بجانب التاريخ لمراجعة أهدافك ووزنك. ويستخدم الإعداد إجاباتك عند التسجيل، فيسألك فقط عن نشاطك اليومي وصحتك.',
    target: 'nutrition',
    location: TourShellTabLocation(tabIndex: 2),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'food_log',
    titleEn: 'Food log',
    sentenceEn: 'Search foods and Egyptian dishes such as koshari, mahshi or halawa in English or Arabic, log grams or local portions, Quick add calories and Macros, create a Personal food, or copy a meal from yesterday; your Nutrition adherence is worked out after each day unless you answer yourself.',
    titleAr: 'سجل الطعام',
    sentenceAr: 'ابحث عن الأطعمة والأكلات المصرية مثل الكشري والمحشي والحلاوة بالعربي أو الإنجليزي، وسجّلها بالجرام أو بالحصة المحلية، أو استخدم الإضافة السريعة، أو أنشئ طعامًا خاصًا، أو انسخ وجبة من أمس، ويُحسب التزامك الغذائي بعد نهاية اليوم ما لم تُجب بنفسك.',
    target: 'food_log',
    location: TourShellTabLocation(tabIndex: 2),
    release: 5,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'meal_setup',
    titleEn: 'Meal setup and Food restrictions',
    sentenceEn:
        'Meals are on by default and shown in a day table with calories, protein, carbs and fat; choose Meal slots and training time, use Log beside meal names and Swap beside food names or request a Coach swap, and keep today’s meals in Food log history as soon as Meal setup is saved; snacks use fruit, nuts and breakfast proteins, Swap offers foods for the same part of the meal, and allergies you set keep foods that contain them out of generated meals and the Swap list.',
    titleAr: 'إعداد الوجبات والقيود الغذائية',
    sentenceAr:
        'تُفعَّل الوجبات افتراضيًا وتظهر في جدول اليوم مع السعرات والبروتين والكربوهيدرات والدهون؛ حدّد عدد الوجبات ووقت التدريب، واستخدم التسجيل بجوار اسم الوجبة والتبديل بجوار اسم الطعام أو اطلب من مدربك التبديل، وتُحفظ وجبات اليوم في سجل الطعام بمجرد حفظ إعداد الوجبات؛ وتتكون الوجبات الخفيفة من الفاكهة والمكسرات وبروتينات الإفطار، ويعرض التبديل أطعمة من نفس جزء الوجبة، والحساسية التي تحددها تستبعد الأطعمة التي تحتويها من الوجبات وقائمة التبديل.',
    target: 'meal_setup',
    location: TourShellTabLocation(tabIndex: 2),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'food_swap_requests',
    titleEn: 'Food swap requests',
    sentenceEn:
        'Ask your coach to swap a food in your Nutrition plan, and open request history from Targets or the Feature guide to see each status and reply.',
    titleAr: 'طلبات تبديل الطعام',
    sentenceAr:
        'اطلب من مدربك تبديل طعام في خطة التغذية، وافتح سجل الطلبات من الأهداف أو دليل الميزات لمتابعة حالة كل طلب ورد المدرب.',
    target: 'food_swap_requests',
    location: TourRouteLocation(foodSwapRequestsPath),
    release: 6,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_meals',
    titleEn: 'Ask about planned meals',
    sentenceEn: 'Ask the assistant to explain your planned meals or suggest which food to swap, then use the swap action in Nutrition or send your coach a Food swap request.',
    titleAr: 'اسأل عن وجباتك المخططة',
    sentenceAr: 'اطلب من المساعد شرح وجباتك المخططة أو اقتراح طعام لتبديله، ثم استخدم إجراء تبديل الطعام في التغذية أو أرسل طلب تبديل إلى مدربك.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 6,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_personal_logs',
    titleEn: 'Ask about your Cardio and Nutrition logs',
    sentenceEn:
        'Ask about saved Cardio and Nutrition records for a day or recent period, including what you ate and the Nutrition targets saved for those days.',
    titleAr: 'اسأل عن سجل الكارديو والتغذية',
    sentenceAr:
        'اسأل عن سجل الكارديو والتغذية ليوم أو فترة قريبة، وأكلك، وأهداف التغذية المحفوظة لتلك الأيام.',
    target: 'assistant',
    location: TourShellTabLocation(tabIndex: 0),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'progress',
    titleEn: 'Progress',
    sentenceEn:
        'Explore your charts, including logged volume by main muscle group '
        'using each exercise’s credits, and review Checkpoint feedback.',
    titleAr: 'التقدم',
    sentenceAr:
        'تابع مخططاتك، ومنها الحجم المسجل حسب المجموعة العضلية الرئيسية ورصيد '
        'كل تمرين، وراجع ملاحظات محطات التقدم.',
    target: 'progress',
    location: TourShellTabLocation(tabIndex: 3),
    release: 6,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'profile',
    titleEn: 'Profile',
    sentenceEn: 'Review Weak points, Movements to avoid, and equipment in Profile; '
        'change language in Settings.',
    titleAr: 'الملف الشخصي',
    sentenceAr: 'راجع نقاط الضعف والحركات التي يجب تجنبها والمعدات في الملف الشخصي، '
        'وغيّر اللغة من الإعدادات.',
    target: 'profile',
    location: TourRouteLocation(profilePath),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'feature_guide',
    titleEn: 'Feature guide',
    sentenceEn: 'Find the Feature guide and replay this Tour from Profile.',
    titleAr: 'دليل الميزات',
    sentenceAr: 'افتح دليل الميزات أو أعد الجولة من الملف الشخصي.',
    target: 'feature_guide',
    location: TourRouteLocation(profilePath),
    release: 0,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'brand-mayos',
    titleEn: 'MYOS is now MAYOS',
    sentenceEn: "Same app, same training — we're now called MAYOS.",
    titleAr: 'MYOS أصبح MAYOS',
    sentenceAr: 'نفس التطبيق ونفس التدريب، أصبح اسمنا الآن MAYOS.',
    target: 'brand_mayos',
    location: TourShellTabLocation(tabIndex: 0),
    release: 2,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'duration_check',
    titleEn: 'Workout duration check',
    sentenceEn: 'Confirm or correct an unusually short or long workout duration before saving.',
    titleAr: 'تأكيد مدة الحصة',
    sentenceAr: 'أكّد مدة الحصة أو صححها إذا كانت أقصر أو أطول من المعتاد قبل حفظها.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: kReleaseDurationCheck,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'workout_share_card',
    titleEn: 'Share workout card',
    sentenceEn: 'Preview your dated workout card, then share or save it.',
    titleAr: 'مشاركة بطاقة الحصة',
    sentenceAr: 'عاين بطاقة تمرينك بتاريخها، ثم شاركها أو احفظها.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: kReleaseShareCard,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'pr_celebration',
    titleEn: 'Personal record celebration',
    sentenceEn: 'See your personal record celebration after you finish a workout.',
    titleAr: 'الاحتفال برقم قياسي شخصي',
    sentenceAr: 'شاهد احتفالك برقم قياسي شخصي بعد إنهاء الحصة.',
    target: 'home',
    location: TourShellTabLocation(tabIndex: 0),
    release: kReleasePrCelebration,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'weak_points',
    titleEn: 'Weak points',
    sentenceEn: 'Choose up to two muscles, including lats, traps and rear delts, for Focus work in your Training program; muscles in the same main group share credited Focus volume, forearms and adductors retain their extra work, and Volume reviews combine shared exercise changes within weekly limits.',
    titleAr: 'نقاط الضعف',
    sentenceAr: 'اختر حتى عضلتين، ومنها اللاتس والترابيس والأكتاف الخلفية، ليركز عليها برنامجك التدريبي؛ وتشترك العضلات في المجموعة الرئيسية نفسها في حجم التركيز المحتسب، ويحتفظ الساعد والعضلات المقربة بتمارينهما الإضافية، وتجمع مراجعات مجموعات التدريب تغييرات التمارين المشتركة ضمن الحدود الأسبوعية.',
    target: 'whats_new_weak_points',
    location: TourRouteLocation(profilePath),
    release: 7,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'assistant_why',
    titleEn: 'Ask the assistant why',
    sentenceEn: 'Ask why an exercise or training decision is in your program, or bring up something you told the assistant in an older chat.',
    titleAr: 'اسأل المساعد عن السبب',
    sentenceAr: 'اسأل عن سبب وجود تمرين أو قرار تدريبي في برنامجك التدريبي، أو اذكر شيئًا قلته للمساعد في محادثة سابقة.',
    target: 'whats_new_assistant_why',
    location: TourRouteLocation(chatPath),
    release: 1,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'add_exercises',
    titleEn: 'Add exercises in the Program tab',
    sentenceEn: 'Add exercises to a training day from the Program tab.',
    titleAr: 'أضف تمارين من تبويب البرنامج',
    sentenceAr: 'أضف تمارين إلى يوم تدريبي من تبويب البرنامج.',
    target: 'whats_new_add_exercises',
    location: TourShellTabLocation(tabIndex: 1),
    release: 1,
    audience: 'lifter',
    requiresProgramControl: true,
  ),
  FeatureEntry(
    id: 'edit_program_chat',
    titleEn: 'Edit your program from chat',
    sentenceEn:
        'Tell the assistant to swap an exercise by name or make another supported change to your Training program; if it asks which exercise you mean, answer with a word or a number. A full rebuild shows the new program first and changes nothing until you say yes.',
    titleAr: 'عدّل برنامجك عبر المحادثة',
    sentenceAr: 'اطلب من المساعد تبديل تمرين بالاسم أو إجراء تغيير آخر يدعمه في برنامجك التدريبي، وإذا سألك عن التمرين المقصود فأجب بكلمة أو رقم. وإعادة بناء البرنامج بالكامل تعرض البرنامج الجديد أولًا ولا تغيّر شيئًا حتى توافق.',
    target: 'whats_new_edit_program_chat',
    location: TourRouteLocation(chatPath),
    release: 1,
    audience: 'lifter',
  ),
  FeatureEntry(
    id: 'movements_to_avoid',
    titleEn: 'Movements to avoid',
    sentenceEn: 'Choose movements your Training program should avoid.',
    titleAr: 'حركات يجب تجنبها',
    sentenceAr: 'اختر الحركات التي يجب أن يتجنبها برنامجك التدريبي.',
    target: 'whats_new_movements_to_avoid',
    location: TourRouteLocation(profilePath),
    release: 1,
    audience: 'lifter',
  ),
];

final Provider<List<FeatureEntry>> featureEntriesProvider =
    Provider<List<FeatureEntry>>((ref) => featureList);

class ProgramFeatureAvailability {
  const ProgramFeatureAvailability({this.accountId, this.playerControlsProgram});

  final String? accountId;
  final bool? playerControlsProgram;
}

final StateProvider<ProgramFeatureAvailability> programFeatureAvailabilityProvider =
    StateProvider<ProgramFeatureAvailability>(
        (ref) => const ProgramFeatureAvailability());

bool isFeatureAvailableForAccount(
  FeatureEntry entry,
  String? accountId,
  ProgramFeatureAvailability availability,
) =>
    !entry.requiresProgramControl ||
    (availability.accountId == accountId &&
        availability.playerControlsProgram == true);
