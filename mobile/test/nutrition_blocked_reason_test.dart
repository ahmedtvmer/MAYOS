import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/nutrition_copy.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_markdown.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/nutrition/nutrition_tab.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

FakeMayosApi _fake({String username = 'nutrition-player'}) => FakeMayosApi()
  ..issuedToken = 'nutrition-token'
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

Widget _nutritionApp(
  FakeMayosApi fake,
  String language, {
  ThemeMode themeMode = ThemeMode.light,
  double textScale = 1.0,
  Widget? home,
}) {
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  tokens.save(fake.issuedToken!);
  return ProviderScope(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      apiClientProvider.overrideWith((ref) => ApiClient(
            tokens: tokens,
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          )),
      systemDisplayLanguageProvider.overrideWithValue(language),
    ],
    child: MaterialApp(
      theme: themeMode == ThemeMode.dark
          ? MayosTheme.darkForLanguage(language)
          : MayosTheme.lightForLanguage(language),
      builder: (BuildContext context, Widget? child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: child ?? const SizedBox.shrink(),
      ),
      home: Scaffold(body: home ?? const NutritionTab()),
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

Finder _chatMarkdown(String source) => find.byWidgetPredicate(
      (Widget widget) => widget is MayosMarkdown && widget.source == source,
    );

Future<void> _pumpFullApp(
  WidgetTester tester,
  FakeMayosApi fake, {
  required String language,
  InMemoryChatCacheStore? chatStore,
  Key? scopeKey,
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
      key: scopeKey,
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(language),
        themeModeStoreProvider
            .overrideWithValue(InMemoryThemeModeStore(ThemeMode.light)),
        _apiOverride(fake),
        chatCacheStoreProvider
            .overrideWithValue(chatStore ?? InMemoryChatCacheStore()),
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
  for (final String language in <String>['en', 'ar']) {
    testWidgets('shows each blocked_reason and fallbacks in $language',
        (WidgetTester tester) async {
      final NutritionCopy copy = NutritionCopy(language);

      // 1. doctor_number_missing
      final FakeMayosApi missingNumber = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'doctor_number_missing',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(missingNumber, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.blockedTitle('doctor_number_missing')!),
          findsOneWidget);
      expect(
          find.text(copy.blockedBody('doctor_number_missing')!), findsOneWidget);
      expect(find.text(copy.blockedActionLabel('doctor_number_missing')!),
          findsOneWidget);
      final Directionality dir =
          tester.widget(find.byType(Directionality).last);
      expect(
        dir.textDirection,
        language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
      );

      // 2. plan_above_doctor_number
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi planAbove = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'plan_above_doctor_number',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(planAbove, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.blockedTitle('plan_above_doctor_number')!),
          findsOneWidget);
      expect(find.text(copy.blockedBody('plan_above_doctor_number')!),
          findsOneWidget);
      expect(find.text(copy.blockedActionLabel('plan_above_doctor_number')!),
          findsOneWidget);

      // 3. coach_plan_above_doctor_number (no button)
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi coachAbove = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'coach_plan_above_doctor_number',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(coachAbove, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.blockedTitle('coach_plan_above_doctor_number')!),
          findsOneWidget);
      expect(find.text(copy.blockedBody('coach_plan_above_doctor_number')!),
          findsOneWidget);
      expect(find.byKey(const Key('nutrition_blocked_action')), findsNothing);
      expect(find.byType(FilledButton), findsNothing);

      // 4. screening -> dietitian copy, no button
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi screening = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'screening',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(screening, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.dietitian), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);

      // 5. under_18 -> under18 copy, no button
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi minor = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'under_18',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(minor, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.under18), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);

      // 6. unknown reason -> dietitian fallback, no button
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi unknown = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'future_unknown_reason',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(unknown, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.dietitian), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);

      // 7. missing reason -> dietitian fallback, no button
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi missing = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'targets': null,
        };
      await tester.pumpWidget(_nutritionApp(missing, language));
      await tester.pumpAndSettle();
      expect(find.text(copy.dietitian), findsOneWidget);
      expect(find.byType(FilledButton), findsNothing);
    });
  }

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
        'blocked buttons open chat with right prefill, never auto-send, keep existing draft, and reload after rebuild ($language)',
        (WidgetTester tester) async {
      final NutritionCopy copy = NutritionCopy(language);
      final InMemoryChatCacheStore chatStore = InMemoryChatCacheStore();
      await chatStore.writeDisclosureAccepted('account-nutrition-player');

      // A. doctor_number_missing -> opens chat with doctor number prefill, cursor at end, sends nothing.
      final FakeMayosApi missingFake = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'doctor_number_missing',
          'targets': null,
        };
      await _pumpFullApp(tester, missingFake,
          language: language, chatStore: chatStore, scopeKey: UniqueKey());
      // Home tile shows the non-contradicting blocked title, not "Set Nutrition targets".
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('home.nutritionToday')));
      expect(find.text(copy.blockedTitle('doctor_number_missing')!),
          findsOneWidget);
      await tester.tap(find.byKey(const ValueKey<String>('player.nav.nutrition')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('nutrition_blocked_action')));
      await tester.tap(find.byKey(const Key('nutrition_blocked_action')));
      await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
      TextField composer() =>
          tester.widget<TextField>(find.byKey(const Key('chat_composer')));
      expect(composer().controller!.text, copy.doctorNumberChatPrefill);
      expect(
        composer().controller!.selection,
        TextSelection.collapsed(offset: copy.doctorNumberChatPrefill.length),
      );
      expect(missingFake.chatHistory, isEmpty);

      // B. plan_above_doctor_number -> opens chat with rebuild prefill, sends nothing,
      //    keeps an existing draft, and reloads Nutrition after nutrition_updated.
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi rebuildFake = _fake()
        ..chatNutritionUpdated = true
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'plan_above_doctor_number',
          'targets': null,
        };
      await _pumpFullApp(tester, rebuildFake,
          language: language, chatStore: chatStore, scopeKey: UniqueKey());
      await tester.tap(find.byKey(const ValueKey<String>('player.nav.nutrition')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('nutrition_blocked_action')));
      await tester.tap(find.byKey(const Key('nutrition_blocked_action')));
      await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
      expect(composer().controller!.text, copy.rebuildPlanChatPrefill);
      expect(rebuildFake.chatHistory, isEmpty);

      // An existing draft in the composer is never overwritten by a prefill.
      composer().controller!.text = 'my existing draft';
      final ProviderContainer container = ProviderScope.containerOf(
        tester.element(find.byKey(const Key('chat_composer'))),
      );
      container.read(chatComposerPrefillProvider.notifier).state =
          copy.rebuildPlanChatPrefill;
      await tester.pump();
      expect(composer().controller!.text, 'my existing draft');

      // Player sends the rebuild request -> server replies with nutrition_updated: true
      // -> coming back to Nutrition shows the reloaded ready plan.
      rebuildFake.nutritionState = <String, dynamic>{
        'state': 'ready',
        'goal': 'maintain',
        'targets': <String, dynamic>{
          'calories': 2000,
          'protein_g': 60,
          'carbs_g': 290,
          'fat_g': 67,
        },
      };
      await tester.enterText(
          find.byKey(const Key('chat_composer')), copy.rebuildPlanChatPrefill);
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
      expect(container.read(playerNutritionRevisionProvider), 1);

      GoRouter.of(tester.element(find.byKey(const Key('chat_composer')))).pop();
      await _pumpUntilFound(tester, find.byKey(const Key('nutrition_day_list')));
      expect(find.byKey(const Key('nutrition_blocked_card')), findsNothing);
    });
  }

  testWidgets(
      'text scale 2.0 on 320-wide screen and dark mode render without overflow',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(320, 568);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    for (final String language in <String>['en', 'ar']) {
      final NutritionCopy copy = NutritionCopy(language);
      final FakeMayosApi fake = _fake()
        ..nutritionState = <String, dynamic>{
          'state': 'blocked',
          'blocked_reason': 'plan_above_doctor_number',
          'targets': null,
        };
      await tester.pumpWidget(
        _nutritionApp(
          fake,
          language,
          themeMode: ThemeMode.dark,
          textScale: 2.0,
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text(copy.blockedTitle('plan_above_doctor_number')!),
          findsOneWidget);
      expect(find.byKey(const Key('nutrition_blocked_action')), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });
}
