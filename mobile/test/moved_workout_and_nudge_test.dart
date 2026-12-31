import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/local_reminders.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/notification_taps.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/tour/tab_guide_controller.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_logger_screen.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/fake_analytics_client.dart';
import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';
import 'support/fake_guides_seen_retry_store.dart';

const String _account = 'account-alice';

const Map<String, dynamic> _wedToThu = <String, dynamic>{
  'pause_id': 'p-moved',
  'starts_on': '2026-12-23',
  'ends_on': '2026-12-23',
  'created_at': '2026-12-23T10:00:00Z',
  'moved_to': '2026-12-24',
};

class _TrackingReminderScheduler implements LocalReminderScheduler {
  int replaceAllCalls = 0;

  @override
  bool get isSupported => true;

  @override
  Future<bool> requestPermission() async => true;

  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {
    replaceAllCalls += 1;
  }

  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {}

  @override
  set onAction(void Function(DailyReminderAction action)? handler) {}
}

Future<void> _pumpUntilFound(
  WidgetTester tester,
  Finder finder, {
  int attempts = 50,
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
  fail('Timed out after $attempts attempts waiting for $finder');
}

FakeMayosApi _signedInFake({
  String displayLanguage = 'en',
  List<int> weekdays = const <int>[1, 3, 5],
  List<Map<String, dynamic>> pauses = const <Map<String, dynamic>>[],
  List<Map<String, dynamic>>? selfAlerts,
}) {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  fake.displayLanguage = displayLanguage;
  fake.scheduleVersions = <Map<String, dynamic>>[
    <String, dynamic>{
      'schedule_id': 's1',
      'weekdays': weekdays,
      'timezone': 'UTC',
      'effective_from': '2026-12-01',
      'created_at': '2026-12-01T00:00:00Z',
    },
  ];
  fake.trainingPauses = List<Map<String, dynamic>>.from(pauses);
  if (selfAlerts != null) {
    fake.selfAlerts = selfAlerts;
  }
  return fake;
}

List<Map<String, dynamic>> _fourExerciseCardioDays() => <Map<String, dynamic>>[
      <String, dynamic>{
        'day_name': 'Upper A',
        'day_order': 1,
        'week_order': 1,
        'warmup_exercises': <Map<String, dynamic>>[
          <String, dynamic>{
            'exercise_id': 'band_pull_apart',
            'exercise_name': 'Band Pull-Apart',
            'sets': 2,
            'reps': 15,
          },
        ],
        'cardio': <String, dynamic>{
          'machine': 'treadmill',
          'minutes': 20,
          'speed_kmh': 6.0,
          'incline_pct': 3.0,
        },
        'exercises': <Map<String, dynamic>>[
          for (int i = 1; i <= 4; i++)
            <String, dynamic>{
              'exercise_id': 'ex_$i',
              'exercise_name': 'Exercise $i',
              'target_sets': 3,
              'target_reps_min': 8,
              'target_reps_max': 12,
              'target_rpe': 8.0,
              'rest_seconds': 120,
            },
        ],
      },
    ];

ActiveWorkout _storedWorkoutWithCardio() => ActiveWorkout(
      id: 'aw-old',
      accountId: _account,
      startedAt: '2026-12-23T08:00:00.000Z',
      dayOrder: 2,
      dayName: 'Lower B',
      programVersion: 1,
      cardio: const <WorkoutCardio>[
        WorkoutCardio(
          entryId: 'cardio-old',
          machine: 'treadmill',
          minutes: 15,
        ),
      ],
      exercises: <ActiveWorkoutExercise>[
        ActiveWorkoutExercise(
          exercise: <String, dynamic>{
            'exercise_id': 'squat',
            'exercise_name': 'Back Squat',
            'target_sets': 3,
            'target_reps_min': 5,
            'target_reps_max': 8,
            'target_rpe': 8.0,
            'rest_seconds': 180,
          },
          sets: <ActiveWorkoutSet>[
            ActiveWorkoutSet(weightKg: 100, reps: 5, rir: 2, ticked: true),
          ],
        ),
      ],
      baselines: <String, BaselineExercise>{},
    );

Future<ProviderContainer> _pumpApp(
  WidgetTester tester,
  FakeMayosApi fake, {
  DateTime? now,
  InMemoryActiveWorkoutStore? activeStore,
  FakeAnalyticsClient? analytics,
  _TrackingReminderScheduler? reminderScheduler,
  String languageCode = 'en',
  bool waitForHome = true,
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  await tester.pumpWidget(const SizedBox());
  await tester.pump();

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  final InMemoryDisplayLanguageStore languageStore =
      InMemoryDisplayLanguageStore()
        ..value = languageCode
        ..accountValues[_account] = languageCode;
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore()),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
        chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
        baselineCacheStoreProvider
            .overrideWithValue(InMemoryBaselineCacheStore()),
        activeWorkoutStoreProvider
            .overrideWithValue(activeStore ?? InMemoryActiveWorkoutStore()),
        guidesSeenRetryStoreProvider.overrideWithValue(FakeGuidesSeenRetryStore()),
        displayLanguageStoreProvider.overrideWithValue(languageStore),
        analyticsClientProvider.overrideWithValue(
          analytics ?? FakeAnalyticsClient(),
        ),
        if (now != null) clockProvider.overrideWithValue(() => now),
        if (reminderScheduler != null)
          localReminderSchedulerProvider.overrideWithValue(reminderScheduler),
        deviceTimezoneProvider.overrideWithValue(Future<String>.value('UTC')),
        deviceTimezoneOrNullProvider
            .overrideWithValue(Future<String?>.value('UTC')),
        apiClientProvider.overrideWith((ref) {
          final ApiClient client = ApiClient(
            tokens: ref.watch(tokenStoreProvider),
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
          );
          client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
          return client;
        }),
      ],
      child: const MayosApp(),
    ),
  );
  if (waitForHome) {
    await _pumpUntilFound(
      tester,
      find.text(languageCode == 'ar' ? 'الرئيسية' : 'Home'),
    );
  }
  return ProviderScope.containerOf(tester.element(find.byType(MayosApp)));
}

void main() {
  setUp(resetNotificationTapsForTest);
  tearDown(resetNotificationTapsForTest);

  group('Home with a moved workout', () {
    final List<Map<String, dynamic>> wedToThuPause = <Map<String, dynamic>>[
      <String, dynamic>{
        'pause_id': 'p1',
        'starts_on': '2026-12-23',
        'ends_on': '2026-12-23',
        'created_at': '2026-12-23T09:00:00Z',
        'moved_to': '2026-12-24',
      },
    ];

    testWidgets('shows rest card on the day of the move with next day Thu',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake(
        weekdays: const <int>[1, 3, 5],
        pauses: wedToThuPause,
      );
      await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('home.restDay')));

      expect(find.byKey(const ValueKey<String>('home.restDay')), findsOneWidget);
      expect(find.textContaining('· Thu'), findsOneWidget);
      expect(find.text('Log workout'), findsNothing);
    });

    testWidgets('shows normal session card on the moved-to day (Thursday)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake(
        weekdays: const <int>[1, 3, 5],
        pauses: wedToThuPause,
      );
      await _pumpApp(tester, fake, now: DateTime(2026, 12, 24, 10));
      await _pumpUntilFound(tester, find.text('Log workout'));

      expect(find.byKey(const ValueKey<String>('home.restDay')), findsNothing);
      expect(find.text('Next session · Thu'), findsOneWidget);
      expect(find.text('Log workout'), findsOneWidget);
    });

    testWidgets('shows normal session card on the day after (Friday)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake(
        weekdays: const <int>[1, 3, 5],
        pauses: wedToThuPause,
      );
      await _pumpApp(tester, fake, now: DateTime(2026, 12, 25, 10));
      await _pumpUntilFound(tester, find.text('Log workout'));

      expect(find.byKey(const ValueKey<String>('home.restDay')), findsNothing);
      expect(find.text('Next session · Fri'), findsOneWidget);
      expect(find.text('Log workout'), findsOneWidget);
    });
  });

  group('Refresh after Tomorrow', () {
    testWidgets(
        'tapping Tomorrow on Home refreshes Home, Nutrition revision, and local reminders',
        (WidgetTester tester) async {
      final _TrackingReminderScheduler scheduler = _TrackingReminderScheduler();
      final FakeMayosApi fake = _signedInFake(
        weekdays: const <int>[1, 3, 5],
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      fake.onMoveWorkoutToTomorrow = () {
        fake.trainingPauses = <Map<String, dynamic>>[
          <String, dynamic>{
            'pause_id': 'p-moved',
            'starts_on': '2026-12-23',
            'ends_on': '2026-12-23',
            'created_at': '2026-12-23T10:00:00Z',
            'moved_to': '2026-12-24',
          },
        ];
      };

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        reminderScheduler: scheduler,
      );
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('needs_attention.action.tomorrow')));
      expect(find.text('Log workout'), findsOneWidget);

      final int scheduleRevBefore =
          container.read(trainingScheduleRevisionProvider);
      final int nutritionRevBefore =
          container.read(playerNutritionRevisionProvider);
      final int scheduleRequestsBefore = fake.scheduleRequests;
      final int selfAlertsBefore = fake.selfAlertsRequests;
      final int remindersBefore = fake.localReminderRequests;

      await tester.tap(
          find.byKey(const ValueKey<String>('needs_attention.action.tomorrow')));
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('home.restDay')));

      expect(fake.moveWorkoutToTomorrowRequests, 1);
      expect(
        container.read(trainingScheduleRevisionProvider),
        greaterThan(scheduleRevBefore),
      );
      expect(
        container.read(playerNutritionRevisionProvider),
        greaterThan(nutritionRevBefore),
      );
      expect(fake.scheduleRequests, greaterThan(scheduleRequestsBefore));
      expect(fake.selfAlertsRequests, greaterThan(selfAlertsBefore));
      expect(fake.localReminderRequests, greaterThan(remindersBefore));
      expect(find.byKey(const ValueKey<String>('home.restDay')), findsOneWidget);
      expect(find.textContaining('· Thu'), findsOneWidget);
      expect(
        find.text("Wednesday's workout moved to Thursday."),
        findsOneWidget,
      );
    });

    for (final (String lang, String button, String line, String back)
        in <(String, String, String, String)>[
      (
        'en',
        'Move to Thursday',
        "Wednesday's workout is moved to Thursday.",
        "Wednesday's workout is back.",
      ),
      (
        'ar',
        'انقله للخميس',
        'تمرين الأربعاء اتنقل للخميس.',
        'تمرين الأربعاء رجع مكانه.',
      ),
    ]) {
      for (final bool fromMessage in <bool>[true, false]) {
        testWidgets(
            'Undo from ${fromMessage ? 'the message' : 'Home'} brings the workout back ($lang)',
            (WidgetTester tester) async {
          final _TrackingReminderScheduler scheduler =
              _TrackingReminderScheduler();
          final FakeMayosApi fake = _signedInFake(
            displayLanguage: lang,
            selfAlerts: <Map<String, dynamic>>[
              <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
            ],
          );
          fake.onMoveWorkoutToTomorrow =
              () => fake.trainingPauses = <Map<String, dynamic>>[_wedToThu];
          final ProviderContainer container = await _pumpApp(
            tester,
            fake,
            now: DateTime(2026, 12, 23, 10),
            languageCode: lang,
            reminderScheduler: scheduler,
          );
          final Finder move = find.byKey(
              const ValueKey<String>('needs_attention.action.tomorrow'));
          await _pumpUntilFound(tester, move);
          expect(find.descendant(of: move, matching: find.text(button)),
              findsOneWidget);
          await tester.tap(move);
          final Finder row =
              find.byKey(const ValueKey<String>('home.movedWorkout'));
          await _pumpUntilFound(tester, row);
          expect(find.descendant(of: row, matching: find.text(line)),
              findsOneWidget);

          final int nutritionBefore =
              container.read(playerNutritionRevisionProvider);
          final int remindersBefore = fake.localReminderRequests;
          if (fromMessage) {
            await _pumpUntilFound(tester, find.byType(SnackBarAction));
            await tester.tap(find.byType(SnackBarAction));
          } else {
            await tester.tap(find
                .byKey(const ValueKey<String>('home.movedWorkout.undo')));
          }
          await _pumpUntilFound(tester, find.text(back));

          expect(fake.undoMoveRequests, 1);
          expect(row, findsNothing);
          expect(find.byKey(const ValueKey<String>('home.restDay')), findsNothing);
          expect(container.read(playerNutritionRevisionProvider),
              greaterThan(nutritionBefore));
          expect(fake.localReminderRequests, greaterThan(remindersBefore));
        });
      }
    }

    testWidgets('a plain rest day has no Undo', (WidgetTester tester) async {
      await _pumpApp(tester, _signedInFake(),
          now: DateTime(2026, 12, 24, 10));
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('home.restDay')));
      expect(find.byKey(const ValueKey<String>('home.movedWorkout')),
          findsNothing);
    });

    testWidgets('a failed Undo is told and can be tried again',
        (WidgetTester tester) async {
      final FakeMayosApi fake =
          _signedInFake(pauses: <Map<String, dynamic>>[_wedToThu])
            ..undoMoveStatusCode = 500;
      await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      final Finder undo =
          find.byKey(const ValueKey<String>('home.movedWorkout.undo'));
      await _pumpUntilFound(tester, undo);
      await tester.tap(undo);
      await _pumpUntilFound(
          tester, find.text("Couldn't undo it now. Try again from Home."));
      expect(undo, findsOneWidget);
      fake.undoMoveStatusCode = 200;
      await tester.tap(undo);
      await _pumpUntilFound(tester, find.text("Wednesday's workout is back."));
      expect(undo, findsNothing);
    });

    testWidgets('Undo with no move left says so and refreshes Home',
        (WidgetTester tester) async {
      final FakeMayosApi fake =
          _signedInFake(pauses: <Map<String, dynamic>>[_wedToThu]);
      await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      final Finder undo =
          find.byKey(const ValueKey<String>('home.movedWorkout.undo'));
      await _pumpUntilFound(tester, undo);
      fake.trainingPauses = <Map<String, dynamic>>[];
      await tester.tap(undo);
      await _pumpUntilFound(
          tester, find.text('There is no moved workout to undo now.'));
      expect(undo, findsNothing);
    });

    testWidgets(
        'raising only playerNutritionRevisionProvider makes no new Home or alerts request',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake(
        weekdays: const <int>[1, 3, 5],
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
      );
      await _pumpUntilFound(
        tester,
        find.byKey(const ValueKey<String>('needs_attention.action.tomorrow')),
      );

      final int scheduleRequestsBefore = fake.scheduleRequests;
      final int activeProgramBefore = fake.activeProgramRequests;
      final int selfAlertsBefore = fake.selfAlertsRequests;

      container.read(playerNutritionRevisionProvider.notifier).state++;
      await tester.pumpAndSettle();

      expect(fake.scheduleRequests, scheduleRequestsBefore);
      expect(fake.activeProgramRequests, activeProgramBefore);
      expect(fake.selfAlertsRequests, selfAlertsBefore);
    });

    for (final (String lang, String expected) in <(String, String)>[
      ('en', "Today's workout is already logged 💪"),
      ('ar', 'تمرين النهارده متسجل 💪'),
    ]) {
      testWidgets('Tomorrow 409 shows already-logged message ($lang)',
          (WidgetTester tester) async {
        final FakeMayosApi fake = _signedInFake(
          displayLanguage: lang,
          selfAlerts: <Map<String, dynamic>>[
            <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
          ],
        );
        fake.moveWorkoutToTomorrowStatusCode = 409;

        await _pumpApp(
          tester,
          fake,
          now: DateTime(2026, 12, 23, 10),
          languageCode: lang,
        );
        await _pumpUntilFound(
          tester,
          find.byKey(const ValueKey<String>('needs_attention.action.tomorrow')),
        );
        await tester.tap(find
            .byKey(const ValueKey<String>('needs_attention.action.tomorrow')));
        await _pumpUntilFound(tester, find.text(expected));
        expect(find.text(expected), findsOneWidget);
      });
    }
  });

  group('20 min session', () {
    testWidgets(
        'starts without cardio or warm-up and keeps no cardio after reopen and restart',
        (WidgetTester tester) async {
      final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      final FakeMayosApi fake = _signedInFake(
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      fake.programDaysOverride = _fourExerciseCardioDays();

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: store,
        analytics: analytics,
      );
      await _pumpUntilFound(
        tester,
        find.byKey(const ValueKey<String>('needs_attention.action.short')),
      );

      await tester
          .tap(find.byKey(const ValueKey<String>('needs_attention.action.short')));
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));

      final ActiveWorkout? active =
          container.read(activeWorkoutControllerProvider).workout;
      expect(active, isNotNull);
      expect(active!.exercises.length, 3);
      for (final ActiveWorkoutExercise ex in active.exercises) {
        expect(ex.sets.length, 2);
      }
      expect(active.warmupMovements, isEmpty);
      expect(active.cardio, isEmpty);
      expect(find.byKey(const ValueKey<String>('logger.cardio.machine.0')),
          findsNothing);
      expect(
        analytics.events.where((Map<String, Object> e) =>
            e['event'] == 'workout_started'),
        hasLength(1),
      );

      // Leave logger and reopen it: cardio must still stay absent.
      container.read(routerProvider).pop();
      await tester.pumpAndSettle();
      container.read(routerProvider).push('$logWorkoutPath/1');
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));
      expect(container.read(activeWorkoutControllerProvider).workout!.cardio,
          isEmpty);
      expect(find.byKey(const ValueKey<String>('logger.cardio.machine.0')),
          findsNothing);

      // Simulate app restart via JSON round-trip in a fresh store.
      final Map<String, dynamic> persistedJson =
          jsonDecode(jsonEncode((await store.read(_account))!.toJson()))
              as Map<String, dynamic>;
      final InMemoryActiveWorkoutStore restartedStore =
          InMemoryActiveWorkoutStore();
      await restartedStore.write(_account, ActiveWorkout.fromJson(persistedJson));

      final ProviderContainer restarted = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: restartedStore,
      );
      await tester.pumpAndSettle();
      // Resume the restored short workout from the open offer.
      await tester.tap(find.text('Resume'));
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));

      final ActiveWorkout? restored =
          restarted.read(activeWorkoutControllerProvider).workout;
      expect(restored, isNotNull);
      expect(restored!.cardio, isEmpty);
      expect(restored.warmupMovements, isEmpty);
      expect(find.byKey(const ValueKey<String>('logger.cardio.machine.0')),
          findsNothing);
    });

    testWidgets(
        'with an unfinished workout, choosing Resume opens the old workout with its cardio',
        (WidgetTester tester) async {
      final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
      await store.write(_account, _storedWorkoutWithCardio());
      final FakeMayosApi fake = _signedInFake(
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      fake.programDaysOverride = _fourExerciseCardioDays();

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: store,
      );
      await _pumpUntilFound(tester, find.text('Unfinished workout'));
      // Dismiss the open offer so we can tap 20 min on Home.
      await tester.tapAt(const Offset(10, 10));
      await tester.pumpAndSettle();

      await tester
          .tap(find.byKey(const ValueKey<String>('needs_attention.action.short')));
      await _pumpUntilFound(tester, find.text('Finish your current workout'));

      await tester.tap(find.text('Resume'));
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));

      final ActiveWorkout? active =
          container.read(activeWorkoutControllerProvider).workout;
      expect(active?.id, 'aw-old');
      expect(active?.cardio, hasLength(1));
    });

    testWidgets(
        'with an unfinished workout, choosing Discard starts the 20-min workout without cardio',
        (WidgetTester tester) async {
      final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
      await store.write(_account, _storedWorkoutWithCardio());
      final FakeMayosApi fake = _signedInFake(
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      fake.programDaysOverride = _fourExerciseCardioDays();

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: store,
      );
      await _pumpUntilFound(tester, find.text('Unfinished workout'));
      await tester.tapAt(const Offset(10, 10));
      await tester.pumpAndSettle();

      await tester
          .tap(find.byKey(const ValueKey<String>('needs_attention.action.short')));
      await _pumpUntilFound(tester, find.text('Finish your current workout'));

      await tester.tap(find.text('Discard'));
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));

      final ActiveWorkout? active =
          container.read(activeWorkoutControllerProvider).workout;
      expect(active, isNotNull);
      expect(active!.id, isNot('aw-old'));
      expect(active.cardio, isEmpty);
      expect(active.warmupMovements, isEmpty);
      expect(active.exercises.length, 3);
    });

    testWidgets('two taps in a row on 20 min start only one workout',
        (WidgetTester tester) async {
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      final FakeMayosApi fake = _signedInFake(
        selfAlerts: <Map<String, dynamic>>[
          <String, dynamic>{'kind': 'missed_days', 'details': <String, dynamic>{}},
        ],
      );
      fake.programDaysOverride = _fourExerciseCardioDays();

      await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        analytics: analytics,
      );
      await _pumpUntilFound(
        tester,
        find.byKey(const ValueKey<String>('needs_attention.action.short')),
      );

      final Completer<void> gate = Completer<void>();
      fake.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path == '/programs/active' && !gate.isCompleted) {
          await gate.future;
        }
      };

      final Finder shortButton =
          find.byKey(const ValueKey<String>('needs_attention.action.short'));
      await tester.tap(shortButton);
      await tester.pump();
      await tester.tap(shortButton);
      await tester.pump();

      gate.complete();
      await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));

      expect(
        analytics.events.where((Map<String, Object> e) =>
            e['event'] == 'workout_started'),
        hasLength(1),
      );
    });

    for (final (String lang, String noProg, String noDay, String loadErr)
        in <(String, String, String, String)>[
      (
        'en',
        'No program yet. Build one in Program first.',
        "Couldn't find today's workout. Try starting from Home.",
        "Couldn't do that now. Try again from Home.",
      ),
      (
        'ar',
        'لسه مفيش برنامج. اعمل برنامجك من تبويب البرنامج الأول.',
        'ملقيناش تمرين النهارده. جرّب تبدأه من الرئيسية.',
        'معرفناش نعملها دلوقتي. جرّب تاني من الرئيسية.',
      ),
    ]) {
      testWidgets('20 min no-program failure message shown in $lang',
          (WidgetTester tester) async {
        final FakeMayosApi noProgramApi = _signedInFake(displayLanguage: lang);
        noProgramApi.noActiveProgram = true;
        final ProviderContainer container = await _pumpApp(
          tester,
          noProgramApi,
          now: DateTime(2026, 12, 23, 10),
          languageCode: lang,
        );
        container.read(routerProvider).go('/home?nudge=short');
        await _pumpUntilFound(tester, find.text(noProg));
        expect(find.text(noProg), findsOneWidget);
      });

      testWidgets('20 min no-next-day failure message shown in $lang',
          (WidgetTester tester) async {
        final FakeMayosApi noDayApi = _signedInFake(displayLanguage: lang);
        noDayApi.programDaysOverride = <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Other Week',
            'day_order': 99,
            'week_order': 1,
            'exercises': <Map<String, dynamic>>[],
          },
        ];
        final ProviderContainer container = await _pumpApp(
          tester,
          noDayApi,
          now: DateTime(2026, 12, 23, 10),
          languageCode: lang,
        );
        container.read(routerProvider).go('/home?nudge=short');
        await _pumpUntilFound(tester, find.text(noDay));
        expect(find.text(noDay), findsOneWidget);
      });

      testWidgets('20 min load-failure message shown in $lang',
          (WidgetTester tester) async {
        final FakeMayosApi failApi = _signedInFake(displayLanguage: lang);
        final ProviderContainer container = await _pumpApp(
          tester,
          failApi,
          now: DateTime(2026, 12, 23, 10),
          languageCode: lang,
        );
        failApi.activeProgramFails = true;
        // Clear cached program so loadActiveProgram throws ApiException.
        await container
            .read(workoutCacheStoreProvider)
            .deleteForAccount(_account);
        container.read(routerProvider).go('/home?nudge=short');
        await _pumpUntilFound(tester, find.text(loadErr));
        expect(find.text(loadErr), findsOneWidget);
      });
    }
  });

  group('Opening from a notification', () {
    testWidgets('closed app launch notification buffers and runs exactly once',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      const NotificationAppLaunchDetails launch = NotificationAppLaunchDetails(
        true,
        notificationResponse: NotificationResponse(
          notificationResponseType:
              NotificationResponseType.selectedNotificationAction,
          actionId: '/home?nudge=tomorrow',
          payload: '/home?nudge=choose',
        ),
      );
      // Simulate both local_reminders and android_push checking launch details
      // before MayosApp attaches its listener.
      deliverLaunchNotification(launch);
      deliverLaunchNotification(launch);

      await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      await _pumpUntilFound(
        tester,
        find.text("Wednesday's workout moved to Thursday."),
      );
      expect(fake.moveWorkoutToTomorrowRequests, 1);
    });

    test(
        'JSON launch response handled once when push checks before handler is set',
        () {
      const NotificationAppLaunchDetails launch = NotificationAppLaunchDetails(
        true,
        notificationResponse: NotificationResponse(
          notificationResponseType:
              NotificationResponseType.selectedNotificationAction,
          actionId: 'add_glass',
          payload: '{"kind":"water","day":"2026-12-23"}',
        ),
      );
      // Push initializes first while localActionHandler is still null.
      deliverLaunchNotification(launch);

      final List<NotificationResponse> received = <NotificationResponse>[];
      localActionHandler = received.add;
      // Local reminders initializes second and checks launch details too.
      deliverLaunchNotification(launch);

      expect(received, hasLength(1));
      expect(received.single.actionId, 'add_glass');
      expect(received.single.payload, '{"kind":"water","day":"2026-12-23"}');
    });

    test('JSON launch response handled once when handler is set first', () {
      const NotificationAppLaunchDetails launch = NotificationAppLaunchDetails(
        true,
        notificationResponse: NotificationResponse(
          notificationResponseType:
              NotificationResponseType.selectedNotificationAction,
          actionId: 'taken',
          payload: '{"kind":"supplement","id":"creatine"}',
        ),
      );
      final List<NotificationResponse> received = <NotificationResponse>[];
      localActionHandler = received.add;

      deliverLaunchNotification(launch);
      deliverLaunchNotification(launch);

      expect(received, hasLength(1));
      expect(received.single.actionId, 'taken');
      expect(received.single.payload, '{"kind":"supplement","id":"creatine"}');
    });

    testWidgets('nudge from another tab runs once',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      final ProviderContainer container =
          await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      container.read(playerShellTabProvider.notifier).state =
          PlayerShellTab.nutrition.index;
      await tester.pumpAndSettle();

      container.read(routerProvider).go('/home?nudge=tomorrow');
      await _pumpUntilFound(
        tester,
        find.text("Wednesday's workout moved to Thursday."),
      );
      expect(fake.moveWorkoutToTomorrowRequests, 1);
    });

    testWidgets('nudge from another page (Settings) runs once',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      final ProviderContainer container =
          await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));
      container.read(routerProvider).push(settingsPath);
      await tester.pumpAndSettle();

      container.read(routerProvider).go('/home?nudge=tomorrow');
      await _pumpUntilFound(
        tester,
        find.text("Wednesday's workout moved to Thursday."),
      );
      expect(fake.moveWorkoutToTomorrowRequests, 1);
    });

    testWidgets('same nudge action twice runs twice after address reset',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      final ProviderContainer container =
          await _pumpApp(tester, fake, now: DateTime(2026, 12, 23, 10));

      container.read(routerProvider).go('/home?nudge=tomorrow');
      await _pumpUntilFound(
        tester,
        find.text("Wednesday's workout moved to Thursday."),
      );
      expect(fake.moveWorkoutToTomorrowRequests, 1);
      expect(
        container
            .read(routerProvider)
            .routeInformationProvider
            .value
            .uri
            .toString(),
        homePath,
      );

      // Second notification with the exact same action.
      container.read(routerProvider).go('/home?nudge=tomorrow');
      await tester.pumpAndSettle();
      expect(fake.moveWorkoutToTomorrowRequests, 2);
    });

    testWidgets('nudge survives a slow session restore',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      final Completer<void> authGate = Completer<void>();
      fake.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path == '/auth/me' && !authGate.isCompleted) {
          await authGate.future;
        }
      };

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        waitForHome: false,
      );
      await tester.pump();
      // Notification arrives while /auth/me is still in flight.
      container.read(routerProvider).go('/home?nudge=tomorrow');
      await tester.pump();
      expect(fake.moveWorkoutToTomorrowRequests, 0);

      authGate.complete();
      await _pumpUntilFound(
        tester,
        find.text("Wednesday's workout moved to Thursday."),
      );
      expect(fake.moveWorkoutToTomorrowRequests, 1);
    });

    testWidgets(
        'nudge=short on open with an unfinished workout shows only startWorkoutFromDay dialog',
        (WidgetTester tester) async {
      final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
      await store.write(_account, _storedWorkoutWithCardio());
      final FakeMayosApi fake = _signedInFake();
      fake.programDaysOverride = _fourExerciseCardioDays();

      final Completer<void> authGate = Completer<void>();
      fake.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path == '/auth/me' && !authGate.isCompleted) {
          await authGate.future;
        }
      };

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: store,
        waitForHome: false,
      );
      await tester.pump();
      container.read(routerProvider).go('/home?nudge=short');
      await tester.pump();

      authGate.complete();
      await _pumpUntilFound(tester, find.text('Finish your current workout'));

      // Exactly one dialog on screen, never two stacked.
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(find.text('Unfinished workout'), findsNothing);

      // Dismissing it must not trigger a second Resume/Discard dialog.
      await tester.tapAt(const Offset(10, 10));
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsNothing);
      expect(find.text('Unfinished workout'), findsNothing);
    });

    testWidgets(
        'nudge=choose on open shows one sheet at a time and no overlapping dialog',
        (WidgetTester tester) async {
      final InMemoryActiveWorkoutStore store = InMemoryActiveWorkoutStore();
      await store.write(_account, _storedWorkoutWithCardio());
      final FakeMayosApi fake = _signedInFake();
      fake.programDaysOverride = _fourExerciseCardioDays();

      final Completer<void> authGate = Completer<void>();
      fake.adapter.beforeRespond = (FakeRequest request) async {
        if (request.path == '/auth/me' && !authGate.isCompleted) {
          await authGate.future;
        }
      };

      final ProviderContainer container = await _pumpApp(
        tester,
        fake,
        now: DateTime(2026, 12, 23, 10),
        activeStore: store,
        waitForHome: false,
      );
      await tester.pump();
      container.read(routerProvider).go('/home?nudge=choose');
      await tester.pump();

      authGate.complete();
      await _pumpUntilFound(
          tester, find.byKey(const ValueKey<String>('nudge_choice.short')));

      expect(find.text('Today is Wednesday.'), findsOneWidget);
      expect(find.text('Move to Thursday'), findsOneWidget);
      // Only the choice sheet is open; no Resume/Discard dialog on top.
      expect(find.byType(AlertDialog), findsNothing);

      await tester
          .tap(find.byKey(const ValueKey<String>('nudge_choice.short')));
      await _pumpUntilFound(tester, find.text('Finish your current workout'));
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(find.text('Unfinished workout'), findsNothing);
    });
  });
}
