import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/rest_alert_permission_prompt_store.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/exercise/exercise_detail_screen.dart';
import 'package:mayos_mobile/src/features/player/exercise_picker_dialog.dart';
import 'package:mayos_mobile/src/features/player/onboarding/onboarding_screen.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/fake_mayos_api.dart';
import 'support/fake_rest_alert_permission_access.dart';

/// All required intake answers before `sleep_hours`, so answering `sleep_hours`
/// advances directly into the `skipped_exercises` onboarding step.
const Map<String, Object> _answersBeforeSleep = <String, Object>{
  'gender': 'female',
  'birthday': '1996-05-14',
  'height_cm': 168.0,
  'weight_kg': 64.5,
  'current_goal': 'build_muscle',
  'training_experience': '2_to_5',
  'weekly_frequency': 4,
  'session_minutes': '60',
  'equipment_access': 'Commercial gym',
  'injury_areas': <String>['none'],
  'stress_level': 'moderate',
};

FakeMayosApi _api() {
  return FakeMayosApi()
    ..issuedToken = 'token-alice'
    ..currentUsername = 'alice'
    ..tokenValid = true
    ..profileExists = false
    ..recoveryEmail = 'alice@example.com'
    ..displayLanguage = 'en'
    ..intakeDisclosureAcknowledged = true
    ..intakeAnswers.addAll(_answersBeforeSleep);
}

Override _apiOverride(FakeMayosApi fake) {
  return apiClientProvider.overrideWith((ref) {
    final ApiClient client = ApiClient(
      tokens: ref.watch(tokenStoreProvider),
      baseUrl: 'http://test.local',
      adapter: fake.adapter,
    );
    client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
    client.onAccountDeleted = ref.watch(accountDeletedEventsProvider).signal;
    return client;
  });
}

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int attempt = 0; attempt < 80; attempt++) {
    if (finder.evaluate().isNotEmpty) return;
    await tester.pump(const Duration(milliseconds: 50));
  }
  fail('Did not find $finder');
}

Future<void> _pumpUntilAbsent(WidgetTester tester, Finder finder) async {
  for (int attempt = 0; attempt < 80; attempt++) {
    if (finder.evaluate().isEmpty) return;
    await tester.pump(const Duration(milliseconds: 50));
  }
  fail('Still found $finder');
}

Future<void> _disposeApp(
  WidgetTester tester,
  ProviderContainer container,
) async {
  await tester.pump(const Duration(seconds: 1));
  await tester.pumpWidget(const SizedBox.shrink());
  container.dispose();
  await tester.pump();
}

Future<(ProviderContainer, FakeMayosApi)> _openSkippedExercisesStep(
  WidgetTester tester,
) async {
  tester.view.physicalSize = const Size(800, 1200);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });

  final FakeMayosApi fake = _api();
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  final ProviderContainer container = ProviderContainer(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
      themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore()),
      draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
      workoutCacheStoreProvider
          .overrideWithValue(InMemoryWorkoutCacheStore()),
      chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
      systemDisplayLanguageProvider.overrideWithValue('en'),
      restAlertPermissionAccessProvider
          .overrideWithValue(FakeRestAlertPermissionAccess()),
      restAlertPermissionPromptStoreProvider
          .overrideWithValue(InMemoryRestAlertPermissionPromptStore()),
      _apiOverride(fake),
    ],
  );
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: const MayosApp(),
    ),
  );

  // Answer sleep_hours and continue to reach the skipped_exercises question.
  final Finder sleepOption =
      find.byKey(const Key('sleep_hours_option_6_to_7'));
  await _pumpUntilFound(tester, sleepOption);
  await tester.tap(sleepOption);
  await tester.pump();
  await tester.tap(find.byKey(const Key('onboarding_continue')));
  await _pumpUntilFound(tester, find.byKey(const Key('skipped_exercises_search')));
  await tester.pump(const Duration(milliseconds: 300));
  return (container, fake);
}

Future<void> _searchAndTapResult(
  WidgetTester tester, {
  required String query,
  required String exerciseId,
}) async {
  final Finder searchButton = find.byKey(const Key('skipped_exercises_search'));
  await tester.ensureVisible(searchButton);
  await tester.tap(searchButton);
  await _pumpUntilFound(tester, find.byType(ExercisePickerDialog));
  await tester.pump(const Duration(milliseconds: 200));

  final Finder dialogField = find.descendant(
    of: find.byType(ExercisePickerDialog),
    matching: find.byType(TextField),
  );
  await tester.enterText(dialogField, query);
  await tester.pump();

  final Finder dialogSearch = find.descendant(
    of: find.byType(ExercisePickerDialog),
    matching: find.text('Search'),
  );
  await tester.tap(dialogSearch);

  final Finder row = find.byKey(ValueKey<String>('exercise.picker.$exerciseId'));
  await _pumpUntilFound(tester, row);
  await tester.ensureVisible(row);
  await tester.tap(row);

  await _pumpUntilFound(tester, find.byKey(const ValueKey<String>('exercise.detail.use')));
  await tester.pump(const Duration(milliseconds: 350));
}

void main() {
  testWidgets(
      'a. picking a suggested exercise and using a searched exercise keeps both and saves on Continue',
      (WidgetTester tester) async {
    final (ProviderContainer container, FakeMayosApi fake) =
        await _openSkippedExercisesStep(tester);

    // Pick suggested exercise: Burpee (1160).
    final Finder burpeeChip = find.byKey(const Key('skipped_exercise_1160'));
    await tester.tap(burpeeChip);
    await tester.pump();
    expect(tester.widget<FilterChip>(burpeeChip).selected, isTrue);

    // Search for Bench Press, open its preview, and tap "Use this exercise".
    await _searchAndTapResult(
      tester,
      query: 'Bench',
      exerciseId: 'bench_press',
    );
    expect(find.byType(ExerciseDetailScreen), findsOneWidget);
    expect(
      tester.widget<ExerciseDetailScreen>(find.byType(ExerciseDetailScreen)).showHistory,
      isFalse,
    );
    expect(find.text('History'), findsNothing);

    await tester.tap(find.byKey(const ValueKey<String>('exercise.detail.use')));
    await _pumpUntilAbsent(tester, find.byType(ExerciseDetailScreen));
    await _pumpUntilAbsent(tester, find.byType(ExercisePickerDialog));

    // Same question is still shown and both exercises are selected.
    expect(find.byKey(const Key('skipped_exercises_search')), findsOneWidget);
    expect(tester.widget<FilterChip>(burpeeChip).selected, isTrue);
    final Finder benchChip =
        find.byKey(const Key('skipped_exercise_bench_press'));
    expect(benchChip, findsOneWidget);
    expect(tester.widget<InputChip>(benchChip).selected, isTrue);

    // Continue saves both exercises in intakeAnswers['skipped_exercises'].
    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilAbsent(
      tester,
      find.byKey(const Key('skipped_exercises_search')),
    );

    final Object? saved = fake.intakeAnswers['skipped_exercises'];
    expect(saved, isA<List<dynamic>>());
    expect(
      saved,
      containsAll(<Map<String, String>>[
        <String, String>{'exercise_id': '1160', 'exercise_name': 'Burpee'},
        <String, String>{
          'exercise_id': 'bench_press',
          'exercise_name': 'Bench Press',
        },
      ]),
    );
    expect((saved! as List<dynamic>).length, 2);

    await _disposeApp(tester, container);
  });

  testWidgets(
      'b. a second searched exercise can be added and all picks remain selected',
      (WidgetTester tester) async {
    final (ProviderContainer container, FakeMayosApi fake) =
        await _openSkippedExercisesStep(tester);

    final Finder burpeeChip = find.byKey(const Key('skipped_exercise_1160'));
    await tester.tap(burpeeChip);
    await tester.pump();

    await _searchAndTapResult(
      tester,
      query: 'Bench',
      exerciseId: 'bench_press',
    );
    await tester.tap(find.byKey(const ValueKey<String>('exercise.detail.use')));
    await _pumpUntilAbsent(tester, find.byType(ExercisePickerDialog));

    await _searchAndTapResult(
      tester,
      query: 'Cable',
      exerciseId: 'cable_fly',
    );
    await tester.tap(find.byKey(const ValueKey<String>('exercise.detail.use')));
    await _pumpUntilAbsent(tester, find.byType(ExercisePickerDialog));

    expect(find.byKey(const Key('skipped_exercises_search')), findsOneWidget);
    expect(tester.widget<FilterChip>(burpeeChip).selected, isTrue);
    final Finder benchChip =
        find.byKey(const Key('skipped_exercise_bench_press'));
    final Finder cableChip =
        find.byKey(const Key('skipped_exercise_cable_fly'));
    expect(benchChip, findsOneWidget);
    expect(tester.widget<InputChip>(benchChip).selected, isTrue);
    expect(cableChip, findsOneWidget);
    expect(tester.widget<InputChip>(cableChip).selected, isTrue);

    await tester.tap(find.byKey(const Key('onboarding_continue')));
    await _pumpUntilAbsent(
      tester,
      find.byKey(const Key('skipped_exercises_search')),
    );

    final List<dynamic> saved =
        fake.intakeAnswers['skipped_exercises']! as List<dynamic>;
    expect(saved.length, 3);
    expect(
      saved,
      containsAll(<Map<String, String>>[
        <String, String>{'exercise_id': '1160', 'exercise_name': 'Burpee'},
        <String, String>{
          'exercise_id': 'bench_press',
          'exercise_name': 'Bench Press',
        },
        <String, String>{
          'exercise_id': 'cable_fly',
          'exercise_name': 'Cable Fly',
        },
      ]),
    );

    await _disposeApp(tester, container);
  });

  testWidgets(
      'c. header Back returns to the search dialog, Cancel closes it, and earlier picks remain',
      (WidgetTester tester) async {
    final (ProviderContainer container, _) =
        await _openSkippedExercisesStep(tester);

    // Pick a suggested exercise and one searched exercise first.
    final Finder burpeeChip = find.byKey(const Key('skipped_exercise_1160'));
    await tester.tap(burpeeChip);
    await tester.pump();

    await _searchAndTapResult(
      tester,
      query: 'Bench',
      exerciseId: 'bench_press',
    );
    await tester.tap(find.byKey(const ValueKey<String>('exercise.detail.use')));
    await _pumpUntilAbsent(tester, find.byType(ExercisePickerDialog));

    // Open search again and preview Cable Fly, then press header Back.
    await _searchAndTapResult(
      tester,
      query: 'Cable',
      exerciseId: 'cable_fly',
    );
    final Finder headerBack = find.descendant(
      of: find.byType(ExerciseDetailScreen),
      matching: find.byIcon(Icons.arrow_back),
    );
    expect(headerBack, findsOneWidget);
    await tester.tap(headerBack);
    await _pumpUntilAbsent(tester, find.byType(ExerciseDetailScreen));

    // Back closed only the preview; the search dialog and its results remain.
    expect(find.byType(ExercisePickerDialog), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('exercise.picker.cable_fly')),
      findsOneWidget,
    );

    // Cancel closes the search dialog without adding Cable Fly.
    final Finder cancelButton = find.descendant(
      of: find.byType(ExercisePickerDialog),
      matching: find.text('Cancel'),
    );
    await tester.tap(cancelButton);
    await _pumpUntilAbsent(tester, find.byType(ExercisePickerDialog));

    // Earlier picks remain selected on the same onboarding question.
    expect(find.byKey(const Key('skipped_exercises_search')), findsOneWidget);
    expect(tester.widget<FilterChip>(burpeeChip).selected, isTrue);
    expect(
      find.byKey(const Key('skipped_exercise_bench_press')),
      findsOneWidget,
    );
    expect(
      find.byKey(const Key('skipped_exercise_cable_fly')),
      findsNothing,
    );

    await _disposeApp(tester, container);
  });

  testWidgets(
      'd. navigating to /exercise/<id> through the router while not onboarded still lands on onboarding',
      (WidgetTester tester) async {
    final (ProviderContainer container, _) =
        await _openSkippedExercisesStep(tester);

    container.read(routerProvider).go('$exerciseDetailPath/bench_press');
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.byType(ExerciseDetailScreen), findsNothing);
    expect(find.byType(OnboardingScreen), findsOneWidget);
    expect(
      container.read(routerProvider).routeInformationProvider.value.uri.path,
      onboardingPath,
    );

    await _disposeApp(tester, container);
  });
}
