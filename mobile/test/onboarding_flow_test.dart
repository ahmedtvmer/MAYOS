import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/connectivity_message.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/rest_alert_permission_prompt_store.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_button.dart';
import 'package:mayos_mobile/src/core/ui/mayos_choice_card.dart';
import 'package:mayos_mobile/src/core/ui/mayos_player_column.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/onboarding/onboarding_screen.dart';
import 'package:mayos_mobile/src/features/player/onboarding/onboarding_widgets.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_controller.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_analytics_client.dart';
import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';
import 'support/fake_rest_alert_permission_access.dart';
import 'support/fake_tour_seen_retry_store.dart';

const Map<String, Object> _requiredAnswers = <String, Object>{
  'gender': 'female',
  'proportions': 'long_legs',
  'age': 29,
  'height_cm': 168.0,
  'weight_kg': 64.5,
  'training_age_years': 3.0,
  'current_goal': 'build glutes and legs',
  'long_term_goal': 'stronger and more muscular',
  'weekly_frequency': 4,
  'equipment_access': 'Commercial gym',
  'injuries_or_limitations': 'None',
  'stress_and_sleep': 'moderate stress, 7 hours sleep',
};

FakeMayosApi _fake({bool acknowledged = false}) {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.profileExists = false;
  fake.intakeDisclosureAcknowledged = acknowledged;
  return fake;
}

typedef _OnboardingViewport = ({
  Size size,
  ThemeMode mode,
  double textScale,
});

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder,
    {int attempts = 60}) async {
  for (int i = 0; i < attempts; i++) {
    if (finder.evaluate().isNotEmpty) {
      for (int j = 0; j < 4; j++) {
        await tester.pump(const Duration(milliseconds: 50));
      }
      return;
    }
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Override _apiOverride(FakeMayosApi fake) {
  return apiClientProvider.overrideWith((ref) {
    final ApiClient client = ApiClient(
      tokens: ref.watch(tokenStoreProvider),
      baseUrl: 'http://test.local',
      adapter: fake.adapter,
      retryDelay: (_) async {},
    );
    client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
    client.onAccountDeleted = ref.watch(accountDeletedEventsProvider).signal;
    return client;
  });
}

Future<InMemoryTokenStore> _signedInTokens() async {
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  return tokens;
}

Future<void> _pumpOnboarding(
  WidgetTester tester,
  FakeMayosApi fake, {
  FakeAnalyticsClient? analytics,
  Size size = const Size(393, 852),
  ThemeMode mode = ThemeMode.light,
  double textScale = 1.0,
  String languageCode = 'en',
}) async {
  await _mountOnboarding(
    tester,
    fake,
    viewport: (size: size, mode: mode, textScale: textScale),
    languageCode: languageCode,
    analytics: analytics,
  );
  await _pumpUntilFound(tester, find.byType(OnboardingScaffold));
}

Future<void> _mountOnboarding(
  WidgetTester tester,
  FakeMayosApi fake, {
  FakeAnalyticsClient? analytics,
  _OnboardingViewport? viewport,
  String languageCode = 'en',
}) async {
  final _OnboardingViewport view = viewport ??
      (
        size: const Size(393, 852),
        mode: ThemeMode.light,
        textScale: 1.0,
      );
  final Size size = view.size;
  final double textScale = view.textScale;
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  if (textScale != 1.0) {
    tester.platformDispatcher.textScaleFactorTestValue = textScale;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  }
  final InMemoryTokenStore tokens = await _signedInTokens();
  final FakeAnalyticsClient fakeAnalytics = analytics ?? FakeAnalyticsClient();
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        analyticsClientProvider.overrideWithValue(fakeAnalytics),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        _apiOverride(fake),
      ],
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: MayosTheme.light,
        darkTheme: MayosTheme.dark,
        themeMode: view.mode,
        locale: Locale(languageCode),
        supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const OnboardingScreen(),
      ),
    ),
  );
}

void _expectDesktopPlayerColumn(WidgetTester tester) {
  final Rect column = tester.getRect(
    find.byKey(MayosPlayerColumn.contentKey),
  );
  expect(column.width, 480);
  expect(column.center.dx, 640);
}

Future<void> _tapAndFind(WidgetTester tester, Finder tap, Finder next) async {
  await tester.tap(tap);
  await tester.pump(const Duration(milliseconds: 50));
  await _pumpUntilFound(tester, next);
  // Let the shared step transition (220ms) finish before asserting on the
  // settled screen, so the outgoing step is disposed.
  await tester.pump(const Duration(milliseconds: 260));
}

bool _continueEnabled(WidgetTester tester) {
  final MayosButton button = tester.widget<MayosButton>(
    find.byKey(const Key('onboarding_continue')),
  );
  return button.onPressed != null;
}

/// Walks every field from the gender step through to the review screen.
Future<void> _answerAll(WidgetTester tester,
    {bool skipRepPreference = false}) async {
  await _tapAndFind(tester, find.byKey(const Key('gender_option_female')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('proportions_option_long_legs')));
  await _tapAndFind(
      tester,
      find.byKey(const Key('proportions_option_long_legs')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('age_increment')));
  await _tapAndFind(tester, find.byKey(const Key('age_increment')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('height_cm_increment')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('weight_kg_increment')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('target_weight_kg_direct_toggle')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_skip')),
      find.byKey(const Key('training_age_years_increment')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('current_goal_input')));
  await _tapAndFind(tester, find.byKey(const Key('current_goal_example_0')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('long_term_goal_input')));
  await _tapAndFind(tester, find.byKey(const Key('long_term_goal_example_0')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('weekly_frequency_option_4')));
  await _tapAndFind(tester, find.byKey(const Key('weekly_frequency_option_4')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('equipment_access_option_Commercial gym')));
  await _tapAndFind(
      tester,
      find.byKey(const Key('equipment_access_option_Commercial gym')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('injuries_or_limitations_input')));
  await _tapAndFind(
      tester,
      find.byKey(const Key('injuries_or_limitations_example_0')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('stress_and_sleep_input')));
  await _tapAndFind(tester, find.byKey(const Key('stress_and_sleep_example_0')),
      find.byKey(const Key('onboarding_continue')));
  await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('rep_preference_option_balanced')));
  if (skipRepPreference) {
    await _tapAndFind(tester, find.byKey(const Key('onboarding_skip')),
        find.byKey(const Key('onboarding_weak_point_glutes')));
    await _tapAndFind(tester, find.byKey(const Key('onboarding_skip')),
        find.byKey(const Key('onboarding_confirm')));
  } else {
    await _tapAndFind(
        tester,
        find.byKey(const Key('rep_preference_option_balanced')),
        find.byKey(const Key('onboarding_continue')));
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('onboarding_weak_point_glutes')));
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_glutes'),
    )).selected, isTrue);
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('onboarding_confirm')));
  }
}

/// Only the step views, in order (#92); other onboarding events are left out.
List<Object?> _viewed(FakeAnalyticsClient analytics) => analytics.events
    .where((Map<String, Object> e) => e['event'] == 'onboarding_step_viewed')
    .map((Map<String, Object> e) => e['properties'])
    .toList();

List<Map<String, Object>> _eventsNamed(
        FakeAnalyticsClient analytics, String name) =>
    analytics.events
        .where((Map<String, Object> e) => e['event'] == name)
        .toList();

void main() {
  testWidgets('an accepted answer reports its step and whole seconds (#1041)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);

    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_disclosure_continue')),
      find.byKey(const Key('gender_option_female')),
    );
    await _tapAndFind(
      tester,
      find.byKey(const Key('gender_option_female')),
      find.byKey(const Key('onboarding_continue')),
    );
    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('proportions_option_long_legs')),
    );

    final List<Map<String, Object>> completed =
        _eventsNamed(analytics, 'onboarding_step_completed');
    expect(completed.map((e) => (e['properties']! as Map)['step']),
        <String>['disclosure', 'gender']);
    for (final Map<String, Object> event in completed) {
      final Map properties = event['properties']! as Map;
      expect(properties.keys.toSet(), <String>{'step', 'seconds_on_step'});
      expect(properties['seconds_on_step'], isA<int>());
      expect(properties['seconds_on_step'] as int, greaterThanOrEqualTo(0));
    }
    // Only identifiers and a time: never the answer itself.
    expect(analytics.events.toString(), isNot(contains('female')));
  });

  testWidgets('a skipped optional question still counts as completed (#1041)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    await _answerAll(tester, skipRepPreference: true);
    expect(
      _eventsNamed(analytics, 'onboarding_step_completed')
          .map((e) => (e['properties']! as Map)['step']),
      contains('rep_preference'),
    );
    expect(_eventsNamed(analytics, 'onboarding_step_error'), isEmpty);
  });

  testWidgets('a refused answer reports a server error, then completes (#1041)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(
          <String, Object>{'gender': 'female', 'proportions': 'balanced'});
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    fake.intakeRejectField = 'age';

    await _tapAndFind(tester, find.byKey(const Key('age_direct_toggle')),
        find.byKey(const Key('age_input')));
    await tester.enterText(find.byKey(const Key('age_input')), '29');
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.text(fake.intakeRejectMessage));
    expect(
      _eventsNamed(analytics, 'onboarding_step_error')
          .map((e) => e['properties']),
      <Map<String, String>>[
        <String, String>{'step': 'age', 'error_kind': 'server'},
      ],
    );
    expect(_eventsNamed(analytics, 'onboarding_step_completed'), isEmpty);

    fake.intakeRejectField = null;
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('height_cm_input')));
    expect(
      _eventsNamed(analytics, 'onboarding_step_completed')
          .map((e) => (e['properties']! as Map)['step']),
      <String>['age'],
    );
  });

  testWidgets('an offline answer reports an offline error (#1041)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(<String, Object>{
        'gender': 'female',
        'proportions': 'balanced',
        'age': 30,
        'height_cm': 175.0,
        'weight_kg': 75.0,
        'training_age_years': 2.0,
      });
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    fake.failOffline('PUT', '/onboarding/intake/answers/current_goal');
    await _tapAndFind(tester, find.byKey(const Key('current_goal_example_0')),
        find.byKey(const Key('onboarding_continue')));
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.text(needsConnectionMessage));

    expect(
      _eventsNamed(analytics, 'onboarding_step_error')
          .map((e) => e['properties']),
      <Map<String, String>>[
        <String, String>{'step': 'current_goal', 'error_kind': 'offline'},
      ],
    );
    expect(analytics.events.toString(), isNot(contains('glutes')));
  });

  testWidgets('a failed confirm ends the program wait as failed (#1042)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers)
      ..intakeAnswers['weak_points'] = <Map<String, String>>[];
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    fake.failOffline('POST', '/onboarding/intake/confirm');

    await tester.tap(find.byKey(const Key('onboarding_confirm')));
    await _pumpUntilFound(tester, find.text(needsConnectionMessage));

    expect(_eventsNamed(analytics, 'program_wait_started'), hasLength(1));
    final List<Map<String, Object>> ended =
        _eventsNamed(analytics, 'program_wait_ended');
    expect(ended, hasLength(1));
    expect((ended.single['properties']! as Map)['wait_outcome'], 'failed');
    expect((ended.single['properties']! as Map)['wait_seconds'], isA<int>());
  });

  testWidgets('leaving during the program wait ends it as left (#1042)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers)
      ..intakeAnswers['weak_points'] = <Map<String, String>>[];
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    final Completer<void> gate = Completer<void>();
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path == '/onboarding/intake/confirm') await gate.future;
    };

    await tester.tap(find.byKey(const Key('onboarding_confirm')));
    await tester.pump();
    expect(_eventsNamed(analytics, 'program_wait_started'), hasLength(1));

    // The Player goes to another app for more than a minute.
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    await tester.pump(const Duration(seconds: 61));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);

    final List<Map<String, Object>> ended =
        _eventsNamed(analytics, 'program_wait_ended');
    expect(ended, hasLength(1));
    expect((ended.single['properties']! as Map)['wait_outcome'], 'left');

    // The late result does not end the same wait a second time.
    await tester.pumpWidget(const SizedBox());
    gate.complete();
    await tester.pump();
    expect(_eventsNamed(analytics, 'program_wait_ended'), hasLength(1));
  });

  testWidgets('no onboarding timing events when analytics is off (#1041)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..analyticsAllowed = false;
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);
    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_disclosure_continue')),
      find.byKey(const Key('gender_option_female')),
    );
    expect(_eventsNamed(analytics, 'onboarding_step_completed'), isEmpty);
  });

  testWidgets('disclosure and review each emit once when shown',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()
      ..intakeAnswers.addAll(_requiredAnswers)
      ..intakeAnswers['weak_points'] = <Map<String, String>>[];
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);

    expect(
      _viewed(analytics),
      <Map<String, String>>[<String, String>{'step': 'disclosure'}],
    );
    await tester.pump();
    expect(_viewed(analytics), hasLength(1));

    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_disclosure_continue')),
      find.byKey(const Key('onboarding_confirm')),
    );
    expect(
      _viewed(analytics),
      <Map<String, String>>[
        <String, String>{'step': 'disclosure'},
        <String, String>{'step': 'review'},
      ],
    );
    await tester.pump();
    expect(_viewed(analytics), hasLength(2));
  });

  testWidgets('onboarding views capture only the step identifier per display',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    final FakeAnalyticsClient analytics = FakeAnalyticsClient();
    await _pumpOnboarding(tester, fake, analytics: analytics);

    expect(analytics.events, <Map<String, Object>>[
      <String, Object>{
        'event': 'onboarding_step_viewed',
        'properties': <String, Object>{'step': 'gender'},
      },
    ]);
    await tester.pump();
    expect(analytics.events, hasLength(1));

    await _tapAndFind(
      tester,
      find.byKey(const Key('gender_option_female')),
      find.byKey(const Key('onboarding_continue')),
    );
    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_continue')),
      find.byKey(const Key('proportions_option_long_legs')),
    );
    expect(
      _viewed(analytics),
      <Map<String, String>>[
        <String, String>{'step': 'gender'},
        <String, String>{'step': 'proportions'},
      ],
    );

    await _tapAndFind(
      tester,
      find.byKey(const Key('onboarding_back')),
      find.byKey(const Key('gender_option_female')),
    );
    expect(
      _viewed(analytics),
      <Map<String, String>>[
        <String, String>{'step': 'gender'},
        <String, String>{'step': 'proportions'},
        <String, String>{'step': 'gender'},
      ],
    );
  });

  testWidgets(
      'Arabic onboarding translates app copy and server explanations',
      (tester) async {
    final FakeMayosApi fake = _fake();
    await _pumpOnboarding(tester, fake, languageCode: 'ar');
    expect(find.text('قبل أن نبدأ'), findsOneWidget);
    expect(find.text('إجاباتك وخصوصيتك'), findsOneWidget);
    expect(Directionality.of(tester.element(find.text('قبل أن نبدأ'))),
        TextDirection.rtl);
    await tester.tap(find.byKey(const Key('onboarding_disclosure_continue')));
    await _pumpUntilFound(tester, find.text('أي تخصص تريد أن يوجّه تدريبك؟'));
    expect(find.text('أي تخصص تريد أن يوجّه تدريبك؟'), findsOneWidget);
    expect(
      find.text(
        'اختيار التخصص مطلوب. وهو يحدد تقسيمة التدريب الافتراضية التي سنبنيها لك: '
        'تركز التقسيمات المخصصة للاعبات على عضلات الألوية والجزء السفلي من الجسم، '
        'أما التقسيمات المخصصة للاعبين فتتبع تقسيمتنا المتوازنة المعتادة. ويحدد '
        'عدد أيام تدريبك أسبوعيًا شكل التقسيمة بالتفصيل.',
      ),
      findsOneWidget,
    );
    expect(find.text('أنثى'), findsOneWidget);
    expect(
      find.text(
        'تُخصص التقسيمات بحسب عدد الأيام: Glute-specialised Full Body عند '
        '1-3 أيام، وLower-body (glute bias) وUpper body + core عند 4-5 أيام.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('the disclosure gates every answer', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    await _pumpOnboarding(tester, fake);

    expect(find.byKey(const Key('onboarding_disclosure_continue')),
        findsOneWidget);
    expect(find.text("I'm a coach — enter coach code"), findsOneWidget);
    expect(find.text('Your answers and privacy'), findsOneWidget);
    expect(find.byKey(const Key('onboarding_continue')), findsNothing);
    expect(fake.intakeAnswers, isEmpty);
    expect(fake.intakeDisclosureAcknowledged, isFalse);

    await _tapAndFind(
        tester,
        find.byKey(const Key('onboarding_disclosure_continue')),
        find.byKey(const Key('gender_option_female')));
    expect(fake.intakeDisclosureAcknowledged, isTrue);
    expect(find.text(questionFor('gender')), findsOneWidget);
    expect(find.text("I'm a coach — enter coach code"), findsNothing);
  });

  testWidgets('target weight is an optional onboarding answer', (tester) async {
    final Map<String, Object> earlierAnswers =
        Map<String, Object>.from(_requiredAnswers)..remove('weight_kg');
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(earlierAnswers);
    await _pumpOnboarding(tester, fake);

    expect(find.text('What do you weigh?'), findsOneWidget);
    await _tapAndFind(tester,
        find.byKey(const Key('weight_kg_direct_toggle')),
        find.byKey(const Key('weight_kg_input')));
    await tester.enterText(
        find.byKey(const Key('weight_kg_input')), '64.5');
    await tester.pump();
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.text('Do you have a target weight?'));

    await _tapAndFind(tester,
        find.byKey(const Key('target_weight_kg_direct_toggle')),
        find.byKey(const Key('target_weight_kg_input')));
    await tester.enterText(
        find.byKey(const Key('target_weight_kg_input')), '68.5');
    await tester.pump();
    expect(_continueEnabled(tester), isTrue);
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('training_age_years_increment')));

    expect(fake.intakeAnswers['target_weight_kg'], 68.5);
    expect(fake.intakeAnswers['weight_kg'], 64.5);
  });

  testWidgets('raw onboarding loading state uses the desktop player column',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake();
    final Completer<void> pending = Completer<void>();
    fake.adapter.beforeRespond = (request) async {
      if (request.method == 'GET' && request.path == '/onboarding/intake') {
        await pending.future;
      }
    };
    await _mountOnboarding(
      tester,
      fake,
      viewport: (
        size: const Size(1280, 800),
        mode: ThemeMode.light,
        textScale: 1.0,
      ),
    );
    await tester.pump();

    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    _expectDesktopPlayerColumn(tester);
    pending.complete();
    await _pumpUntilFound(tester, find.byType(OnboardingScaffold));
  });

  testWidgets('raw onboarding error state uses the desktop player column',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake()..failOffline('GET', '/onboarding/intake');
    await _mountOnboarding(
      tester,
      fake,
      viewport: (
        size: const Size(1280, 800),
        mode: ThemeMode.light,
        textScale: 1.0,
      ),
    );
    await _pumpUntilFound(tester, find.text('Could not load your setup'));

    _expectDesktopPlayerColumn(tester);
    expect(tester.takeException(), isNull);
  });

  testWidgets('program-building state uses the desktop player column',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers);
    await _pumpOnboarding(
      tester,
      fake,
      size: const Size(1280, 800),
    );
    await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));

    final Completer<void> pending = Completer<void>();
    fake.adapter.beforeRespond = (request) async {
      if (request.method == 'POST' &&
          request.path == '/onboarding/intake/confirm') {
        await pending.future;
      }
    };
    fake.failIntakeConfirm = true;
    await tester.tap(find.byKey(const Key('onboarding_confirm')));
    await _pumpUntilFound(tester, find.text('Building your program'));

    _expectDesktopPlayerColumn(tester);
    expect(tester.takeException(), isNull);
    pending.complete();
    await _pumpUntilFound(tester, find.byType(OnboardingScaffold));
  });

  testWidgets('each field type selects and saves its answer',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    await _pumpOnboarding(tester, fake);

    await _answerAll(tester);

    expect(fake.intakeAnswers['gender'], 'female');
    expect(fake.intakeAnswers['proportions'], 'long_legs');
    expect(fake.intakeAnswers['age'], 31);
    expect(fake.intakeAnswers['current_goal'], 'build glutes and legs');
    expect(fake.intakeAnswers['weekly_frequency'], 4);
    expect(fake.intakeAnswers['injuries_or_limitations'], 'None');
    expect(fake.intakeAnswers['rep_preference'], 'balanced');
    expect(fake.intakeAnswers['weak_points'], <Map<String, String>>[
      <String, String>{'muscle': 'glutes', 'source': 'default'},
    ]);
    expect(find.byKey(const Key('onboarding_confirm')), findsOneWidget);
  });

  testWidgets('onboarding offers an optional Movement restriction picker',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeSuggestedMovementRestrictions = <String>['Deep hip flexion']
      ..intakeAnswers.addAll(_requiredAnswers);
    await _pumpOnboarding(tester, fake);
    for (int step = 0; step < 12 && find.byKey(const Key('onboarding_confirm')).evaluate().isEmpty; step++) {
      final Finder next = find.byKey(const Key('onboarding_continue'));
      if (next.evaluate().isNotEmpty) await tester.tap(next);
      await tester.pumpAndSettle();
    }
    expect(find.textContaining('Suggested from injury text'), findsOneWidget);
    final Finder kneeFlexion = find.byKey(
      const Key('onboarding_movement_restriction_Knee flexion'),
    );
    expect(kneeFlexion, findsOneWidget);
    expect(tester.widget<FilterChip>(kneeFlexion).selected, isFalse);
    await tester.ensureVisible(kneeFlexion);
    await tester.pumpAndSettle();
    await tester.tap(kneeFlexion);
    await tester.pump();
    expect(tester.widget<FilterChip>(kneeFlexion).selected, isTrue);
    fake.failIntakeConfirm = true;
    await tester.tap(find.byKey(const Key('onboarding_confirm')));
    await tester.pumpAndSettle();
    expect(fake.lastIntakeConfirmData?['movement_restrictions'], <String>['Knee flexion']);
  });

  testWidgets('onboarding restores server-saved Movement restrictions on retry',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeMovementRestrictions = <String>['Knee flexion']
      ..intakeAnswers.addAll(_requiredAnswers);
    await _pumpOnboarding(tester, fake);
    for (int step = 0; step < 12 && find.byKey(const Key('onboarding_confirm')).evaluate().isEmpty; step++) {
      final Finder next = find.byKey(const Key('onboarding_continue'));
      if (next.evaluate().isNotEmpty) await tester.tap(next);
      await tester.pumpAndSettle();
    }
    final Finder saved = find.byKey(const Key('onboarding_movement_restriction_Knee flexion'));
    expect(saved, findsOneWidget);
    expect(tester.widget<FilterChip>(saved).selected, isTrue);
  });

  testWidgets('female can clear the glute default and name another Weak point', (tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers);
    await _pumpOnboarding(tester, fake);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_glutes'),
    )).selected, isTrue);
    await tester.tap(find.byKey(const Key('onboarding_weak_point_glutes')));
    await tester.tap(find.byKey(const Key('onboarding_weak_point_chest')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));
    expect(fake.intakeAnswers['weak_points'], <Map<String, String>>[
      <String, String>{'muscle': 'chest', 'source': 'named'},
    ]);
  });

  testWidgets('female can save no Weak points after clearing glutes', (tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers);
    await _pumpOnboarding(tester, fake);
    await tester.tap(find.byKey(const Key('onboarding_weak_point_glutes')));
    await tester.pump();
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_glutes'),
    )).selected, isFalse);
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));
    expect(fake.intakeAnswers['weak_points'], isEmpty);
  });

  testWidgets('goal suggestions preselect named Weak points and show their source', (tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers)
      ..intakeSuggestedWeakPoints = <String>['chest', 'biceps', 'triceps'];
    await _pumpOnboarding(tester, fake);
    expect(find.text('From your goal'), findsOneWidget);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_chest'),
    )).selected, isTrue);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_biceps'),
    )).selected, isTrue);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_triceps'),
    )).selected, isFalse);
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));
    expect(fake.intakeAnswers['weak_points'], <Map<String, String>>[
      <String, String>{'muscle': 'chest', 'source': 'named'},
      <String, String>{'muscle': 'biceps', 'source': 'named'},
    ]);
  });

  testWidgets('male Weak points step starts with no selection', (tester) async {
    final Map<String, Object> answers = Map<String, Object>.from(_requiredAnswers)
      ..['gender'] = 'male';
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(answers);
    await _pumpOnboarding(tester, fake);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_glutes'),
    )).selected, isFalse);
    expect(tester.widget<FilterChip>(find.byKey(
      const Key('onboarding_weak_point_chest'),
    )).selected, isFalse);
  });

  testWidgets('enum option descriptions come from the API, not widgets',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    await _pumpOnboarding(tester, fake);

    // Gender cards carry the per-value training effect from the schema.
    expect(
      find.text('Glute- and lower-body-focused by frequency: '
          'glute-specialised full body at 1-3 days, lower-body (glute bias) '
          'and upper body + core at 4-5 days.'),
      findsOneWidget,
    );

    await _tapAndFind(tester, find.byKey(const Key('gender_option_female')),
        find.byKey(const Key('onboarding_continue')));
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('proportions_option_long_legs')));
    expect(find.text('Proportional upper and lower body'), findsOneWidget);
  });

  testWidgets('switching language keeps the draft and saved answers intact',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(<String, Object>{
        'gender': 'female',
        'proportions': 'balanced',
        'age': 30,
        'height_cm': 175.0,
        'weight_kg': 75.0,
        'training_age_years': 2.0,
      });
    await _pumpOnboarding(tester, fake);

    expect(find.text(questionFor('current_goal')), findsOneWidget);
    expect(find.text('What are you training for right now?'), findsOneWidget);
    expect(find.text('build glutes and legs'), findsOneWidget);
    await tester.enterText(
      find.byKey(const Key('current_goal_input')),
      'Build strength for climbing',
    );

    final BuildContext context =
        tester.element(find.byType(OnboardingScaffold));
    final ProviderContainer container = ProviderScope.containerOf(context);
    await container.read(displayLanguageProvider.notifier).choose('ar');
    await tester.pump();

    expect(find.text('ما هدفك الأساسي الآن؟'), findsOneWidget);
    expect(find.text('ما الذي تتمرن من أجله الآن؟'), findsOneWidget);
    expect(find.text('بناء عضلات الألوية والساقين'), findsOneWidget);
    final TextField field = tester.widget<TextField>(
      find.byKey(const Key('current_goal_input')),
    );
    expect(field.controller!.text, 'Build strength for climbing');
    expect(fake.intakeAnswers['gender'], 'female');
    expect(fake.intakeAnswers['proportions'], 'balanced');
  });

  testWidgets('unknown intake copy metadata keeps its English fallback',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeFieldOverrides['gender'] = <String, dynamic>{
        'explanation_message': <String, dynamic>{
          'message_code': 'intake.gender.future_copy.v1',
          'message_params': <String, dynamic>{},
          'message_fallback':
              'Your specialization is required and selects the default split family.',
        },
      };
    await _pumpOnboarding(tester, fake, languageCode: 'ar');

    expect(
      find.text('Your specialization is required and selects the default split family.'),
      findsOneWidget,
    );
  });

  testWidgets('Arabic invalid intake answers use the shared localized error',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(
          <String, Object>{'gender': 'female', 'proportions': 'balanced'});
    await _pumpOnboarding(tester, fake, languageCode: 'ar');
    fake.intakeRejectField = 'age';

    await _tapAndFind(tester, find.byKey(const Key('age_direct_toggle')),
        find.byKey(const Key('age_input')));
    await tester.enterText(find.byKey(const Key('age_input')), '29');
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(
      tester,
      find.text('تعذر تنفيذ الطلب. راجع البيانات وحاول مجددًا.'),
    );

    expect(find.text('تعذر تنفيذ الطلب. راجع البيانات وحاول مجددًا.'),
        findsOneWidget);
    expect(fake.intakeAnswers.containsKey('age'), isFalse);
  });

  testWidgets('an optional field can be skipped', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    await _pumpOnboarding(tester, fake);
    await _answerAll(tester, skipRepPreference: true);
    expect(fake.intakeAnswers.containsKey('rep_preference'), isFalse);
    expect(fake.intakeAnswers.containsKey('weak_points'), isFalse);
    expect(find.byKey(const Key('onboarding_confirm')), findsOneWidget);
  });

  testWidgets(
      'numeric validation blocks Continue and server errors show inline',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(
          <String, Object>{'gender': 'female', 'proportions': 'balanced'});
    await _pumpOnboarding(tester, fake);

    // Resume lands on the first unanswered required field: age.
    expect(find.text(questionFor('age')), findsOneWidget);
    expect(_continueEnabled(tester), isTrue);

    await _tapAndFind(tester, find.byKey(const Key('age_direct_toggle')),
        find.byKey(const Key('age_input')));
    await tester.enterText(find.byKey(const Key('age_input')), '5');
    await tester.pump();
    expect(_continueEnabled(tester), isFalse);

    // A value the server refuses shows its message and keeps the step.
    fake.intakeRejectField = 'age';
    await tester.enterText(find.byKey(const Key('age_input')), '29');
    await tester.pump();
    expect(_continueEnabled(tester), isTrue);
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.text(fake.intakeRejectMessage));
    expect(find.text(fake.intakeRejectMessage), findsOneWidget);
    expect(fake.intakeAnswers.containsKey('age'), isFalse);
  });

  testWidgets('Back keeps saved answers', (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true);
    await _pumpOnboarding(tester, fake);

    await _tapAndFind(tester, find.byKey(const Key('gender_option_female')),
        find.byKey(const Key('onboarding_continue')));
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('proportions_option_long_legs')));
    expect(fake.intakeAnswers['gender'], 'female');

    await _tapAndFind(tester, find.byKey(const Key('onboarding_back')),
        find.byKey(const Key('gender_option_female')));
    final MayosChoiceCard card = tester
        .widget<MayosChoiceCard>(find.byKey(const Key('gender_option_female')));
    expect(card.selected, isTrue);
    expect(_continueEnabled(tester), isTrue);
  });

  for (final String languageCode in const <String>['en', 'ar']) {
    testWidgets('resume opens at the first unanswered field ($languageCode)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fake(acknowledged: true)
        ..intakeAnswers.addAll(<String, Object>{
          'gender': 'female',
          'proportions': 'balanced',
        });
      await _pumpOnboarding(tester, fake, languageCode: languageCode);

      expect(
        find.text(languageCode == 'ar' ? 'كم عمرك؟' : questionFor('age')),
        findsOneWidget,
      );
      await _tapAndFind(tester, find.byKey(const Key('onboarding_back')),
          find.byKey(const Key('proportions_option_balanced')));
      expect(
        tester.getSemantics(
            find.byKey(const Key('proportions_option_balanced'))),
        isSemantics(isSelected: true, isButton: true),
      );
    });
  }

  testWidgets('an answer can be edited from review and returns to review',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(_requiredAnswers)
      ..intakeAnswers['weak_points'] = <Map<String, String>>[];
    await _pumpOnboarding(tester, fake);

    expect(find.byKey(const Key('onboarding_confirm')), findsOneWidget);
    await _tapAndFind(tester, find.byKey(const Key('review_edit_gender')),
        find.byKey(const Key('gender_option_male')));
    expect(find.byKey(const Key('gender_option_male')), findsOneWidget);

    await _tapAndFind(tester, find.byKey(const Key('gender_option_male')),
        find.byKey(const Key('onboarding_continue')));
    await _tapAndFind(tester, find.byKey(const Key('onboarding_continue')),
        find.byKey(const Key('onboarding_confirm')));
    expect(fake.intakeAnswers['gender'], 'male');
    expect(find.text('Male'), findsOneWidget);
  });

  testWidgets('an offline failure keeps the answer on the step',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(<String, Object>{
        'gender': 'female',
        'proportions': 'balanced',
        'age': 30,
        'height_cm': 175.0,
        'weight_kg': 75.0,
        'training_age_years': 2.0,
      });
    await _pumpOnboarding(tester, fake);

    expect(find.byKey(const Key('current_goal_input')), findsOneWidget);
    fake.failOffline('PUT', '/onboarding/intake/answers/current_goal');
    await _tapAndFind(tester, find.byKey(const Key('current_goal_example_0')),
        find.byKey(const Key('onboarding_continue')));
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(tester, find.text(needsConnectionMessage));

    expect(find.text(needsConnectionMessage), findsOneWidget);
    expect(find.text('build glutes and legs'), findsWidgets);
    expect(fake.intakeAnswers.containsKey('current_goal'), isFalse);
  });

  testWidgets('Arabic onboarding translates the shared connection failure',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _fake(acknowledged: true)
      ..intakeAnswers.addAll(<String, Object>{
        'gender': 'female',
        'proportions': 'balanced',
        'age': 30,
        'height_cm': 175.0,
        'weight_kg': 75.0,
        'training_age_years': 2.0,
      });
    await _pumpOnboarding(tester, fake, languageCode: 'ar');

    expect(find.byKey(const Key('current_goal_input')), findsOneWidget);
    fake.failOffline('PUT', '/onboarding/intake/answers/current_goal');
    await _tapAndFind(
      tester,
      find.byKey(const Key('current_goal_example_0')),
      find.byKey(const Key('onboarding_continue')),
    );
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilFound(
      tester,
      find.text('يتطلب هذا اتصالًا بالإنترنت. لم يتغير شيء.'),
    );

    expect(
      find.text('يتطلب هذا اتصالًا بالإنترنت. لم يتغير شيء.'),
      findsOneWidget,
    );
    expect(find.text('بناء عضلات الألوية والساقين'), findsWidgets);
    expect(fake.intakeAnswers.containsKey('current_goal'), isFalse);
  });

  for (final MapEntry<String, bool> testCase in <MapEntry<String, bool>>[
    const MapEntry<String, bool>('en', false),
    const MapEntry<String, bool>('ar', false),
    const MapEntry<String, bool>('ar', true),
  ]) {
    final String languageCode = testCase.key;
    final bool noProgram = testCase.value;
    testWidgets('confirm works from review and lands on Home '
        '($languageCode, program unavailable: $noProgram)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fake(acknowledged: true)
        ..displayLanguage = languageCode
        ..tourSeenVersion = noProgram ? 1 : 0
        ..nullOnboardingProgram = noProgram
        ..recoveryEmail = 'alice@example.com'
        ..intakeAnswers.addAll(_requiredAnswers)
        ..intakeAnswers['weak_points'] = <Map<String, String>>[];
      tester.view.physicalSize = const Size(393, 852);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final InMemoryTokenStore tokens = await _signedInTokens();

      await tester.pumpWidget(
        ProviderScope(
          overrides: <Override>[
            tokenStoreProvider.overrideWithValue(tokens),
            appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
            themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore()),
            draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
            workoutCacheStoreProvider
                .overrideWithValue(InMemoryWorkoutCacheStore()),
            activeWorkoutStoreProvider
                .overrideWithValue(InMemoryActiveWorkoutStore()),
            chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
            restAlertPermissionAccessProvider.overrideWithValue(
              FakeRestAlertPermissionAccess(),
            ),
            restAlertPermissionPromptStoreProvider.overrideWithValue(
              InMemoryRestAlertPermissionPromptStore(),
            ),
            tourSeenRetryStoreProvider.overrideWithValue(FakeTourSeenRetryStore()),
            _apiOverride(fake),
          ],
          child: const MayosApp(),
        ),
      );

      await _pumpUntilFound(tester, find.byKey(const Key('onboarding_confirm')));
      await tester.tap(find.byKey(const Key('onboarding_confirm')));
      await _pumpUntilFound(
        tester,
        find.byKey(const Key('rest_alert_permission_not_now')),
      );
      await tester.tap(
        find.byKey(const Key('rest_alert_permission_not_now')),
      );
      if (noProgram) {
        await _pumpUntilFound(
          tester,
          find.text(
            'يتحكم مدربك المعيّن في برنامجك التدريبي. '
            'اطلب من مدربك إجراء التغييرات.',
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.text(
            'يتحكم مدربك المعيّن في برنامجك التدريبي. '
            'اطلب من مدربك إجراء التغييرات.',
          ),
          findsOneWidget,
        );
      } else {
        final String firstTourStep =
            languageCode == 'ar' ? '١ من ٧' : '1 OF 7';
        await _pumpUntilFound(tester, find.text(firstTourStep));
        expect(find.text(firstTourStep), findsOneWidget);
        final String nextSession =
            languageCode == 'ar' ? 'الحصة التالية' : 'Next session';
        await _pumpUntilFound(tester, find.textContaining(nextSession));
        expect(find.textContaining(nextSession), findsOneWidget);
      }
      expect(fake.intakeStatus, 'confirmed');
      expect(fake.profileExists, isTrue);
    });
  }

  for (final Size size in const <Size>[
    Size(360, 640),
    Size(393, 852),
    Size(412, 915),
  ]) {
    testWidgets(
        'proportions and a numeric step do not overflow at '
        '${size.width.toInt()}x${size.height.toInt()} with 2.0x text',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fake(acknowledged: true)
        ..intakeAnswers['gender'] = 'female';
      await _pumpOnboarding(tester, fake, size: size, textScale: 2.0);

      expect(find.text(questionFor('proportions')), findsOneWidget);
      expect(tester.takeException(), isNull);

      await tester
          .ensureVisible(find.byKey(const Key('proportions_option_balanced')));
      await tester.tap(find.byKey(const Key('proportions_option_balanced')));
      await tester.pump();
      await tester.tap(find.byKey(const Key('onboarding_continue')));
      await _pumpUntilFound(tester, find.text(questionFor('age')));
      expect(tester.takeException(), isNull);
    });
  }
}
