import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/workout_copy.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/starting_weight.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/workout/active_workout_controller.dart';
import 'package:mayos_mobile/src/features/player/workout/logger_card_widgets.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_logger_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

// The first-time weight help in the real logger (#1290). The rules themselves
// are in starting_weight_test.dart.

const String _account = 'account-alice';
const WorkoutCopy _en = WorkoutCopy('en');

/// Every request fails: the help never needs one.
FakeMayosApi _signedInFake(String languageCode) => FakeMayosApi()
  ..issuedToken = 'token-alice'
  ..currentUsername = 'alice'
  ..tokenValid = true
  ..profileExists = true
  ..recoveryEmail = 'alice@example.com'
  ..displayLanguage = languageCode
  ..prescriptionOffline = true
  ..baselinesFails = true
  ..programVersion = 3;

ActiveWorkout _workout({
  String exerciseId = 'machine_press',
  String name = 'Machine Press',
  String equipment = 'leverage machine',
}) =>
    ActiveWorkout(
      id: 'workout',
      accountId: _account,
      clientSessionId: '11111111-1111-4111-8111-111111111111',
      startedAt: DateTime.now()
          .subtract(const Duration(minutes: 10))
          .toUtc()
          .toIso8601String(),
      dayOrder: 1,
      dayName: 'Upper',
      programVersion: 3,
      historyKnown: true,
      exercises: <ActiveWorkoutExercise>[
        ActiveWorkoutExercise(
          rowId: 'row-press',
          exercise: <String, dynamic>{
            'exercise_id': exerciseId,
            'exercise_name': name,
            'equipment': equipment,
            'target_sets': 3,
            'target_reps_min': 6,
            'target_reps_max': 8,
            'target_rpe': 8.0,
            'rest_seconds': 0,
            'notes': null,
          },
          sets: <ActiveWorkoutSet>[
            for (int i = 0; i < 3; i++) ActiveWorkoutSet(),
          ],
          prescriptionHint: const PrescriptionHint(reps: 6, rir: 2),
          effectiveSets: 3,
        ),
      ],
      baselines: const <String, BaselineExercise>{
        'cable_fly': BaselineExercise(
          exerciseId: 'cable_fly',
          sessionsLogged: 2,
          maxWeightKg: 30,
          bestE1rmKg: 40,
          lastSession: BaselineLastSession(
            performedDate: '2026-09-26',
            sets: <BaselineSet>[BaselineSet(weightKg: 30, reps: 10, rir: 2)],
          ),
        ),
      },
    );

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int i = 0; i < 40 && finder.evaluate().isEmpty; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
  await tester.pump(const Duration(milliseconds: 400));
}

/// Opens the logger over [workout] through the app-open Resume prompt.
Future<ActiveWorkoutController> _openLogger(
  WidgetTester tester, {
  ActiveWorkout? workout,
  String languageCode = 'en',
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final FakeMayosApi fake = _signedInFake(languageCode);
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
  await store.write(_account, workout ?? _workout());
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        themeModeStoreProvider
            .overrideWithValue(InMemoryThemeModeStore(ThemeMode.light)),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
        chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
        baselineCacheStoreProvider
            .overrideWithValue(InMemoryBaselineCacheStore()),
        activeWorkoutStoreProvider.overrideWithValue(store),
        deviceTimezoneProvider.overrideWithValue(Future<String>.value('UTC')),
        deviceTimezoneOrNullProvider
            .overrideWithValue(Future<String?>.value('UTC')),
        apiClientProvider.overrideWith((Ref ref) => ApiClient(
              tokens: tokens,
              baseUrl: 'http://test.local',
              adapter: fake.adapter,
            )),
      ],
      child: const MayosApp(),
    ),
  );
  final Finder resume =
      find.text(languageCode == 'ar' ? 'استئناف' : 'Resume');
  await _pumpUntilFound(tester, resume);
  await tester.tap(resume);
  await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));
  return ProviderScope.containerOf(
    tester.element(find.byType(WorkoutLoggerScreen)),
  ).read(activeWorkoutControllerProvider.notifier);
}

Finder _kg(int exercise, int set) =>
    find.byKey(ValueKey<String>('logger.cell.$exercise.$set.kg'));

Finder _inKg(int exercise, int set, String text) =>
    find.descendant(of: _kg(exercise, set), matching: find.text(text));

Finder _tick(int exercise, int set) =>
    find.byKey(ValueKey<String>('logger.tick.$exercise.$set'));

Future<void> _log(
  WidgetTester tester,
  ActiveWorkoutController controller,
  int set,
  double kg,
  int reps,
  double rir,
) async {
  await controller.updateCell(0, set, weightKg: kg, reps: reps, rir: rir);
  await tester.pump();
  if (!controller.workout!.exercises[0].sets[set].ticked) {
    await tester.tap(_tick(0, set));
  }
  await tester.pump(const Duration(milliseconds: 100));
}

void main() {
  testWidgets('the hint, one suggestion, then the Player\'s own weight',
      (WidgetTester tester) async {
    final ActiveWorkoutController controller = await _openLogger(tester);

    expect(find.text(_en.startingWeightHint(9)), findsOneWidget);
    expect(find.textContaining('20 kg'), findsNothing);
    expect(find.textContaining('3 sets · 6–8 reps · RIR ≥ 2'), findsOneWidget);

    await _log(tester, controller, 0, 30, 8, 4);
    expect(find.text(_en.startingWeightHint(9)), findsNothing);
    expect(find.text(_en.startingWeightUp('32.5')), findsOneWidget);
    expect(_inKg(0, 1, '32.5'), findsOneWidget);
    expect(_inKg(0, 2, '32.5'), findsOneWidget);

    // Editing the ticked set changes the suggestion; unticking removes it.
    await _log(tester, controller, 0, 30, 5, 0);
    expect(find.text(_en.startingWeightDown('27.5')), findsOneWidget);
    expect(_inKg(0, 1, '27.5'), findsOneWidget);
    await tester.tap(_tick(0, 0));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text(_en.startingWeightHint(9)), findsOneWidget);

    // The Player goes their own way on set 2: set 3 follows, without a note.
    await _log(tester, controller, 0, 30, 7, 2);
    expect(find.text(_en.startingWeightStay('30')), findsOneWidget);
    await _log(tester, controller, 1, 40, 6, 2);
    expect(find.byType(StartingWeightNoteLine), findsNothing);
    expect(_inKg(0, 2, '40'), findsOneWidget);
  });

  testWidgets('ticking an empty KG cell opens the keypad and saves nothing',
      (WidgetTester tester) async {
    final ActiveWorkoutController controller = await _openLogger(tester);
    await _log(tester, controller, 0, 30, 8, 4);

    await tester.tap(_tick(0, 1));
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('Machine Press · set 2 · Weight (kg)'), findsOneWidget);
    final ActiveWorkoutSet second = controller.workout!.exercises[0].sets[1];
    expect(second.ticked, isFalse);
    expect(second.weightKg, 0);
  });

  testWidgets('a swap follows the history of the exercise now in the card',
      (WidgetTester tester) async {
    final ActiveWorkoutController controller = await _openLogger(tester);

    await controller.replaceExercise(
      exerciseIndex: 0,
      replacementExercise: const ExerciseCatalogEntry(
        id: 'cable_fly', name: 'Cable Fly', equipment: 'cable'),
    );
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Cable Fly'), findsOneWidget);
    expect(find.byType(StartingWeightNoteLine), findsNothing);

    await controller.undoReplace(1);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text(_en.startingWeightHint(9)), findsOneWidget);

    await controller.replaceExercise(
      exerciseIndex: 0,
      replacementExercise: const ExerciseCatalogEntry(
        id: 'bicep_curl', name: 'Bicep Curl', equipment: 'dumbbell'),
    );
    await tester.pump(const Duration(milliseconds: 100));
    // The app's default for a swapped-in exercise is 8-12 reps with 2 left.
    expect(find.text(_en.startingWeightHint(12)), findsOneWidget);
  });

  testWidgets('a bodyweight exercise gets no hint and no weight',
      (WidgetTester tester) async {
    await _openLogger(
      tester,
      workout: _workout(
        exerciseId: 'push_up', name: 'Push-Up', equipment: 'body weight'),
    );
    expect(find.text('Push-Up'), findsOneWidget);
    expect(find.byType(StartingWeightNoteLine), findsNothing);
    expect(find.textContaining('20 kg'), findsNothing);
  });

  testWidgets('the logger shows the Arabic note in Arabic',
      (WidgetTester tester) async {
    final ActiveWorkoutController controller =
        await _openLogger(tester, languageCode: 'ar');
    const WorkoutCopy copy = WorkoutCopy('ar');
    expect(find.text(copy.startingWeightHint(9)), findsOneWidget);
    await _log(tester, controller, 0, 30, 8, 4);
    expect(find.text(copy.startingWeightUp('32.5')), findsOneWidget);
  });

  test('the approved wording, in both languages', () {
    expect(_en.startingWeightHint(9),
        'First time? Pick a weight you could lift for about 9 reps. Not sure? Start lighter.');
    expect(_en.startingWeightUp('32.5'), 'That was light. Try about 32.5 kg next.');
    expect(_en.startingWeightStay('30'), 'Good weight. Stay at 30 kg.');
    expect(_en.startingWeightDown('27.5'), 'That was heavy. Try about 27.5 kg next.');
    expect(_en.startingWeightMoreReps('4'), 'Stay at 4 kg and do a few more reps.');
    expect(_en.startingWeightFewerReps('2'), 'Stay at 2 kg and do fewer reps.');

    const WorkoutCopy ar = WorkoutCopy('ar');
    expect(ar.startingWeightHint(9),
        'أول مرة؟ اختار وزن تقدر تعمل بيه حوالي \u20669\u2069 تكرارات. مش متأكد؟ ابدأ أخف.');
    expect(ar.startingWeightHint(12), contains('\u206612\u2069 تكرار.'));
    expect(ar.startingWeightUp('32.5'),
        'الوزن ده كان خفيف. جرّب حوالي \u206632.5 kg\u2069 المجموعة الجاية.');
    expect(ar.startingWeightStay('30'),
        'الوزن ده مناسب. خليك على \u206630 kg\u2069.');
    expect(ar.startingWeightDown('27.5'),
        'الوزن ده كان تقيل. جرّب حوالي \u206627.5 kg\u2069 المجموعة الجاية.');
    expect(ar.startingWeightMoreReps('4'),
        'خليك على \u20664 kg\u2069 وزوّد كام تكرار.');
    expect(ar.startingWeightFewerReps('2'),
        'خليك على \u20662 kg\u2069 وقلّل كام تكرار.');
  });

  testWidgets('every note fits a 360 px phone at 2x text in both languages',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    const List<StartingWeightNote> notes = <StartingWeightNote>[
      StartingWeightNote.hint(12),
      StartingWeightNote.nextSet(StartingWeightNoteKind.up, 132.5),
      StartingWeightNote.nextSet(StartingWeightNoteKind.stay, 132.5),
      StartingWeightNote.nextSet(StartingWeightNoteKind.down, 132.5),
      StartingWeightNote.nextSet(StartingWeightNoteKind.moreReps, 132.5),
      StartingWeightNote.nextSet(StartingWeightNoteKind.fewerReps, 132.5),
    ];
    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(MaterialApp(
        locale: Locale(language),
        supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        theme: MayosTheme.lightForLanguage(language),
        builder: (BuildContext context, Widget? child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: const TextScaler.linear(2)),
          child: child!,
        ),
        home: Scaffold(
          body: SingleChildScrollView(
            padding: const EdgeInsets.all(16),
            child: Column(
              children: <Widget>[
                for (final StartingWeightNote note in notes)
                  StartingWeightNoteLine(note: note),
              ],
            ),
          ),
        ),
      ));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull, reason: language);
      expect(find.byType(StartingWeightNoteLine), findsNWidgets(notes.length));
      final double icon = tester.getCenter(find.byIcon(Icons.info_outline)).dx;
      final double text = tester
          .getCenter(find.text(WorkoutCopy(language).startingWeightHint(12)))
          .dx;
      // The icon leads: left in English, right in Arabic.
      expect(icon < text, language == 'en');
    }
  });
}
