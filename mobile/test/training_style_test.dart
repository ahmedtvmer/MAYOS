import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/training_style_copy.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/profile/profile_screen.dart';
import 'package:mayos_mobile/src/features/player/program/program_tab.dart';
import 'package:mayos_mobile/src/features/player/workout/stretch_finisher_card.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

// The Training style setting, its one-time offer and the finishing stretches
// (#1339).

const TrainingStyleCopy _en = TrainingStyleCopy('en');
const TrainingStyleCopy _ar = TrainingStyleCopy('ar');
const List<String> _muscles = <String>[
  'quads', 'hamstrings', 'glutes', 'calves',
  'chest', 'back', 'shoulders', 'triceps',
];

FakeMayosApi _fake() => FakeMayosApi()
  ..issuedToken = 'style-token'
  ..currentUsername = 'style-player'
  ..tokenValid = true
  ..profileExists = true
  ..currentGoal = 'build_muscle'
  ..programVersion = 3
  ..offersTrainingStyle = true;

Future<void> _pump(WidgetTester tester, FakeMayosApi fake, Widget screen,
    {String language = 'en', double textScale = 1}) async {
  tester.view.physicalSize = const Size(390, 5000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  fake.displayLanguage = language;
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('style-token');
  final ProviderContainer container = ProviderContainer(overrides: <Override>[
    apiClientProvider.overrideWith((ref) => ApiClient(
        tokens: tokens, baseUrl: 'http://test.local', adapter: fake.adapter)),
    tokenStoreProvider.overrideWithValue(tokens),
    systemDisplayLanguageProvider.overrideWithValue(language),
    deviceTimezoneProvider.overrideWithValue(Future<String>.value('UTC')),
    deviceTimezoneOrNullProvider
        .overrideWith((ref) => Future<String?>.value('UTC')),
    draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
    workoutCacheStoreProvider.overrideWithValue(InMemoryWorkoutCacheStore()),
    baselineCacheStoreProvider.overrideWithValue(InMemoryBaselineCacheStore()),
    activeWorkoutStoreProvider.overrideWithValue(InMemoryActiveWorkoutStore()),
  ]);
  addTearDown(container.dispose);
  await tester.runAsync(
      () => container.read(authControllerProvider.notifier).initialize());
  await tester.pumpWidget(UncontrolledProviderScope(
    container: container,
    child: MaterialApp(
      theme: MayosTheme.darkForLanguage(language),
      builder: (BuildContext context, Widget? child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: Directionality(
          textDirection:
              language == 'ar' ? TextDirection.rtl : TextDirection.ltr,
          child: child!,
        ),
      ),
      home: Scaffold(body: screen),
    ),
  ));
  await tester.pumpAndSettle();
}

Future<void> _tapKey(WidgetTester tester, Key key) async {
  await tester.ensureVisible(find.byKey(key));
  await tester.tap(find.byKey(key));
  await tester.pumpAndSettle();
}

const Key _hybrid = ValueKey<String>('training_style.hybrid');
const Key _gym = ValueKey<String>('training_style.gym');
const Key _save = Key('save_profile_button');

void main() {
  test('every stretch has words in both languages', () {
    for (final TrainingStyleCopy copy in <TrainingStyleCopy>[_en, _ar]) {
      for (final String muscle in _muscles) {
        expect(copy.muscle(muscle), isNotEmpty);
        expect(copy.name(muscle), isNotEmpty);
        expect(copy.steps(muscle), endsWith('.'));
      }
    }
  });

  test('a stretch from a newer server is left out', () {
    expect(
        TrainingStyleCopy.known(const <ProgramStretch>[
          ProgramStretch(muscle: 'neck'),
          ProgramStretch(muscle: 'chest'),
        ]).map((ProgramStretch stretch) => stretch.muscle),
        <String>['chest']);
  });

  test('a program day and a saved workout keep the stretches', () {
    final Map<String, dynamic> json = <String, dynamic>{
      'day_name': 'Push',
      'day_order': 1,
      'exercises': <dynamic>[],
      'stretches': <dynamic>[
        <String, dynamic>{
          'muscle': 'chest', 'image_path': 'images/1.jpg',
          'seconds': 30, 'per_side': false,
        },
      ],
    };
    final ProgramDay day = ProgramDay.fromJson(json);
    expect(ProgramDay.fromJson(day.toJson()).stretches.single.imagePath,
        'images/1.jpg');
    expect(
        ProgramDay.fromJson(<String, dynamic>{...json}..remove('stretches'))
            .stretches,
        isEmpty);

    final ActiveWorkout workout = ActiveWorkout(
      id: 'w', accountId: 'a', startedAt: '2026-12-31T10:00:00Z',
      dayOrder: 1, dayName: 'Push',
      exercises: const <ActiveWorkoutExercise>[],
      stretches: day.stretches,
      baselines: const <String, BaselineExercise>{},
    );
    expect(ActiveWorkout.fromJson(workout.toJson()).stretches.single.muscle,
        'chest');
    final ActiveWorkout skipped =
        workout.copyWith(stretches: const <ProgramStretch>[]);
    expect(ActiveWorkout.fromJson(skipped.toJson()).stretches, isEmpty);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('the finishing card shows the stretches and Skip in $language',
        (tester) async {
      final TrainingStyleCopy copy = TrainingStyleCopy(language);
      bool skipped = false;
      await _pump(
        tester,
        _fake(),
        SingleChildScrollView(
          child: StretchFinisherCard(
            stretches: const <ProgramStretch>[
              ProgramStretch(muscle: 'chest'),
              ProgramStretch(muscle: 'shoulders', perSide: true),
            ],
            onSkip: () => skipped = true,
          ),
        ),
        language: language,
        textScale: 2,
      );
      expect(find.text(copy.finishTitle), findsOneWidget);
      expect(find.text(copy.name('chest')), findsOneWidget);
      expect(find.text(copy.steps('shoulders')), findsOneWidget);
      expect(find.text(copy.hold(const ProgramStretch(muscle: 'chest'))),
          findsOneWidget);
      expect(
          find.text(copy.hold(
              const ProgramStretch(muscle: 'shoulders', perSide: true))),
          findsOneWidget);
      expect(find.text(copy.stopIfItHurts), findsOneWidget);
      await _tapKey(tester, const ValueKey<String>('logger.stretches.skip'));
      expect(skipped, isTrue);
      expect(tester.takeException(), isNull);
    });

    testWidgets('Hybrid is saved, then a new program waits for a yes in $language',
        (tester) async {
      final TrainingStyleCopy copy = TrainingStyleCopy(language);
      final FakeMayosApi fake = _fake();
      await _pump(tester, fake, const ProfileScreen(), language: language);
      expect(find.text(copy.cardioDays), findsNothing);

      await _tapKey(tester, _hybrid);
      expect(find.text(copy.cardioDaysBody), findsOneWidget);
      await _tapKey(tester, const ValueKey<String>('training_style.days.3'));
      await _tapKey(tester, _save);
      expect(fake.profileUpdateBodies.last,
          <String, dynamic>{'training_style': 'hybrid', 'hybrid_cardio_days': 3});
      expect(find.text(copy.changed('hybrid')), findsOneWidget);
      expect(fake.acceptProgramDesignOfferRequests, 0);

      await _tapKey(tester, const Key('training_style_new_program'));
      expect(fake.acceptProgramDesignOfferRequests, 1);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('no card when there is no stretch', (tester) async {
    await _pump(tester, _fake(),
        StretchFinisherCard(stretches: const <ProgramStretch>[], onSkip: () {}));
    expect(find.byKey(const ValueKey<String>('logger.stretches')), findsNothing);
  });

  testWidgets('going back to Gym can keep the program', (tester) async {
    final FakeMayosApi fake = _fake()
      ..trainingStyle = 'hybrid'
      ..hybridCardioDays = 2;
    await _pump(tester, fake, const ProfileScreen());
    await _tapKey(tester, _gym);
    await _tapKey(tester, _save);
    expect(fake.profileUpdateBodies.last, <String, dynamic>{'training_style': 'gym'});
    expect(find.text(_en.changed('gym')), findsOneWidget);
    await _tapKey(tester, const Key('training_style_keep_program'));
    expect(fake.acceptProgramDesignOfferRequests, 0);
    expect(fake.offerProgramDesignRegeneration, isFalse);
  });

  testWidgets('fat loss has no days to pick', (tester) async {
    await _pump(
        tester,
        _fake()
          ..currentGoal = 'lose_fat'
          ..trainingStyle = 'hybrid',
        const ProfileScreen());
    expect(find.text(_en.fatLossCardio), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('training_style.days.2')),
        findsNothing);
  });

  testWidgets('a coached Player sees who chooses', (tester) async {
    await _pump(
        tester, _fake()..coachControlsProgram = true, const ProfileScreen());
    expect(find.text(_en.coachChooses), findsOneWidget);
    expect(find.byKey(_hybrid), findsNothing);
  });

  testWidgets('an older server shows no setting', (tester) async {
    await _pump(
        tester, _fake()..offersTrainingStyle = false, const ProfileScreen());
    expect(find.text(_en.title), findsNothing);
  });

  testWidgets('a program day lists its stretches', (tester) async {
    await _pump(
        tester,
        _fake()
          ..programDaysOverride = <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Push', 'day_order': 1,
              'warmup_exercises': <dynamic>[], 'exercises': <dynamic>[],
              'cardio': null,
              'stretches': <dynamic>[
                <String, dynamic>{'muscle': 'chest', 'seconds': 30, 'per_side': false},
                <String, dynamic>{'muscle': 'shoulders', 'seconds': 30, 'per_side': true},
              ],
            },
          ],
        const ProgramTab());
    expect(find.text('Chest · Shoulders'), findsOneWidget);
  });

  group('the one-time question before a new program', () {
    final Finder offer = find.text(_en.offerTitle);

    Future<FakeMayosApi> open(WidgetTester tester, {String? style}) async {
      final FakeMayosApi fake = _fake()
        ..trainingStyle = style
        ..offerProgramDesignRegeneration = true;
      await _pump(tester, fake, const ProgramTab());
      await tester.tap(find.text('Regenerate program'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Regenerate program').last);
      await tester.pumpAndSettle();
      return fake;
    }

    for (final String choice in <String>['hybrid', 'gym']) {
      testWidgets('$choice is saved before the program is made', (tester) async {
        final FakeMayosApi fake = await open(tester);
        expect(offer, findsOneWidget);
        expect(fake.acceptProgramDesignOfferRequests, 0);
        await _tapKey(tester, ValueKey<String>('training_style_offer.$choice'));
        expect(fake.trainingStyle, choice);
        expect(fake.acceptProgramDesignOfferRequests, 1);
      });
    }

    testWidgets('closing it changes nothing', (tester) async {
      final FakeMayosApi fake = await open(tester);
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      expect(offer, findsNothing);
      expect(fake.profileUpdateBodies, isEmpty);
      expect(fake.acceptProgramDesignOfferRequests, 0);
    });

    testWidgets('a Player who chose is not asked again', (tester) async {
      final FakeMayosApi fake = await open(tester, style: 'gym');
      expect(offer, findsNothing);
      expect(fake.acceptProgramDesignOfferRequests, 1);
    });
  });

  testWidgets('a style change in Program is made without more questions',
      (tester) async {
    final FakeMayosApi fake = _fake()
      ..trainingStyle = 'hybrid'
      ..offerProgramDesignRegeneration = true
      ..regenerationOfferReason = 'training_style_hybrid';
    await _pump(tester, fake, const ProgramTab());
    expect(find.text(_en.changed('hybrid')), findsOneWidget);
    expect(find.text(_en.keepThisOne), findsOneWidget);
    await tester.tap(find.text(_en.newProgram));
    await tester.pumpAndSettle();
    expect(fake.acceptProgramDesignOfferRequests, 1);
  });
}
