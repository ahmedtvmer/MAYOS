import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/coach_copy.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/nutrition_copy.dart';
import 'package:mayos_mobile/src/core/display_language/planned_meals_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/features/player/nutrition/today_meals.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';
import 'support/scroll_to_control.dart';

FakeMayosApi _fake({String username = 'safety-player'}) => FakeMayosApi()
  ..issuedToken = 'safety-token'
  ..currentUsername = username
  ..tokenValid = true
  ..gender = 'male'
  ..profileExists = true
  ..recoveryEmail = '$username@example.com';

Override _apiOverride(FakeMayosApi fake) =>
    apiClientProvider.overrideWith((ref) {
      final ApiClient client = ApiClient(
        tokens: ref.watch(tokenStoreProvider),
        baseUrl: 'http://test.local',
        adapter: fake.adapter,
        retryDelay: (_) async {},
      );
      client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
      return client;
    });

Widget _scopedApp(
  FakeMayosApi fake,
  String language, {
  required Widget home,
  double textScale = 1.0,
}) {
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  tokens.save(fake.issuedToken!);
  return ProviderScope(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      apiClientProvider.overrideWith(
        (ref) => ApiClient(
          tokens: tokens,
          baseUrl: 'http://test.local',
          adapter: fake.adapter,
        ),
      ),
      systemDisplayLanguageProvider.overrideWithValue(language),
    ],
    child: MaterialApp(
      theme: MayosTheme.lightForLanguage(language),
      builder: (BuildContext context, Widget? child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: child ?? const SizedBox.shrink(),
      ),
      home: Scaffold(body: home),
    ),
  );
}

Future<void> _pumpUntilFound(
  WidgetTester tester,
  Finder finder, {
  int attempts = 60,
}) async {
  for (int i = 0; i < attempts; i++) {
    if (finder.evaluate().isNotEmpty) {
      for (int j = 0; j < 4; j++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      return;
    }
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _pumpFullApp(
  WidgetTester tester,
  FakeMayosApi fake, {
  required String language,
  required InMemoryChatCacheStore chatStore,
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  fake.displayLanguage = language;
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save(fake.issuedToken!);
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(language),
        themeModeStoreProvider
            .overrideWithValue(InMemoryThemeModeStore(ThemeMode.light)),
        _apiOverride(fake),
        chatCacheStoreProvider.overrideWithValue(chatStore),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
        deviceTimezoneProvider
            .overrideWithValue(Future<String>.value('America/New_York')),
        deviceTimezoneOrNullProvider
            .overrideWithValue(Future<String?>.value('America/New_York')),
      ],
      child: const MayosApp(),
    ),
  );
  await _pumpUntilFound(
    tester,
    find.text(language == 'ar' ? 'الرئيسية' : 'Home'),
  );
}

void main() {
  const List<String> expectedOrder = <String>[
    'blood_pressure',
    'diabetes',
    'kidney',
    'kidney_failure',
    'liver',
    'liver_failure',
    'anemia',
    'other',
  ];

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
      'setup chips order, labels, mutual exclusion, note and request body in $language',
      (WidgetTester tester) async {
        final NutritionCopy copy = NutritionCopy(language);
        final FakeMayosApi fake = _fake()
          ..nutritionState = <String, dynamic>{
            'state': 'not_started',
            'targets': null,
          };
        await tester.pumpWidget(
          _scopedApp(fake, language, home: const NutritionTab()),
        );
        await tester.pumpAndSettle();

        final Finder conditionCheckbox = find.text(copy.condition);
        await scrollToControl(tester, conditionCheckbox);
        await tester.tap(conditionCheckbox);
        await tester.pumpAndSettle();

        final Wrap chipsWrap = tester.widget<Wrap>(
          find.descendant(
            of: find.byKey(const Key('nutrition_condition_choices')),
            matching: find.byType(Wrap),
          ),
        );
        expect(
          chipsWrap.children.map((Widget w) => w.key).toList(),
          <Key>[for (final String k in expectedOrder) Key('nutrition_condition_$k')],
        );

        expect(
          find.text(language == 'ar' ? 'مشكلة في الكلى' : 'Kidney problem'),
          findsOneWidget,
        );
        expect(
          find.text(
            language == 'ar'
                ? 'فشل كلوي أو غسيل كلى'
                : 'Kidney failure or dialysis',
          ),
          findsOneWidget,
        );
        expect(
          find.text(language == 'ar' ? 'مشكلة في الكبد' : 'Liver problem'),
          findsOneWidget,
        );
        expect(
          find.text(
            language == 'ar'
                ? 'فشل كبدي أو تليف كبد'
                : 'Liver failure or cirrhosis',
          ),
          findsOneWidget,
        );
        expect(
          find.byKey(const Key('nutrition_failure_protein_note')),
          findsNothing,
        );

        FilterChip chip(String key) =>
            tester.widget<FilterChip>(find.byKey(Key('nutrition_condition_$key')));

        // Mild kidney -> failure kidney clears mild and shows the note.
        await scrollToControl(
          tester,
          find.byKey(const Key('nutrition_condition_kidney')),
        );
        await tester.tap(find.byKey(const Key('nutrition_condition_kidney')));
        await tester.pumpAndSettle();
        expect(chip('kidney').selected, isTrue);
        expect(
          find.byKey(const Key('nutrition_failure_protein_note')),
          findsNothing,
        );

        await scrollToControl(
          tester,
          find.byKey(const Key('nutrition_condition_kidney_failure')),
        );
        await tester.tap(
          find.byKey(const Key('nutrition_condition_kidney_failure')),
        );
        await tester.pumpAndSettle();
        expect(chip('kidney_failure').selected, isTrue);
        expect(chip('kidney').selected, isFalse);
        expect(find.text(copy.failureProteinNote), findsOneWidget);

        // Mild kidney clears failure kidney and hides the note.
        await tester.tap(find.byKey(const Key('nutrition_condition_kidney')));
        await tester.pumpAndSettle();
        expect(chip('kidney').selected, isTrue);
        expect(chip('kidney_failure').selected, isFalse);
        expect(
          find.byKey(const Key('nutrition_failure_protein_note')),
          findsNothing,
        );

        // Liver <-> liver_failure mutual exclusion in both directions.
        await scrollToControl(
          tester,
          find.byKey(const Key('nutrition_condition_liver')),
        );
        await tester.tap(find.byKey(const Key('nutrition_condition_liver')));
        await tester.pumpAndSettle();
        expect(chip('liver').selected, isTrue);

        await scrollToControl(
          tester,
          find.byKey(const Key('nutrition_condition_liver_failure')),
        );
        await tester.tap(
          find.byKey(const Key('nutrition_condition_liver_failure')),
        );
        await tester.pumpAndSettle();
        expect(chip('liver_failure').selected, isTrue);
        expect(chip('liver').selected, isFalse);
        expect(find.text(copy.failureProteinNote), findsOneWidget);

        await tester.tap(find.byKey(const Key('nutrition_condition_liver')));
        await tester.pumpAndSettle();
        expect(chip('liver').selected, isTrue);
        expect(chip('liver_failure').selected, isFalse);
        expect(
          find.byKey(const Key('nutrition_failure_protein_note')),
          findsNothing,
        );

        // Pick kidney_failure and submit: conditions includes it, medical_condition is false.
        await tester.tap(find.byKey(const Key('nutrition_condition_liver')));
        await tester.pumpAndSettle();
        await tester.tap(
          find.byKey(const Key('nutrition_condition_kidney_failure')),
        );
        await tester.pumpAndSettle();
        expect(find.text(copy.failureProteinNote), findsOneWidget);

        final Finder submit = find.byKey(const Key('food_log_entry_point'));
        await scrollToControl(tester, submit);
        await tester.tap(submit);
        await tester.pumpAndSettle();

        final Map<String, dynamic> screening =
            fake.lastNutritionSetupBody!['screening'] as Map<String, dynamic>;
        expect(screening['medical_condition'], isFalse);
        expect(screening['conditions'], <String>['kidney_failure']);
      },
    );

    testWidgets(
      'setup chips and failure note render without overflow at 320 px and text scale 2.0 ($language)',
      (WidgetTester tester) async {
        tester.view.physicalSize = const Size(320, 568);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final NutritionCopy copy = NutritionCopy(language);
        final FakeMayosApi fake = _fake()
          ..nutritionState = <String, dynamic>{
            'state': 'not_started',
            'targets': null,
          };
        await tester.pumpWidget(
          _scopedApp(
            fake,
            language,
            textScale: 2.0,
            home: const NutritionTab(),
          ),
        );
        await tester.pumpAndSettle();

        await scrollToControl(tester, find.text(copy.condition));
        await tester.tap(find.text(copy.condition));
        await tester.pumpAndSettle();

        await scrollToControl(
          tester,
          find.byKey(const Key('nutrition_condition_kidney_failure')),
        );
        await tester.tap(
          find.byKey(const Key('nutrition_condition_kidney_failure')),
        );
        await tester.pumpAndSettle();

        expect(find.text(copy.failureProteinNote), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'doctor_number_missing button prefills chat with cursor at end and sends nothing ($language)',
      (WidgetTester tester) async {
        final NutritionCopy copy = NutritionCopy(language);
        final InMemoryChatCacheStore chatStore = InMemoryChatCacheStore();
        await chatStore.writeDisclosureAccepted('account-safety-player');
        final FakeMayosApi fake = _fake()
          ..nutritionState = <String, dynamic>{
            'state': 'blocked',
            'blocked_reason': 'doctor_number_missing',
            'targets': null,
          };

        await _pumpFullApp(tester, fake, language: language, chatStore: chatStore);
        await tester.tap(find.byKey(const ValueKey<String>('player.nav.nutrition')));
        await _pumpUntilFound(
          tester,
          find.byKey(const Key('nutrition_blocked_action')),
        );
        await tester.tap(find.byKey(const Key('nutrition_blocked_action')));
        await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));

        final TextField composer =
            tester.widget<TextField>(find.byKey(const Key('chat_composer')));
        final String expectedPrefill = language == 'ar'
            ? 'رقم البروتين اليومي من دكتوري هو '
            : "My doctor's daily protein number is ";
        expect(copy.doctorNumberChatPrefill, expectedPrefill);
        expect(composer.controller!.text, expectedPrefill);
        expect(composer.controller!.text.endsWith(' '), isTrue);
        expect(
          composer.controller!.selection,
          TextSelection.collapsed(offset: expectedPrefill.length),
        );
        expect(fake.chatHistory, isEmpty);
      },
    );

    testWidgets(
      'TodayMeals shows protein_limit notice without overflow at 320 px and text scale 2.0 ($language)',
      (WidgetTester tester) async {
        tester.view.physicalSize = const Size(320, 568);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        final FakeMayosApi fake = _fake();
        fake.plannedMealsState = <String, dynamic>{
          ...fake.plannedMealsState,
          'status': 'unavailable',
          'reason': 'protein_limit',
          'enabled': true,
          'can_enable': true,
          'author': 'Player',
        };
        final PlannedMealsCopy copy = PlannedMealsCopy(language);
        await tester.pumpWidget(
          _scopedApp(
            fake,
            language,
            textScale: 2.0,
            home: SingleChildScrollView(
              child: TodayMeals(onLogged: () {}),
            ),
          ),
        );
        await tester.pumpAndSettle();

        expect(find.text(copy.proteinLimit), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  test('CoachCopy healthConditionName formats kidney_failure and liver_failure in en and ar', () {
    const CoachCopy en = CoachCopy('en');
    const CoachCopy ar = CoachCopy('ar');
    expect(en.healthConditionName('kidney_failure'), 'kidney failure or dialysis');
    expect(en.healthConditionName('liver_failure'), 'liver failure or cirrhosis');
    expect(ar.healthConditionName('kidney_failure'), 'فشل كلوي أو غسيل كلى');
    expect(ar.healthConditionName('liver_failure'), 'فشل كبدي أو تليف كبد');
  });
}
