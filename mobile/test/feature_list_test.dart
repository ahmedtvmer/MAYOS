import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/display_language/catalog.dart';
import 'package:mayos_mobile/src/features/player/tour/feature_list.dart';
import 'package:mayos_mobile/src/features/player/tour/tab_guides.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_targets.dart';
import 'package:mayos_mobile/src/router.dart';

Set<String> _registeredTargetIds() {
  final Directory lib = Directory('lib');
  final RegExp registrations = RegExp(
    r'TourTarget\s*\([\s\S]*?\bid\s*:\s*([\s\S]*?)\bchild\s*:',
  );
  final RegExp literals = RegExp("['\"]([^'\"]+)['\"]");
  final Set<String> ids = <String>{};
  for (final FileSystemEntity entity in lib.listSync(recursive: true)) {
    if (entity is! File || !entity.path.endsWith('.dart')) continue;
    final String source = entity.readAsStringSync();
    for (final RegExpMatch registration in registrations.allMatches(source)) {
      for (final RegExpMatch literal in
          literals.allMatches(registration.group(1)!)) {
        ids.add(literal.group(1)!);
      }
    }
  }
  return ids;
}

void main() {
  test('Feature list check reports entries missing Arabic copy', () {
    final List<String> errors = validateFeatureEntries(
      <FeatureEntry>[
        FeatureEntry(
          id: 'missing_arabic',
          titleEn: 'Feature',
          sentenceEn: 'A feature sentence.',
          titleAr: '   ',
          sentenceAr: 'جملة الميزة.',
          target: 'home',
          location: const TourShellTabLocation(tabIndex: 0),
          release: 0,
          audience: 'lifter',
        ),
      ],
      validTargetIds: <String>{'home'},
    );

    expect(errors, contains(contains('titleAr')));
  });

  test('MAYOS brand announcement remains in the previous release', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'brand-mayos',
    );
    expect(entry.titleEn, 'MYOS is now MAYOS');
    expect(entry.sentenceEn, "Same app, same training — we're now called MAYOS.");
    expect(entry.titleAr, 'MYOS أصبح MAYOS');
    expect(entry.sentenceAr, 'نفس التطبيق ونفس التدريب، أصبح اسمنا الآن MAYOS.');
    expect(entry.target, 'brand_mayos');
    expect(entry.release, 2);
    expect(entry.audience, 'lifter');
  });

  test('workout share card remains in release 3', () {
    expect(kReleaseShareCard, 3);
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'workout_share_card',
    );
    expect(entry.titleEn, isNotEmpty);
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceEn,
        'Preview your dated workout card, then share or save it.');
    expect(entry.sentenceAr,
        'عاين بطاقة تمرينك بتاريخها، ثم شاركها أو احفظها.');
    expect(entry.target, 'home');
    expect(entry.release, kReleaseShareCard);
    expect(entry.audience, 'lifter');
  });

  test('duration check is a Home lifter entry in release 4', () {
    expect(kReleaseDurationCheck, 4);
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'duration_check',
    );
    expect(entry.release, kReleaseDurationCheck);
    expect(currentFeatureRelease, greaterThanOrEqualTo(kReleaseDurationCheck));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'home');
  });

  test('assistant exercise search is bilingual in release 7', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'assistant_exercise_lookup',
    );
    expect(entry.titleEn, 'Search exercises by the name you know');
    expect(entry.sentenceEn, contains('nicknames'));
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.target, 'whats_new_assistant_why');
    expect(entry.location, const TourRouteLocation(chatPath));
    expect(entry.release, 7);
    expect(currentFeatureRelease, greaterThanOrEqualTo(7));
    expect(entry.audience, 'lifter');
  });

  test('every current release shows a month, not a number', () {
    for (final int release in <int>[23, currentFeatureRelease]) {
      for (final String language in <String>['en', 'ar']) {
        expect(MayosCopy(language).whatsNewRelease(release),
            isNot(endsWith(' $release')), reason: '$language $release');
      }
    }
  });

  test('the level check is a Profile entry in release 24 (#1289)', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'level_check',
    );
    expect(entry.release, 24);
    expect(entry.target, 'profile_level');
    expect(entry.location, const TourRouteLocation(profilePath));
    expect(entry.audience, 'lifter');
    // The years field and the level card share one place on Profile.
    expect(
      featureList
          .singleWhere((FeatureEntry entry) =>
              entry.id == 'profile_training_experience')
          .target,
      'profile_level',
    );
  });

  test('Food log has bilingual copy and a Nutrition target from release 5', () {
    final FeatureEntry entry = featureList.singleWhere((FeatureEntry entry) => entry.id == 'food_log');
    expect(entry.release, 5);
    expect(entry.titleEn, 'Food log');
    expect(entry.titleAr, 'سجل الطعام');
    expect(entry.sentenceEn, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.target, 'food_log');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.audience, 'lifter');
  });

  test('Cable Y-Raise demo is a bilingual exercise detail target in release 7', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'cable_y_raise_demo',
    );
    expect(entry.titleEn, 'Cable Y-Raise demo');
    expect(entry.sentenceEn,
        'See a still image and animated demo of the Cable Y-Raise.');
    expect(entry.titleAr, 'عرض Cable Y-Raise');
    expect(entry.sentenceAr,
        'شاهد صورة ثابتة وصورة متحركة توضّحان تمرين Cable Y-Raise.');
    expect(entry.target, 'exercise_demo_media');
    expect(entry.location, const TourRouteLocation('/exercise/mayos:3'));
    expect(entry.release, 7);
    expect(currentFeatureRelease, greaterThanOrEqualTo(7));
    expect(entry.audience, 'lifter');
  });

  test('Meal setup and the planned meal table are discoverable in release 7', () {
    final FeatureEntry entry = featureList.singleWhere((FeatureEntry entry) => entry.id == 'meal_setup');
    expect(entry.release, 7);
    expect(currentFeatureRelease, greaterThanOrEqualTo(7));
    expect(entry.titleEn, 'Meal setup and Food restrictions');
    expect(entry.titleAr, 'إعداد الوجبات والقيود الغذائية');
    expect(entry.sentenceEn, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.sentenceEn, contains('on by default'));
    expect(entry.sentenceEn, contains('day table'));
    expect(entry.sentenceEn, contains('Coach swap'));
    expect(entry.sentenceEn, contains('Swap beside food names'));
    expect(entry.target, 'meal_setup');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.audience, 'lifter');
  });

  test('Spec B2 swap requests and assistant meals are discoverable in release 6', () {
    final Map<String, String> targets = <String, String>{
      'food_swap_requests': 'food_swap_requests', 'assistant_meals': 'assistant',
    };
    for (final MapEntry<String, String> feature in targets.entries) {
      final FeatureEntry entry = featureList.singleWhere((FeatureEntry entry) => entry.id == feature.key);
      expect(entry.release, 6);
      expect(entry.titleEn, isNotEmpty);
      expect(entry.titleAr, isNotEmpty);
      expect(entry.sentenceEn, contains('coach'));
      expect(entry.sentenceAr, isNotEmpty);
      expect(entry.target, feature.value);
      expect(entry.location, feature.key == 'assistant_meals'
        ? const TourShellTabLocation(tabIndex: 0) : const TourRouteLocation(foodSwapRequestsPath));
      expect(entry.audience, 'lifter');
    }
  });

  test('Cardio and Nutrition logs are discoverable in release 7', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'assistant_personal_logs',
    );
    expect(entry.release, 7);
    expect(entry.titleEn, 'Ask about your Cardio and Nutrition logs');
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceEn, contains('what you ate'));
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.target, 'assistant');
    expect(entry.location, const TourShellTabLocation(tabIndex: 0));
    expect(currentFeatureRelease, greaterThanOrEqualTo(7));
    expect(entry.audience, 'lifter');
  });

  test('Log food from chat is bilingual at release 16', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'chat_food_log',
    );
    expect(entry.release, 16);
    expect(currentFeatureRelease, greaterThanOrEqualTo(16));
    expect(entry.titleEn, 'Log food from chat');
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceEn, contains('Food log'));
    expect(entry.sentenceEn, contains('Food library'));
    expect(entry.sentenceAr, contains('سجل الطعام'));
    expect(entry.sentenceAr, contains('مكتبة الأطعمة'));
    expect(entry.target, 'whats_new_edit_program_chat');
    expect(entry.location, const TourRouteLocation(chatPath));
    expect(entry.audience, 'lifter');
  });

  test('Chat answer buttons entry is bilingual in release 16', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'chat_answer_buttons',
    );
    expect(entry.release, 16);
    expect(currentFeatureRelease, greaterThanOrEqualTo(16));
    expect(entry.titleEn, isNotEmpty);
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceEn, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.target, 'whats_new_edit_program_chat');
    expect(entry.location, const TourRouteLocation(chatPath));
    expect(entry.audience, 'lifter');
  });

  test('assistant hype and Egyptian gym wording is discoverable in release 16', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'assistant_hype',
    );
    expect(entry.release, 16);
    expect(currentFeatureRelease, greaterThanOrEqualTo(16));
    expect(entry.titleEn, isNotEmpty);
    expect(entry.sentenceEn, isNotEmpty);
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
    expect(entry.target, 'whats_new_edit_program_chat');
    expect(entry.location, const TourRouteLocation(chatPath));
    expect(entry.audience, 'lifter');
  });

  test('focus_extra is bilingual in release 22 on Program', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'focus_extra',
    );
    expect(entry.release, 22);
    expect(currentFeatureRelease, greaterThanOrEqualTo(22));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'program');
    expect(entry.location, const TourShellTabLocation(tabIndex: 1));
    expect(entry.titleEn, 'See why a Focus exercise is there');
    expect(const MayosCopy('en').whatsNewRelease(22), 'December 2026');
    expect(const MayosCopy('ar').whatsNewRelease(22), 'ديسمبر 2026');
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
  });

  test('test_notification is bilingual in release 22 in Notifications', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'test_notification',
    );
    expect(entry.release, 22);
    expect(currentFeatureRelease, greaterThanOrEqualTo(22));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'push_notifications');
    expect(entry.location, const TourRouteLocation(playerNotificationsPath));
    expect(entry.titleEn, 'Send yourself a test notification');
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
  });

  test('volume_review_edits is bilingual in release 21 on Program', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'volume_review_edits',
    );
    expect(entry.release, 21);
    expect(currentFeatureRelease, greaterThanOrEqualTo(21));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'program');
    expect(entry.location, const TourShellTabLocation(tabIndex: 1));
    expect(entry.titleEn, 'Edits no longer delay your whole volume review');
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
  });

  test('home_move_workout is bilingual in release 22 on Home', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'home_move_workout',
    );
    expect(entry.release, 22);
    expect(currentFeatureRelease, greaterThanOrEqualTo(22));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'home');
    expect(entry.location, const TourShellTabLocation(tabIndex: 0));
    expect(entry.titleEn, "Move today's workout, and undo it");
    expect(
      entry.sentenceEn,
      "Busy day? Move today's workout to the next day from Home or the notification, meals included, and undo it any time that day; or tap 20 min for a short session without cardio.",
    );
    expect(entry.titleAr, 'انقل تمرين النهارده، وارجع فيها لو حبيت');
    expect(
      entry.sentenceAr,
      'يومك زحمة؟ انقل تمرين النهارده لليوم اللي بعده من الرئيسية أو من الإشعار، بوجباته، وتقدر تتراجع في أي وقت في نفس اليوم؛ أو دوس 20 دقيقة لتمرينة سريعة من غير كارديو.',
    );
  });

  test('nutrition_training_snack is bilingual in release 20 on Nutrition', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'nutrition_training_snack',
    );
    expect(entry.release, 20);
    expect(entry.audience, 'lifter');
    expect(entry.target, 'nutrition_today_swap');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.titleEn, 'A snack before evening training');
    expect(
      entry.sentenceEn,
      'With three meals a day and evening training, your training days now include a small snack about an hour before, such as a banana or dates, counted in your calories.',
    );
    expect(entry.titleAr, 'سناك قبل التمرين بالليل');
    expect(
      entry.sentenceAr,
      'لو بتاكل 3 وجبات وبتتمرن بالليل، أيام التمرين بقى فيها سناك صغير قبلها بساعة تقريبًا، زي موزة أو بلح، ومحسوب من سعراتك.',
    );
  });

  test('assistant_new_meals is bilingual in release 20 on the assistant', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'assistant_new_meals',
    );
    expect(entry.release, 20);
    expect(entry.audience, 'lifter');
    expect(entry.target, 'assistant');
    expect(entry.location, const TourShellTabLocation(tabIndex: 0));
    expect(entry.titleEn, 'Ask for different meals');
    expect(
      entry.sentenceEn,
      'Bored of your meals? Ask the assistant for a new eating plan and get different meals for the same calories and protein target. Nothing changes until you say yes.',
    );
    expect(entry.titleAr, 'اطلب وجبات مختلفة');
    expect(
      entry.sentenceAr,
      'زهقت من وجباتك؟ اطلب من المساعد خطة أكل جديدة وهتاخد وجبات مختلفة بنفس السعرات وهدف البروتين. ومفيش حاجة بتتغير غير لما توافق.',
    );
  });

  test('assistant_meal_amounts is bilingual in release 20 on the assistant', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'assistant_meal_amounts',
    );
    expect(entry.release, 20);
    expect(entry.audience, 'lifter');
    expect(entry.target, 'assistant');
    expect(entry.location, const TourShellTabLocation(tabIndex: 0));
    expect(entry.titleEn, 'Set your own meal amounts');
    expect(entry.sentenceEn, contains('nothing changes until you say yes'));
    expect(entry.titleAr, 'حدد كميات وجباتك بنفسك');
    expect(entry.sentenceAr, contains('غير لما توافق'));
  });

  test('home_notifications_card is bilingual in release 20 on Home', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'home_notifications_card',
    );
    expect(entry.release, 20);
    expect(currentFeatureRelease, greaterThanOrEqualTo(20));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'home');
    expect(entry.location, const TourShellTabLocation(tabIndex: 0));
    expect(entry.titleEn, isNotEmpty);
    expect(entry.sentenceEn, isNotEmpty);
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
  });

  test('kidney_liver_safety is bilingual in release 20 on Nutrition', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'kidney_liver_safety',
    );
    expect(entry.release, 20);
    expect(currentFeatureRelease, greaterThanOrEqualTo(20));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'nutrition');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.titleEn, 'Safer plans for kidney or liver failure');
    expect(
      entry.sentenceEn,
      "Tell MAYOS in Nutrition setup or in chat, and it waits for your doctor's daily protein number before setting targets or meals, then stays under it.",
    );
    expect(entry.titleAr, 'خطط أأمن لمرضى الكلى والكبد');
    expect(
      entry.sentenceAr,
      'قول لمايوس في إعداد التغذية أو في الشات، وهيستنى رقم البروتين اليومي من دكتورك قبل ما يحدد أهداف أو وجبات، وبعدها مش هيعدّيه.',
    );
  });

  test('nutrition_edit_meal is bilingual in release 20 on Nutrition', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'nutrition_edit_meal',
    );
    expect(entry.release, 20);
    expect(entry.audience, 'lifter');
    expect(entry.target, 'nutrition_today_swap');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.titleAr, isNotEmpty);
    expect(entry.sentenceAr, isNotEmpty);
  });

  test('nutrition_players_prices is bilingual in release 20 on Nutrition', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'nutrition_players_prices',
    );
    expect(entry.release, 20);
    expect(entry.audience, 'lifter');
    expect(entry.target, 'nutrition_today_swap');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.titleEn, 'Prices players really pay');
    expect(
      entry.sentenceEn,
      'When you set no price, MAYOS uses what at least five players paid in the last 60 days. Nobody sees your price or your name. Press See more under Weekly food cost to see every price.',
    );
    expect(entry.titleAr, 'أسعار اللاعيبة الحقيقية');
    expect(
      entry.sentenceAr,
      'لو ما حطيتش سعر، مايوس بيستخدم اللي دفعه خمس لاعيبة على الأقل في آخر 60 يوم. ومحدش بيشوف سعرك ولا اسمك. دوس شوف أكتر تحت تكلفة الأكل في الأسبوع عشان تشوف كل الأسعار.',
    );
  });

  test('nutrition_animal_protein_meals is bilingual in release 20 on Nutrition', () {
    final FeatureEntry entry = featureList.singleWhere(
      (FeatureEntry entry) => entry.id == 'nutrition_animal_protein_meals',
    );
    expect(entry.release, 20);
    expect(currentFeatureRelease, greaterThanOrEqualTo(20));
    expect(entry.audience, 'lifter');
    expect(entry.target, 'nutrition_today_swap');
    expect(entry.location, const TourShellTabLocation(tabIndex: 2));
    expect(entry.titleEn, 'Real protein in every main meal');
    expect(
      entry.sentenceEn,
      "Breakfast comes with eggs, or dairy if you don't eat eggs. Lunch and dinner come with meat, chicken, fish, eggs or dairy. Swaps keep that too.",
    );
    expect(entry.titleAr, 'بروتين حيواني في كل وجبة أساسية');
    expect(
      entry.sentenceAr,
      'الفطار فيه بيض، أو ألبان لو مش بتاكل بيض. والغدا والعشا فيهم لحمة أو فراخ أو سمك أو بيض أو ألبان. والتبديل بيحافظ على ده.',
    );
  });

  test('Feature list copy, targets, and guide targets are valid', () {
    final Set<String> targetIds = _registeredTargetIds();
    final Set<String> ids = featureList.map((FeatureEntry entry) => entry.id).toSet();

    expect(ids.length, featureList.length);
    expect(
      validateFeatureEntries(featureList, validTargetIds: targetIds),
      isEmpty,
    );
    expect(featureList.every((FeatureEntry entry) => entry.release <= currentFeatureRelease), isTrue);
    for (final TabGuide guide in tabGuides) {
      for (final GuideSpot spot in guide.spots) {
        expect(targetIds, contains(spot.target), reason: guide.id);
      }
    }
  });
}
