import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/meal_offer_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/meal_offer_card.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

const MealOfferCopy _en = MealOfferCopy('en');

FakeMayosApi _fake({bool offered = true}) => FakeMayosApi()
  ..issuedToken = 'offer-token'
  ..tokenValid = true
  ..mealOfferState = <String, dynamic>{
    'offered': offered, 'plan_version_id': offered ? 7 : null,
  }
  ..nutritionState = <String, dynamic>{
    'state': 'ready',
    'goal': 'maintain',
    'targets': <String, dynamic>{
      'calories': 2000, 'protein_g': 150, 'carbs_g': 220, 'fat_g': 60,
    },
    'adherence_days': <Map<String, dynamic>>[],
  };

Future<void> _open(WidgetTester tester, FakeMayosApi fake) async {
  tester.view.physicalSize = const Size(360, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(ProviderScope(
    overrides: <Override>[
      apiClientProvider.overrideWith((ref) => ApiClient(
            tokens: InMemoryTokenStore()..save('offer-token'),
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          )),
      systemDisplayLanguageProvider.overrideWithValue('en'),
    ],
    child: MaterialApp(
        theme: MayosTheme.lightForLanguage('en'),
        home: const Scaffold(body: NutritionTab())),
  ));
  await tester.pumpAndSettle();
}

Future<void> _tap(WidgetTester tester, String key) async {
  await tester.ensureVisible(find.byKey(Key(key)));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(Key(key)));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('no offer shows no card', (WidgetTester tester) async {
    await _open(tester, _fake(offered: false));
    expect(find.byKey(const Key('meal_offer_card')), findsNothing);
  });

  testWidgets('a yes makes new meals and reloads them', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    await _open(tester, fake);
    expect(find.text(_en.swapsChange), findsOneWidget);
    final int before = fake.plannedMealsRequests;
    await _tap(tester, 'meal_offer_accept');
    expect(fake.mealOfferAnswers, <Map<String, dynamic>>[
      <String, dynamic>{'accept': true, 'plan_version_id': 7},
    ]);
    expect(find.byKey(const Key('meal_offer_card')), findsNothing);
    expect(fake.plannedMealsRequests, greaterThan(before));
  });

  testWidgets('a no keeps the meals and closes the card', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    await _open(tester, fake);
    final int before = fake.plannedMealsRequests;
    await _tap(tester, 'meal_offer_keep');
    expect(fake.mealOfferAnswers.single['accept'], isFalse);
    expect(find.byKey(const Key('meal_offer_card')), findsNothing);
    expect(fake.plannedMealsRequests, before);
  });

  testWidgets('no better day says the meals stay', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..mealOfferHandler = (_) => const FakeResponse(409, <String, dynamic>{
            'detail': 'No better meals.',
            'message_code': 'meal_offer.unavailable.v1',
          });
    await _open(tester, fake);
    await _tap(tester, 'meal_offer_accept');
    expect(find.text(_en.kept), findsOneWidget);
    await _tap(tester, 'meal_offer_ok');
    expect(find.byKey(const Key('meal_offer_card')), findsNothing);
  });

  testWidgets('a failed yes keeps the question for another try', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..mealOfferHandler = (_) =>
          const FakeResponse(503, <String, dynamic>{'detail': 'Try later.'});
    await _open(tester, fake);
    await _tap(tester, 'meal_offer_accept');
    expect(find.byType(SnackBar), findsOneWidget);
    expect(find.text(_en.question), findsOneWidget);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('every stage fits a small phone with large text in $language',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(320, 640);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      for (final MealOfferStage stage in MealOfferStage.values) {
        await tester.pumpWidget(MaterialApp(
          theme: MayosTheme.lightForLanguage(language),
          builder: (BuildContext context, Widget? child) => MediaQuery(
              data: MediaQuery.of(context)
                  .copyWith(textScaler: const TextScaler.linear(2)),
              child: Directionality(
                  textDirection:
                      language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
                  child: child!)),
          home: Scaffold(
              body: SingleChildScrollView(
                  child: MealOfferCard(
                      stage: stage,
                      copy: MealOfferCopy(language),
                      onAnswer: (_) {},
                      onClose: () {}))),
        ));
        expect(tester.takeException(), isNull, reason: '$stage');
      }
    });
  }
}
