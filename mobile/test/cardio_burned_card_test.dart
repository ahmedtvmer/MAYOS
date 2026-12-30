import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/display_language/food_log_copy.dart';
import 'package:mayos_mobile/src/core/food_log_models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/cardio_burned_card.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'support/fake_mayos_api.dart';

const Map<String, String> _planned = <String, String>{
  'en': 'Already counted in your target, so eat as planned.',
  'ar': 'محسوبة في هدفك من الأول، فكمّل أكلك عادي.',
};
const Map<String, String> _extra = <String, String>{
  'en': "You did more than planned, so today's target went up by 93 kcal.",
  'ar': 'عملت أكتر من المطلوب، فهدف النهارده زاد 93 سعرة.',
};

void main() {
  setUp(CardioBurnedCard.resetSeen);

  for (final String language in <String>['en', 'ar']) {
    testWidgets('$language Nutrition has no cardio card without cardio',
        (WidgetTester tester) async {
      await _openTab(tester, language, burned: 0, added: 0);
      expect(find.byType(CardioBurnedCard), findsNothing);
    });

    testWidgets('$language planned cardio is shown as already counted',
        (WidgetTester tester) async {
      await _openTab(tester, language, burned: 233, added: 0);
      expect(find.text('~233'), findsOneWidget);
      expect(find.text(_planned[language]!), findsOneWidget);
      expect(find.text(_extra[language]!), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('$language extra cardio says how much the target went up',
        (WidgetTester tester) async {
      await _openTab(tester, language, burned: 420, added: 93);
      expect(find.text('~420'), findsOneWidget);
      expect(find.text(_extra[language]!), findsOneWidget);
      expect(find.text(_planned[language]!), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('saving a workout brings the card to an open Nutrition tab',
      (WidgetTester tester) async {
    final FakeMayosApi fake = await _openTab(tester, 'en', burned: 0, added: 0);
    expect(find.byType(CardioBurnedCard), findsNothing);

    // Planned cardio: the target itself does not change.
    fake.nutritionState = <String, dynamic>{
      ...fake.nutritionState,
      'cardio_burned_kcal': 233,
    };
    await ProviderScope.containerOf(tester.element(find.byType(NutritionTab)))
        .read(_saveWorkoutProvider)();
    await tester.pumpAndSettle();
    expect(find.text('~233'), findsOneWidget);
  });

  testWidgets('the number counts up once, then stays still',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_day()));
    expect(find.text('~0'), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('~0'), findsNothing);
    expect(find.text('~233'), findsNothing);
    await tester.pumpAndSettle();
    expect(find.text('~233'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(_card(_day()));
    expect(find.text('~233'), findsOneWidget);
  });

  testWidgets('cardio saved while the tab is hidden counts up when it is seen',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_day(), visible: false));
    await tester.pump(const Duration(seconds: 3));
    expect(find.text('~0'), findsOneWidget);
    await tester.pumpWidget(_card(_day()));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('~0'), findsNothing);
    expect(find.text('~233'), findsNothing);
    await tester.pumpAndSettle();
    expect(find.text('~233'), findsOneWidget);
  });

  testWidgets('reduce motion shows the number at once',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_day(), reduceMotion: true));
    expect(find.text('~233'), findsOneWidget);
  });

  testWidgets('machines are named once and their minutes added',
      (WidgetTester tester) async {
    await tester.pumpWidget(_card(_day(entries: <Map<String, dynamic>>[
      <String, dynamic>{'machine': 'treadmill', 'minutes': 15},
      <String, dynamic>{'machine': 'treadmill', 'minutes': 10},
      <String, dynamic>{'machine': 'bike', 'minutes': 20},
    ])));
    await tester.pumpAndSettle();
    expect(find.text('Treadmill + Bike · 45 min'), findsOneWidget);
  });

  testWidgets('a past day does not say today', (WidgetTester tester) async {
    await tester.pumpWidget(_card(_day(date: '2026-11-04')));
    await tester.pumpAndSettle();
    expect(find.text('Cardio burned'), findsOneWidget);
    expect(find.text('Already counted in your target.'), findsOneWidget);
  });
}

FoodLogDay _day({
  String date = '2026-11-05',
  List<Map<String, dynamic>> entries = const <Map<String, dynamic>>[
    <String, dynamic>{'machine': 'treadmill', 'minutes': 25},
  ],
}) =>
    FoodLogDay.fromJson(<String, dynamic>{
      'date': date,
      'today': '2026-11-05',
      'editable': true,
      'entries': <dynamic>[],
      'totals': <String, dynamic>{},
      'targets': <String, dynamic>{'calories': 2510},
      'cardio_burned_kcal': 233,
      'cardio_adjustment_kcal': 0,
      'cardio_entries': entries,
    });

Widget _card(FoodLogDay day, {bool visible = true, bool reduceMotion = false}) =>
    MaterialApp(
      theme: MayosTheme.light,
      home: Builder(
        builder: (BuildContext context) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(disableAnimations: reduceMotion),
          child: TickerMode(
            enabled: visible,
            child: Scaffold(
                body: CardioBurnedCard(
                    day: day, copy: const FoodLogCopy('en'))),
          ),
        ),
      ),
    );

Future<FakeMayosApi> _openTab(WidgetTester tester, String language,
    {required int burned, required int added}) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'cardio-token'
    ..tokenValid = true
    ..currentUsername = 'cardio-player'
    ..cardioEntries = <Map<String, dynamic>>[
      if (burned > 0) <String, dynamic>{'machine': 'treadmill', 'minutes': 25},
    ]
    ..nutritionState = <String, dynamic>{
      'state': 'ready',
      'goal': 'lose',
      'daily_activity': 'mostly_sitting',
      'cardio_burned_kcal': burned,
      'cardio_adjustment_kcal': added,
      'targets': <String, dynamic>{
        'calories': 2510 + added,
        'protein_g': 180,
        'carbs_g': 260,
        'fat_g': 80,
      },
    };
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('cardio-token');
  await tester.pumpWidget(ProviderScope(
    overrides: <Override>[
      apiClientProvider.overrideWith((ref) => ApiClient(
          tokens: tokens, baseUrl: 'http://test.local', adapter: fake.adapter)),
      systemDisplayLanguageProvider.overrideWithValue(language),
    ],
    child: MaterialApp(
        theme: MayosTheme.light, home: const Scaffold(body: NutritionTab())),
  ));
  await tester.pumpAndSettle();
  return fake;
}

final Provider<Future<void> Function()> _saveWorkoutProvider =
    Provider<Future<void> Function()>((ref) =>
        () => acceptWorkoutCommit(ref, 'account', const <String, dynamic>{}));
