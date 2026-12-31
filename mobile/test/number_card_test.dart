import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/nutrition/number_card.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

class _Store extends NumberCardStore {
  bool wasSeen = false;

  @override
  Future<bool> seen(String accountId) async => wasSeen;

  @override
  Future<void> markSeen(String accountId) async => wasSeen = true;
}

const Map<String, dynamic> _steps = <String, dynamic>{
  'case': 'floor',
  'title': 'How we got your number',
  'steps': <Map<String, dynamic>>[
    <String, dynamic>{'label': 'Your body at rest', 'value': '1,284 kcal', 'reason': 'Rest reason.'},
    <String, dynamic>{'label': 'With your day and training', 'value': 'about 1,700 kcal', 'reason': 'Day reason.'},
    <String, dynamic>{'label': 'Your target', 'value': '1,290 kcal', 'reason': 'Target reason.'},
  ],
  'text': null,
  'note': 'Safe minimum note.',
  'cardio': 'Extra cardio line.',
  'estimate': 'Starting estimate line.',
};

Map<String, dynamic> _state(Map<String, dynamic>? explanation) => <String, dynamic>{
      'state': 'ready', 'goal': 'lose', 'intensity': 'moderate',
      'daily_activity': 'mostly_sitting',
      'targets': <String, dynamic>{'calories': 1290, 'protein_g': 124,
        'carbs_g': 86, 'fat_g': 50, 'fiber_g': 18, 'water_ml': 2250},
      'explanation': explanation == null ? null : <String, dynamic>{
        'en': explanation,
        'ar': <String, dynamic>{...explanation, 'title': 'حسبنا رقمك إزاي؟'},
      },
    };

Future<void> _pump(WidgetTester tester, Map<String, dynamic>? explanation,
    _Store store, {String language = 'en', double textScale = 1,
    bool targetsOnly = true}) async {
  tester.view.physicalSize = const Size(390, 1600);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'number-token'
    ..currentUsername = 'number-player'
    ..tokenValid = true
    ..displayLanguage = language
    ..gender = 'female'
    ..profileExists = true
    ..nutritionState = _state(explanation);
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('number-token');
  final ProviderContainer container = ProviderContainer(overrides: <Override>[
    apiClientProvider.overrideWith((ref) => ApiClient(
        tokens: tokens, baseUrl: 'http://test.local', adapter: fake.adapter)),
    tokenStoreProvider.overrideWithValue(tokens),
    systemDisplayLanguageProvider.overrideWithValue(language),
    numberCardStoreProvider.overrideWithValue(store),
  ]);
  addTearDown(container.dispose);
  await tester.runAsync(
      () => container.read(authControllerProvider.notifier).initialize());
  expect(container.read(authControllerProvider).isAuthenticated, isTrue);
  await tester.pumpWidget(UncontrolledProviderScope(
    container: container,
    child: MaterialApp(
      theme: MayosTheme.darkForLanguage(language),
      builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context).copyWith(textScaler: TextScaler.linear(textScale)),
          child: child!),
      home: Scaffold(body: NutritionTab(targetsOnly: targetsOnly)),
    ),
  ));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues(<String, String>{}));

  testWidgets('opens the first time, and stays closed after that', (WidgetTester tester) async {
    final _Store store = _Store();
    await _pump(tester, _steps, store);
    expect(find.text('Your body at rest'), findsOneWidget);
    expect(find.text('about 1,700 kcal'), findsOneWidget);
    expect(find.text('Safe minimum note.'), findsOneWidget);
    expect(find.text('Extra cardio line.'), findsOneWidget);
    expect(find.text('Starting estimate line.'), findsOneWidget);
    expect(store.wasSeen, isTrue);

    await tester.pumpWidget(const SizedBox());
    await _pump(tester, _steps, store);
    expect(find.text('How we got your number'), findsOneWidget);
    expect(find.text('Your body at rest'), findsNothing);
    await tester.tap(find.byKey(const Key('number_card_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Your body at rest'), findsOneWidget);
  });

  testWidgets('shows one sentence and no steps when a Coach set the targets', (WidgetTester tester) async {
    await _pump(tester, <String, dynamic>{'case': 'coach', 'title': 'How we got your number',
      'steps': <dynamic>[], 'text': 'Your Coach set these targets for you.'}, _Store());
    expect(find.text('Your Coach set these targets for you.'), findsOneWidget);
    expect(find.text('Your body at rest'), findsNothing);
  });

  testWidgets('has no card when the server sends no explanation', (WidgetTester tester) async {
    await _pump(tester, null, _Store());
    expect(find.text('1290'), findsOneWidget);
    expect(find.byKey(const Key('number_card_toggle')), findsNothing);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('$language: Nutrition links to the card, already open', (WidgetTester tester) async {
      // Opened before, so only the link opens it.
      await _pump(tester, _steps, _Store()..wasSeen = true,
          language: language, targetsOnly: false);
      expect(find.byType(NumberCard), findsNothing);
      expect(find.text(language == 'ar' ? 'حسبنا رقمك إزاي؟' : 'How we got your number'), findsOneWidget);
      expect(tester.getSize(find.byKey(const Key('number_card_link'))).height, greaterThanOrEqualTo(48));
      await tester.tap(find.byKey(const Key('number_card_link')));
      await tester.pumpAndSettle();
      expect(find.byType(NumberCard), findsOneWidget);
      expect(find.text('Your body at rest'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('has no link when there is no card', (WidgetTester tester) async {
    await _pump(tester, null, _Store(), targetsOnly: false);
    expect(find.byKey(const Key('nutrition_targets')), findsOneWidget);
    expect(find.byKey(const Key('number_card_link')), findsNothing);
  });

  testWidgets('has no link on a past day', (WidgetTester tester) async {
    await _pump(tester, _steps, _Store(), targetsOnly: false);
    await tester.tap(find.byTooltip('Previous day'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('nutrition_targets')), findsOneWidget);
    expect(find.byKey(const Key('number_card_link')), findsNothing);
  });

  testWidgets('fits in Arabic at a large text size', (WidgetTester tester) async {
    await _pump(tester, _steps, _Store(),
        language: 'ar', textScale: 2);
    // Large text pushes the card below the screen, where it isn't built yet.
    final Finder list = find.descendant(
        of: find.byKey(const Key('nutrition_targets_list')),
        matching: find.byType(Scrollable)).first;
    await tester.scrollUntilVisible(
        find.byKey(const Key('number_card_toggle')), 200, scrollable: list);
    await tester.pumpAndSettle();
    expect(find.text('حسبنا رقمك إزاي؟'), findsOneWidget);
    for (final String line in <String>['Your body at rest',
        'With your day and training', 'about 1,700 kcal', 'Target reason.',
        'Extra cardio line.', 'Safe minimum note.', 'Starting estimate line.']) {
      await tester.scrollUntilVisible(find.text(line), 200, scrollable: list);
      expect(find.text(line), findsOneWidget);
    }
    expect(tester.takeException(), isNull);
  });
}
