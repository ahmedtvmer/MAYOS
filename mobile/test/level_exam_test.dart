import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/level_copy.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_button.dart';
import 'package:mayos_mobile/src/features/player/level/level_check_screen.dart';
import 'package:mayos_mobile/src/features/player/level/level_lifts_form.dart';
import 'package:mayos_mobile/src/features/player/onboarding/onboarding_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_analytics_client.dart';
import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

const Map<String, Object> _throughEquipment = <String, Object>{
  'gender': 'male',
  'birthday': '1996-05-14',
  'height_cm': 178.0,
  'weight_kg': 80.0,
  'current_goal': 'build_muscle',
  'equipment_access': 'Commercial gym',
};

final Finder _continue = find.byKey(const Key('onboarding_continue'));
final Finder _skip = find.byKey(const Key('onboarding_skip'));
final Finder _result = find.byKey(const Key('level_result'));
final Finder _resultContinue = find.byKey(const Key('level_result_continue'));
final Finder _lifts = find.byKey(const Key('level_lifts_unit'));
final Finder _frequency = find.byKey(const Key('weekly_frequency_option_4'));

Finder _weight(String lift) => find.byKey(Key('level_lift_${lift}_weight'));
Finder _reps(String lift) => find.byKey(Key('level_lift_${lift}_reps'));

FakeMayosApi _fake({Map<String, Object> answers = _throughEquipment}) =>
    FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..tokenValid = true
      ..profileExists = false
      ..intakeDisclosureAcknowledged = true
      ..levelExam = true
      ..intakeAnswers.addAll(answers);

Future<void> _settle(WidgetTester tester) async {
  for (int i = 0; i < 12; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Future<void> _pump(
  WidgetTester tester,
  FakeMayosApi fake, {
  Widget home = const OnboardingScreen(),
  FakeAnalyticsClient? analytics,
  String language = 'en',
  Size size = const Size(393, 852),
  double textScale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  if (textScale != 1) {
    tester.platformDispatcher.textScaleFactorTestValue = textScale;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  }
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(ProviderScope(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      analyticsClientProvider
          .overrideWithValue(analytics ?? FakeAnalyticsClient()),
      appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
      systemDisplayLanguageProvider.overrideWithValue(language),
      apiClientProvider.overrideWith((ref) => ApiClient(
            tokens: ref.watch(tokenStoreProvider),
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
            retryDelay: (_) async {},
          )),
    ],
    child: MaterialApp(
      theme: MayosTheme.light,
      locale: Locale(language),
      supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      home: home,
    ),
  ));
  await _settle(tester);
}

Future<void> _tap(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pump();
  await tester.tap(finder);
  await _settle(tester);
}

Future<void> _choose(WidgetTester tester, String field, String value) async {
  await _tap(tester, find.byKey(Key('${field}_option_$value')));
  await _tap(tester, _continue);
}

Future<void> _enterLift(
    WidgetTester tester, String lift, String weight, String reps) async {
  await tester.ensureVisible(_weight(lift));
  await tester.enterText(_weight(lift), weight);
  await tester.enterText(_reps(lift), reps);
  await tester.pump();
}

/// Three years, training now, weights up most months: every question is asked.
Future<void> _toLifts(WidgetTester tester) async {
  await _choose(tester, levelTrainingTime, '3_plus_years');
  await _choose(tester, levelTrainingNow, 'yes');
  await _choose(tester, levelProgress, 'most_months');
}

bool _enabled(WidgetTester tester, Finder button) =>
    tester.widget<MayosButton>(button).onPressed != null;

List<FakeRequest> _saves(FakeMayosApi fake, String field) => fake
    .adapter.requests
    .where((FakeRequest request) => request.path.endsWith('/answers/$field'))
    .toList();

void main() {
  group('sign-up', () {
    testWidgets('under 2 years asks one question', (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult('beginner', 'under_2_years');
      await _pump(tester, fake);
      expect(find.text('How long have you trained regularly?'), findsOneWidget);
      await _choose(tester, levelTrainingTime, 'under_2_years');
      expect(_result, findsOneWidget);
      expect(find.text('Beginner'), findsOneWidget);
      expect(
        find.text('You have trained regularly for under 2 years. '
            'You have fast progress ahead.'),
        findsOneWidget,
      );
      expect(find.text('You can check your level again any time in Profile.'),
          findsOneWidget);
      await _tap(tester, _resultContinue);
      expect(_frequency, findsOneWidget);
    });

    testWidgets('a long break asks two questions', (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult(
            'intermediate', 'back_after_break',
            easierStart: true);
      await _pump(tester, fake);
      await _choose(tester, levelTrainingTime, '3_plus_years');
      expect(find.text('We start you with an easier block.'), findsOneWidget);
      await _choose(tester, levelTrainingNow, 'stopped_over_3_months');
      expect(_result, findsOneWidget);
      expect(find.text('Your first 4 weeks'), findsOneWidget);
      expect(
        find.text('After 4 weeks, we offer to rebuild your Program for your '
            'level. You decide.'),
        findsOneWidget,
      );
    });

    testWidgets('weights that go up most weeks skip the lifts', (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult('beginner', 'most_weeks');
      await _pump(tester, fake);
      await _choose(tester, levelTrainingTime, '2_to_3_years');
      await _choose(tester, levelTrainingNow, 'yes');
      await _choose(tester, levelProgress, 'most_weeks');
      expect(_lifts, findsNothing);
      expect(_result, findsOneWidget);
    });

    testWidgets('all four questions save the lifts and show the result',
        (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult('advanced', 'strong_lifts',
            lifts: <String>['bench_press', 'squat']);
      await _pump(tester, fake);
      await _toLifts(tester);
      expect(_lifts, findsOneWidget);
      expect(find.text('Barbell bench press'), findsOneWidget);
      expect(_enabled(tester, _continue), isFalse);
      await _enterLift(tester, 'bench_press', '102,5', '5');
      await _enterLift(tester, 'squat', '140', '5');
      await _tap(tester, _continue);
      expect(_saves(fake, levelLifts).single.body, <String, dynamic>{
        'value': <String, dynamic>{
          'unit': 'kg',
          'lifts': <String, dynamic>{
            'bench_press': <String, dynamic>{'weight': 102.5, 'reps': 5},
            'squat': <String, dynamic>{'weight': 140.0, 'reps': 5},
          },
        },
      });
      expect(find.text('Advanced'), findsOneWidget);
      expect(
        find.text('You have trained regularly for 3 years or more, and your '
            'bench press and squat are strong.'),
        findsOneWidget,
      );
    });

    testWidgets('skipping the lifts saves an empty answer', (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult(
            'intermediate', 'years_and_progress',
            liftsCouldRaise: true);
      await _pump(tester, fake);
      await _toLifts(tester);
      await _enterLift(tester, 'squat', '100', '5');
      await _tap(tester, _skip);
      expect(_saves(fake, levelLifts).single.body['value'],
          <String, dynamic>{'unit': 'kg', 'lifts': <String, dynamic>{}});
      expect(find.text('Add your lifts in Profile to check if you are Advanced.'),
          findsOneWidget);

      // Back from the result returns to the lifts, without the old number.
      await _tap(tester, find.byKey(const Key('onboarding_back')));
      expect(tester.widget<TextField>(_weight('squat')).controller!.text, '');
    });

    testWidgets('a half-filled lift asks for the missing number',
        (tester) async {
      final FakeMayosApi fake = _fake();
      await _pump(tester, fake);
      await _toLifts(tester);
      await tester.enterText(_weight('bench_press'), '80');
      await tester.pump();
      await _tap(tester, _continue);
      expect(find.text('Add the reps too, or clear the weight.'), findsOneWidget);
      expect(_saves(fake, levelLifts), isEmpty);
      await tester.enterText(_reps('bench_press'), '11');
      await tester.pump();
      expect(find.text('Enter 1 to 10 reps.'), findsOneWidget);
      await tester.enterText(_reps('bench_press'), '10');
      await tester.pump();
      await _tap(tester, _continue);
      expect(_saves(fake, levelLifts), hasLength(1));
    });

    testWidgets('switching to lb keeps the numbers and saves lb',
        (tester) async {
      final FakeMayosApi fake = _fake();
      await _pump(tester, fake);
      await _toLifts(tester);
      await _enterLift(tester, 'bench_press', '225', '5');
      await _tap(tester, find.text('lb').first);
      expect(tester.widget<TextField>(_weight('bench_press')).controller!.text,
          '225');
      await _tap(tester, _continue);
      final Map<String, dynamic> value =
          _saves(fake, levelLifts).single.body['value'] as Map<String, dynamic>;
      expect(value['unit'], 'lb');
    });

    testWidgets('an unlikely number asks, and the Player can fix it',
        (tester) async {
      final FakeMayosApi fake = _fake()..unlikelyLifts = <String>['bench_press'];
      await _pump(tester, fake);
      await _toLifts(tester);
      await _enterLift(tester, 'bench_press', '225', '5');
      await _tap(tester, _continue);
      final Finder question = find.text('225 kg for 5 reps. Is this right? '
          'Check the number, or switch to lb.');
      expect(question, findsOneWidget);
      expect(_result, findsNothing);
      await _tap(tester, find.byKey(const Key('level_lifts_fix')));
      expect(question, findsNothing);
      expect(_continue, findsOneWidget);
      expect(
          tester.widget<TextField>(_weight('bench_press')).focusNode!.hasFocus,
          isTrue);
    });

    testWidgets('an unlikely number can be confirmed', (tester) async {
      final FakeMayosApi fake = _fake()..unlikelyLifts = <String>['bench_press'];
      await _pump(tester, fake);
      await _toLifts(tester);
      await _enterLift(tester, 'bench_press', '225', '5');
      await _tap(tester, _continue);
      await _tap(tester, find.byKey(const Key('level_lifts_right')));
      expect(_saves(fake, levelLifts).last.body['confirmed_lifts'],
          <String>['bench_press']);
      expect(_result, findsOneWidget);
    });

    testWidgets('bodyweight only asks about strength and never about lifts',
        (tester) async {
      final FakeMayosApi fake = _fake(answers: <String, Object>{
        ..._throughEquipment,
        'equipment_access': 'Bodyweight only',
      });
      await _pump(tester, fake);
      await _choose(tester, levelTrainingTime, '3_plus_years');
      await _choose(tester, levelTrainingNow, 'yes');
      expect(find.text('How often do you get stronger?'), findsOneWidget);
      await _choose(tester, levelProgress, 'most_months');
      expect(_lifts, findsNothing);
      expect(
        find.text('You have trained regularly for 3 years or more, and you '
            'get stronger most months.'),
        findsOneWidget,
      );
    });

    testWidgets('a server without the level exam keeps the years question',
        (tester) async {
      final FakeMayosApi fake = _fake()..levelExam = false;
      await _pump(tester, fake);
      expect(find.byKey(const Key('training_experience_option_2_to_5')),
          findsOneWidget);
      await _choose(tester, 'training_experience', '2_to_5');
      expect(_result, findsNothing);
      expect(_frequency, findsOneWidget);
      expect(fake.intakeAnswers['training_experience'], '2_to_5');
    });

    testWidgets('analytics gets step names, never answers', (tester) async {
      final FakeMayosApi fake = _fake()
        ..levelResultBody = FakeMayosApi.levelResult('advanced', 'strong_lifts',
            lifts: <String>['bench_press', 'squat']);
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      await _pump(tester, fake, analytics: analytics);
      await _toLifts(tester);
      await _enterLift(tester, 'bench_press', '123.5', '7');
      await _enterLift(tester, 'squat', '140', '5');
      await _tap(tester, _continue);
      expect(
        analytics.events
            .where((Map<String, Object> event) =>
                event['event'] == 'onboarding_step_completed')
            .map((Map<String, Object> event) =>
                (event['properties']! as Map<dynamic, dynamic>)['step']),
        levelQuestions,
      );
      final String sent = analytics.events.toString();
      for (final String secret in <String>[
        '3_plus_years', 'most_months', '123.5', 'advanced', 'strong_lifts',
        'level_result',
      ]) {
        expect(sent, isNot(contains(secret)));
      }
    });

    for (final String language in <String>['en', 'ar']) {
      testWidgets('lifts and result fit a small screen at 2x text in $language',
          (tester) async {
        final FakeMayosApi fake = _fake()
          ..unlikelyLifts = <String>['bench_press'];
        await _pump(tester, fake,
            language: language, size: const Size(360, 640), textScale: 2);
        await _toLifts(tester);
        expect(Directionality.of(tester.element(_lifts)),
            language == 'ar' ? TextDirection.rtl : TextDirection.ltr);
        await _enterLift(tester, 'bench_press', '225', '5');
        await _tap(tester, _continue);
        expect(tester.takeException(), isNull);
        await _tap(tester, find.byKey(const Key('level_lifts_right')));
        expect(_result, findsOneWidget);
        expect(find.text(LevelCopy(language).level('intermediate')),
            findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('each number box is named for screen readers', (tester) async {
      final SemanticsHandle semantics = tester.ensureSemantics();
      await _pump(tester, _fake());
      await _toLifts(tester);
      expect(find.bySemanticsLabel(RegExp('Barbell squat, weight')),
          findsAtLeastNWidgets(1));
      expect(find.bySemanticsLabel(RegExp('Barbell squat, reps')),
          findsAtLeastNWidgets(1));
      semantics.dispose();
    });
  });

  group('check from Profile', () {
    testWidgets('saves once at the end and keeps an Advanced level',
        (tester) async {
      final FakeMayosApi fake = _fake()
        ..profileExists = true
        ..levelResultBody =
            FakeMayosApi.levelResult('advanced', 'kept_lifts_skipped');
      final List<LevelCheckStep> saved = <LevelCheckStep>[];
      await _pump(tester, fake, home: LevelCheckScreen(onSaved: saved.add));
      await _toLifts(tester);
      expect(saved, isEmpty);
      await _tap(tester, _skip);
      expect(saved, hasLength(1));
      expect(fake.adapter.requests.last.body, <String, dynamic>{
        levelTrainingTime: '3_plus_years',
        levelTrainingNow: 'yes',
        levelProgress: 'most_months',
        levelLifts: null,
      });
      expect(find.text('You skipped the lifts, so your level stays the same.'),
          findsOneWidget);
      expect(find.text('You can add your lifts any time in Profile.'),
          findsOneWidget);
    });

    testWidgets('an unlikely number asks before anything is saved',
        (tester) async {
      final FakeMayosApi fake = _fake()
        ..profileExists = true
        ..unlikelyLifts = <String>['bench_press'];
      final List<LevelCheckStep> saved = <LevelCheckStep>[];
      await _pump(tester, fake, home: LevelCheckScreen(onSaved: saved.add));
      await _toLifts(tester);
      await _enterLift(tester, 'bench_press', '225', '5');
      await _tap(tester, _continue);
      expect(saved, isEmpty);
      await _tap(tester, find.byKey(const Key('level_lifts_right')));
      expect(saved, hasLength(1));
      expect(_result, findsOneWidget);
    });

    testWidgets('promises no Program change when a Coach controls it',
        (tester) async {
      final FakeMayosApi fake = _fake()
        ..profileExists = true
        ..levelPlayerControlsProgram = false
        ..levelResultBody = FakeMayosApi.levelResult(
            'advanced', 'kept_after_break',
            easierStart: true);
      await _pump(tester, fake,
          home: LevelCheckScreen(
              onSaved: (_) {}, playerControlsProgram: false));
      await _choose(tester, levelTrainingTime, '3_plus_years');
      expect(find.textContaining('easier block'), findsNothing);
      await _choose(tester, levelTrainingNow, 'stopped_over_3_months');
      expect(find.text('You keep your level after a break.'), findsOneWidget);
      expect(find.textContaining('easier block'), findsNothing);
      expect(find.text('Your first 4 weeks'), findsNothing);
    });
  });

  test('typed numbers accept Arabic digits and a decimal comma', () {
    expect(parseLiftNumber('٨٢٫٥'), 82.5);
    expect(parseLiftNumber('82,5'), 82.5);
    expect(parseLiftNumber('.'), isNull);
  });

  test('every reason and level has its own words in both languages', () {
    for (final String language in <String>['en', 'ar']) {
      final LevelCopy copy = LevelCopy(language);
      final Set<String> reasons = <String>{
        for (final String reason in <String>[
          'under_2_years', 'low_lifts', 'most_weeks', 'strong_lifts',
          'years_and_progress', 'back_after_break', 'kept_after_break',
          'kept_lifts_skipped', 'kept_level',
        ])
          copy.reason(
            LevelResult(
              level: 'intermediate',
              reason: reason,
              reasonLifts: const <String>['bench_press', 'squat', 'deadlift'],
            ),
            const <String, Object?>{
              levelTrainingTime: '3_plus_years',
              levelProgress: 'most_months',
            },
          ),
      };
      expect(reasons, hasLength(9));
      for (final String question in levelQuestions) {
        for (final String value in levelChoices[question] ?? const <String>[]) {
          expect(copy.option(value), isNot(value));
        }
      }
    }
  });
}
