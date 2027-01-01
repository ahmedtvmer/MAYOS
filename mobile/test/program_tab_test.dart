import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/features/player/exercise/exercise_detail_screen.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/training_style_copy.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/refetch_on_reconnect.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/features/player/workout/active_workout_controller.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_logger_screen.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';
import 'support/focus_extra_fixture.dart';
import 'support/picker_preview.dart';
import 'support/finish_flow_test_clock.dart';

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder,
    {int attempts = 40}) async {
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

Future<T> _waitWithPumps<T>(WidgetTester tester, Future<T> operation) async {
  bool completed = false;
  operation.then((_) => completed = true, onError: (Object error) {
    completed = true;
  });
  for (int attempt = 0; attempt < 80 && !completed; attempt++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
  return operation;
}

FakeMayosApi _signedInFake() {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  return fake;
}

void _setTwoWeekProgram(
  FakeMayosApi fake, {
  required bool finalWeekCompleted,
  bool coachControlsProgram = false,
}) {
  final Map<String, dynamic> firstDay = <String, dynamic>{
    'day_name': 'Upper 1',
    'day_order': 1,
    'week_order': 1,
    'warmup_exercises': <dynamic>[],
    'exercises': <dynamic>[],
    'cardio': null,
  };
  final Map<String, dynamic> finalDay = <String, dynamic>{
    'day_name': 'Upper 1',
    'day_order': 1,
    'week_order': 2,
    'warmup_exercises': <dynamic>[],
    'exercises': <dynamic>[],
    'cardio': null,
  };
  fake
    ..programDaysOverride = <Map<String, dynamic>>[firstDay, finalDay]
    ..programWeeksOverride = <Map<String, dynamic>>[
      <String, dynamic>{
        'week_name': 'Base',
        'week_order': 1,
        'days': <Map<String, dynamic>>[firstDay],
      },
      <String, dynamic>{
        'week_name': 'Build',
        'week_order': 2,
        'days': <Map<String, dynamic>>[finalDay],
      },
    ]
    ..programCurrentWeekOverride = 2
    ..programFinalWeekCompleted = finalWeekCompleted
    ..programVersion = 1
    ..coachControlsProgram = coachControlsProgram;
}

Future<void> _pumpProgram(
  WidgetTester tester,
  FakeMayosApi fake, {
  ThemeMode mode = ThemeMode.light,
  Size size = const Size(1080, 2400),
  ActiveWorkoutStore? activeWorkoutStore,
  WorkoutCacheStore? workoutCacheStore,
  String languageCode = 'en',
  DateTime Function()? clock,
}) async {
  fake.displayLanguage = languageCode;
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        if (clock != null) clockProvider.overrideWithValue(clock),
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore(mode)),
        deviceTimezoneOrNullProvider
            .overrideWith((ref) => Future<String?>.value('UTC')),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        if (activeWorkoutStore != null)
          activeWorkoutStoreProvider.overrideWithValue(activeWorkoutStore),
        workoutCacheStoreProvider.overrideWithValue(
          workoutCacheStore ?? InMemoryWorkoutCacheStore(),
        ),
        baselineCacheStoreProvider
            .overrideWithValue(InMemoryBaselineCacheStore()),
        chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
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
  await _pumpUntilFound(
      tester, find.text(languageCode == 'ar' ? 'الرئيسية' : 'Home'));
  await tester.pump(const Duration(milliseconds: 400));
  await tester
      .tap(find.text(languageCode == 'ar' ? 'البرنامج التدريبي' : 'Program'));
  await _pumpUntilFound(
    tester,
    fake.noActiveProgram
        ? find.text(languageCode == 'ar'
            ? 'لا يوجد برنامج تدريبي نشط بعد. أكمل إعدادك لإنشاء برنامج.'
            : 'No active program yet. Complete onboarding to build one.')
        : find.byKey(const Key('program_day_heading')),
  );

  // Resize after navigating so the layout is exercised at the target size
  // without depending on bottom-bar hit-testing at the small viewport.
  if (size != const Size(1080, 2400)) {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _expectProgramChangeSummary(
  WidgetTester tester,
  String languageCode, {
  bool unchanged = false,
}) async {
  final FakeMayosApi fake = _signedInFake();
  fake.playerNotices.add(<String, dynamic>{
    'notice_id': 'published-1',
    'kind': 'program_published',
    'message': 'Your coach published program version 2.',
    'created_at': '2026-10-05T10:00:00Z',
    'read_at': '2026-10-05T10:01:00Z',
    'summary_dismissed_at': null,
    'program_change_summary': <String, dynamic>{
      'version': 1,
      'unchanged': unchanged,
      'changes': unchanged
          ? <dynamic>[]
          : <Map<String, dynamic>>[
              <String, dynamic>{
                'type': 'exercise_replaced',
                'day': 'Lower 1',
                'before': 'Back Squat',
                'after': 'Safety Bar Squat',
              },
              for (int index = 1; index <= 11; index++)
                <String, dynamic>{
                  'type': 'exercise_added',
                  'day': 'Upper 1',
                  'exercise': 'Exercise $index',
                },
            ],
    },
  });
  await _pumpProgram(tester, fake, languageCode: languageCode);
  if (unchanged) {
    final Finder approval = find.text(languageCode == 'ar'
        ? 'وافق مدربك على برنامجك التدريبي الحالي.'
        : 'Your coach approved your current program.');
    await _pumpUntilFound(tester, approval);
    expect(approval, findsOneWidget);
    expect(find.text(languageCode == 'ar' ? 'إخفاء' : 'Dismiss'), findsOneWidget);
    return;
  }
  final Finder replacement = find.textContaining(languageCode == 'ar'
      ? 'استبدال Back Squat بـ Safety Bar Squat في Lower 1'
      : 'Back Squat → Safety Bar Squat on Lower 1');
  await _pumpUntilFound(tester, replacement);
  expect(replacement, findsOneWidget);
  expect(
    find.text(languageCode == 'ar' ? 'والمزيد من التغييرات: 2' : 'and 2 more'),
    findsOneWidget,
  );
  expect(find.textContaining('Exercise 10'), findsNothing);

  await tester.tap(find.text(languageCode == 'ar' ? 'إخفاء' : 'Dismiss'));
  await tester.pumpAndSettle();
  expect(replacement, findsNothing);
  expect(fake.dismissedPlayerNoticeIds, <String>['published-1']);
  expect(fake.playerNotices.first['summary_dismissed_at'], isNotNull);
  expect(fake.playerNotices.first['read_at'], '2026-10-05T10:01:00Z');
  expect(fake.markPlayerNoticesReadRequests, 0);
}

Future<void> _expectOtherDetailsSummary(
  WidgetTester tester,
  String languageCode,
) async {
  final FakeMayosApi fake = _signedInFake();
  fake.playerNotices.add(<String, dynamic>{
    'notice_id': 'other-details-1',
    'kind': 'program_published',
    'message': 'Your coach published program version 3.',
    'created_at': '2026-10-05T10:00:00Z',
    'read_at': null,
    'summary_dismissed_at': null,
    'program_change_summary': <String, dynamic>{
      'version': 1,
      'unchanged': false,
      'changes': <Map<String, dynamic>>[
        <String, dynamic>{'type': 'other_details_changed'},
      ],
    },
  });
  await _pumpProgram(tester, fake, languageCode: languageCode);
  final Finder generic = find.textContaining(languageCode == 'ar'
      ? 'حدّث مدربك أيضًا تفاصيل أخرى في البرنامج التدريبي.'
      : 'Your coach also updated other program details.');
  await _pumpUntilFound(tester, generic);
  expect(generic, findsOneWidget);
  expect(
    find.text(languageCode == 'ar'
        ? 'وافق مدربك على برنامجك التدريبي الحالي.'
        : 'Your coach approved your current program.'),
    findsNothing,
  );
}

Future<void> _expectPrescriptionFormatting(
  WidgetTester tester,
  String languageCode,
) async {
  final FakeMayosApi fake = _signedInFake();
  fake.playerNotices.add(<String, dynamic>{
    'notice_id': 'prescription-1',
    'kind': 'program_published',
    'message': 'Your coach published program version 3.',
    'created_at': '2026-10-05T10:00:00Z',
    'read_at': null,
    'summary_dismissed_at': null,
    'program_change_summary': <String, dynamic>{
      'version': 1,
      'unchanged': false,
      'changes': <Map<String, dynamic>>[
        <String, dynamic>{
          'type': 'prescription_changed',
          'day': 'Upper 1',
          'exercise': 'Bench Press',
          'fields': <String, dynamic>{
            'reps': <String, dynamic>{'before': '8', 'after': '10'},
            'rir': <String, dynamic>{'before': 1.5, 'after': 2},
          },
        },
      ],
    },
  });
  await _pumpProgram(tester, fake, languageCode: languageCode);
  final Finder prescription = find.textContaining(languageCode == 'ar'
      ? 'Bench Press (Upper 1): التكرارات 8 → 10، RIR 1.5 → 2'
      : 'Bench Press (Upper 1): reps 8 → 10, RIR 1.5 → 2');
  await _pumpUntilFound(tester, prescription);
  expect(prescription, findsOneWidget);
}

Future<void> _openSubstitutePicker(
  WidgetTester tester, {
  String languageCode = 'en',
}) async {
  await tester.drag(find.byType(ListView).first, const Offset(0, -180));
  await tester.pumpAndSettle();
  final Finder moreActions = find.byTooltip(languageCode == 'ar'
      ? 'المزيد من الخيارات للتمرين Bench Press'
      : 'More actions for Bench Press');
  await tester.ensureVisible(moreActions);
  await tester.tap(moreActions);
  await tester.pumpAndSettle();
  await tester.tap(find.text(languageCode == 'ar'
      ? 'تبديل تمرين في البرنامج'
      : 'Substitute exercise'));
  await tester.pumpAndSettle();
  await _pumpUntilFound(tester, find.text('Cable Fly'));
  expect(
    find.byKey(const Key('exercise_primary_muscle_filter')),
    findsOneWidget,
  );
  expect(
    find.textContaining(languageCode == 'ar' ? 'العضلة:' : 'Muscle: Chest'),
    findsWidgets,
  );
  expect(
    find.descendant(
      of: find.byType(AlertDialog),
      matching: find.text('Bench Press'),
    ),
    findsNothing,
  );
}

Future<void> _chooseCableFly(WidgetTester tester) async {
  await _openSubstitutePicker(tester);
  await tester.tap(find.text('Cable Fly'));
  await tester.pumpAndSettle();
  await usePreviewedExercise(tester);
}

Map<String, dynamic> _pickerDay(int order, {int week = 1}) => <String, dynamic>{
      'day_name': 'Workout $order',
      'day_order': order,
      'week_order': week,
      'warmup_exercises': <dynamic>[],
      'exercises': <Map<String, dynamic>>[
        <String, dynamic>{
          'exercise_id': 'bench_press',
          'exercise_name': 'Exercise $week-$order',
          'target_sets': 3,
          'target_reps_min': 6,
          'target_reps_max': 10,
          'target_rpe': 8.0,
          'rest_seconds': 120,
        },
      ],
      'cardio': null,
    };

Map<String, dynamic> _trainedDay(int order, {int week = 1, String? date}) =>
    <String, dynamic>{
      'week_order': week,
      'day_order': order,
      'performed_date': date,
    };

Finder _inEditDialog(String text) =>
    find.descendant(of: find.byType(AlertDialog), matching: find.text(text));

Finder _dayButton(int order) => find.byKey(Key('program_day_button_$order'));

Finder _onDayButton(int order, String text) =>
    find.descendant(of: _dayButton(order), matching: find.text(text));

/// A day button's look: green is done, red is next, and the open day has the
/// full colour (#1360).
void _expectDayLook(
  WidgetTester tester,
  int order, {
  bool done = false,
  bool next = false,
  bool open = false,
}) {
  final MayosThemeExtension c = MayosTheme.of(tester.element(_dayButton(order)));
  final BoxDecoration look = tester
      .widget<Container>(
          find.descendant(of: _dayButton(order), matching: find.byType(Container)))
      .decoration! as BoxDecoration;
  final Color full = next ? c.accent : done ? c.success : c.textPrimary;
  final Color quiet = next
      ? c.accent.withValues(alpha: c.isDark ? 0.3 : 0.16)
      : done
          ? c.successTint
          : c.isDark
              ? c.surfaceElevated
              : c.border;
  expect(look.color, open ? full : quiet, reason: 'colour of day $order');
  expect(look.border, isNull, reason: 'day $order has no outline');
  expect(look.boxShadow, isNull, reason: 'day $order has no outline');
  expect(_onDayButton(order, 'Done'), findsNothing);
  expect(_onDayButton(order, 'Next'), findsNothing);
}

void _programDayPickerTests() {
  // Wednesday 2026-12-30; its training week runs from Saturday the 26th.
  DateTime now() => DateTime(2026, 12, 30, 12);

  FakeMayosApi weekOf(int days) => _signedInFake()
    ..programVersion = 1
    ..programDaysOverride = <Map<String, dynamic>>[
      for (int order = 1; order <= days; order++) _pickerDay(order),
    ];

  testWidgets('a one-week program opens on the next workout and marks this week',
      (tester) async {
    final FakeMayosApi fake = weekOf(5)
      ..latestSessionBody = <String, dynamic>{
        'session_id': 'session-2',
        'session_date': '2026-12-28',
        'split_name': 'Workout 2',
        'day_order': 2,
      }
      ..programTrainedDays = <Map<String, dynamic>>[
        _trainedDay(5, date: '2026-12-25'),
        _trainedDay(1, date: '2026-12-26'),
        _trainedDay(2, date: '2026-12-28'),
      ];
    await _pumpProgram(tester, fake, clock: now);

    expect(find.text('Day 3: Workout 3'), findsOneWidget);
    expect(find.text('Exercise 1-3'), findsOneWidget);
    expect(find.text('Exercise 1-1'), findsNothing);
    expect(_onDayButton(1, 'Workout 1'), findsOneWidget);
    _expectDayLook(tester, 1, done: true);
    _expectDayLook(tester, 2, done: true);
    _expectDayLook(tester, 3, next: true, open: true);
    _expectDayLook(tester, 4);
    // Last Friday belongs to the week before.
    _expectDayLook(tester, 5);

    await tester.tap(_dayButton(5));
    await tester.pumpAndSettle();
    expect(find.text('Day 5: Workout 5'), findsOneWidget);
    expect(find.text('Exercise 1-3'), findsNothing);
    expect(find.text('Log workout'), findsOneWidget);
    _expectDayLook(tester, 3, next: true);
    _expectDayLook(tester, 5, open: true);
  });

  testWidgets('Log workout starts the day that is open', (tester) async {
    await _pumpProgram(tester, weekOf(3), clock: now);
    await tester.tap(_dayButton(2));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Log workout'));
    await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));
    expect(find.text('Exercise 1-2'), findsWidgets);
    expect(find.text('Exercise 1-1'), findsNothing);
  });

  testWidgets('several weeks: opens the current one and marks its trained days',
      (tester) async {
    final List<Map<String, dynamic>> weekOne = <Map<String, dynamic>>[
      _pickerDay(1), _pickerDay(2), _pickerDay(3),
    ];
    final List<Map<String, dynamic>> weekTwo = <Map<String, dynamic>>[
      _pickerDay(1, week: 2), _pickerDay(2, week: 2), _pickerDay(3, week: 2),
    ];
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[...weekOne, ...weekTwo]
      ..programWeeksOverride = <Map<String, dynamic>>[
        <String, dynamic>{'week_name': 'Week 1', 'week_order': 1, 'days': weekOne},
        <String, dynamic>{'week_name': 'Week 2', 'week_order': 2, 'days': weekTwo},
      ]
      ..programCurrentWeekOverride = 2
      ..programTrainedDays = <Map<String, dynamic>>[_trainedDay(3, week: 2)];
    await _pumpProgram(tester, fake, clock: now);

    expect(find.text('Week 2 of 2'), findsOneWidget);
    expect(find.text('Week 2'), findsNothing, reason: 'no name to add');
    expect(find.text('Exercise 2-1'), findsOneWidget);
    _expectDayLook(tester, 1, next: true, open: true);
    _expectDayLook(tester, 3, done: true);

    await tester.tap(find.byKey(const Key('program_previous_week')));
    await tester.pumpAndSettle();
    expect(find.text('Week 1 of 2'), findsOneWidget);
    expect(find.text('Exercise 1-1'), findsOneWidget);
    for (int order = 1; order <= 3; order++) {
      _expectDayLook(tester, order, done: true, open: order == 1);
    }
  });

  for (final String language in <String>['en', 'ar']) {
    for (final int days in <int>[4, 6, 7]) {
      testWidgets('$days named day buttons fit 360 px with large text: $language',
          (tester) async {
        await _pumpProgram(tester, weekOf(days),
            clock: now, languageCode: language, size: const Size(360, 640));
        final int perRow = days == 4 ? 4 : 3;
        for (int order = 1; order <= days; order++) {
          final Rect rect = tester.getRect(_dayButton(order));
          expect(rect.width, greaterThanOrEqualTo(44));
          expect(rect.height, greaterThanOrEqualTo(44));
          final int firstInRow = ((order - 1) ~/ perRow) * perRow + 1;
          expect(rect.top, tester.getRect(_dayButton(firstInRow)).top);
          expect(rect.width,
              moreOrLessEquals(tester.getRect(_dayButton(1)).width));
        }
        tester.platformDispatcher.textScaleFactorTestValue = 2.0;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        await tester.pump(const Duration(milliseconds: 200));
        expect(tester.takeException(), isNull);
      });
    }
  }

  testWidgets('a screen reader hears the day, its name and its state',
      (tester) async {
    final SemanticsHandle semantics = tester.ensureSemantics();
    await _pumpProgram(tester, weekOf(3), clock: now);
    expect(
      tester.getSemantics(find.bySemanticsLabel('Day 1: Workout 1, Next')),
      matchesSemantics(
        label: 'Day 1: Workout 1, Next',
        isButton: true,
        hasSelectedState: true,
        isSelected: true,
        hasTapAction: true,
      ),
    );
    expect(find.bySemanticsLabel('Day 2: Workout 2'), findsOneWidget);
    semantics.dispose();
  });

  testWidgets('a swap keeps the chosen day open', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..repeatBenchPressOnOtherDays = true;
    await _pumpProgram(tester, fake, clock: now);
    await tester.tap(_dayButton(2));
    await tester.pumpAndSettle();
    await _chooseCableFly(tester);
    await tester.tap(find.text('Substitute'));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Undo'));
    expect(find.text('Day 2: Upper 2'), findsOneWidget);
    expect(fake.programSubstitutionRequests.single['day_order'], 2);
    // The Undo message stays for 10 seconds and must not cover the button.
    expect(
      tester.getRect(find.text('Undo')).bottom,
      lessThan(tester.getRect(find.text('Log workout')).top),
    );
    await tester.tap(find.text('Log workout'));
    await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));
  });

  testWidgets('a Coach-managed program offers a request and no Edit day',
      (tester) async {
    final FakeMayosApi fake = weekOf(3)..coachControlsProgram = true;
    await _pumpProgram(tester, fake, clock: now);
    expect(find.text('Edit day'), findsNothing);
    expect(find.text('Request a change'), findsOneWidget);
    expect(find.text('Want a different program? Ask the assistant.'), findsNothing);
  });
}

void main() {
  _programDayPickerTests();
  for (final String language in <String>['en', 'ar']) {
    for (final String kind in <String>['weekly_session', 'sets']) {
      testWidgets('Focus extra tag opens its reason in Program: $language $kind',
          (WidgetTester tester) async {
        final FakeMayosApi fake = _signedInFake();
        fake.programDaysOverride = <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Pull',
            'day_order': 1,
            'exercises': <Map<String, dynamic>>[
              focusExerciseFixture(kind: kind),
            ],
          },
        ];
        await _pumpProgram(tester, fake, languageCode: language);
        expect(find.text(focusTagFixture(kind, language)), findsOneWidget);
        expect(find.byKey(const Key('focus_extra_reason')), findsNothing);
        await tester.ensureVisible(find.byKey(const Key('focus_extra_tag')));
        await tester.tap(find.byKey(const Key('focus_extra_tag')));
        await tester.pumpAndSettle();
        expect(find.byKey(const Key('focus_extra_reason')), findsOneWidget);
        expect(find.text(focusReasonFixture(kind)[language] as String),
            findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  }

  for (final String language in <String>['en', 'ar']) {
    testWidgets('Focus extra tag is not cut at 360 px and 2x text: $language',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      fake.programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Pull',
          'day_order': 1,
          'exercises': <Map<String, dynamic>>[focusExerciseFixture()],
        },
      ];
      await _pumpProgram(tester, fake, languageCode: language);
      await useSmallPhoneWithLargeText(tester);
      // At this size the exercise starts below the screen, so the list has not
      // built it yet.
      await tester.scrollUntilVisible(
        find.byKey(const Key('focus_extra_tag')),
        200,
        scrollable: find
            .descendant(
              of: find.byType(ListView).first,
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await expectFocusTagNotCut(
          tester, focusTagFixture('weekly_session', language));
      expect(tester.takeException(), isNull);
    });
  }

  test('an unreadable Focus extra leaves the exercise without a tag', () {
    for (final Object? tag in <Object?>[
      null,
      'chest',
      <String, dynamic>{'muscle': 'chest'},
      <String, dynamic>{'muscle': 'chest', 'reason': <String, dynamic>{'en': 'x'}},
    ]) {
      final ProgramExercise exercise = ProgramExercise.fromJson(
        <String, dynamic>{...focusExerciseFixture(), 'focus_extra': tag},
      );
      expect(exercise.focusExtra, isNull);
      expect(exercise.toJson().containsKey('focus_extra'), isFalse);
    }
  });

  testWidgets('a rebuild shows the cross-day Focus explanation once',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    _setTwoWeekProgram(fake, finalWeekCompleted: true);
    fake.focusCrossDayExplanation = <String, dynamic>{
      'en': 'Chest now trains 3× a week.',
      'ar': 'دلوقتي فيه شغل على الصدر 3 مرات في الأسبوع.',
    };
    await _pumpProgram(tester, fake);
    await tester.ensureVisible(find.text('Generate a new program'));
    await tester.tap(find.text('Generate a new program'));
    await tester.pumpAndSettle();
    expect(find.text('Chest now trains 3× a week.'), findsOneWidget);
  });

  test('legacy Cardio remains stored as text but reads as treadmill by default', () {
    final ProgramDay day = ProgramDay.fromJson(<String, dynamic>{
      'day_name': 'Day', 'day_order': 1, 'exercises': <dynamic>[],
      'cardio': '20 min treadmill, 5 km/h, 10% incline',
    });
    expect(day.cardio!.machine, 'treadmill');
    expect(day.cardio!.minutes, 20);
    expect(day.cardio!.speedKmh, 5);
    expect(day.cardio!.inclinePct, 10);
    expect(day.toJson()['cardio'], '20 min treadmill, 5 km/h, 10% incline');
  });

  test('structured prescription survives program parsing with its settings', () {
    final ProgramDay day = ProgramDay.fromJson(<String, dynamic>{
      'day_name': 'Day', 'day_order': 1, 'exercises': <dynamic>[],
      'cardio': <String, dynamic>{
        'machine': 'treadmill', 'minutes': 25, 'speed_kmh': 5,
        'incline_pct': 10,
      },
    });
    expect(day.cardio!.speedKmh, 5);
    expect(day.cardio!.inclinePct, 10);
  });

  for (final String languageCode in <String>['en', 'ar']) {
    for (final String machine in <String>['treadmill', 'bike']) {
      testWidgets('stored structured $machine prescription is visible in $languageCode',
          (tester) async {
        final bool treadmill = machine == 'treadmill';
        final FakeMayosApi fake = _signedInFake()
          ..programDaysOverride = <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Upper 1', 'day_order': 1,
              'warmup_exercises': <dynamic>[], 'exercises': <dynamic>[],
              'cardio': <String, dynamic>{
                'machine': machine, 'minutes': 25, 'minutes_max': 30,
                // Older programs keep their original values visible (#505).
                if (treadmill) ...<String, dynamic>{'speed_kmh': 5, 'incline_pct': 45}
                else ...<String, dynamic>{'level': 6, 'watts': 125, 'distance_m': 8000},
              },
            },
          ];
        await _pumpProgram(tester, fake, languageCode: languageCode);
        final String expected = languageCode == 'ar'
            ? treadmill
                ? 'جهاز المشي, 25–30 دقيقة, 5.0 كم/ساعة, 45.0% ميل'
                : 'دراجة, 25–30 دقيقة, المستوى 6, 125 واط, 8000 م'
            : treadmill
                ? 'Treadmill, 25–30 min, 5.0 km/h, 45.0% incline'
                : 'Bike, 25–30 min, level 6, 125 W, 8000 m';
        expect(find.byWidgetPredicate((Widget widget) => widget is Text &&
          (widget.data ?? '').replaceAll(RegExp('[\u2066-\u2069]'), '') == expected),
          findsOneWidget);
        expect(tester.takeException(), isNull);
      });
    }
  }

  testWidgets('volume review can be accepted or dismissed in Arabic on phone',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    Map<String, dynamic> proposal(String id) => <String, dynamic>{
          'review_id': id,
          'program_version': 1,
          'status': 'pending',
          'muscles': <Map<String, dynamic>>[
            <String, dynamic>{
              'muscle': 'Chest',
              'verdict': 'stalled',
              'reason': 'Chest stalled with good recovery.',
              'set_delta': 2,
            },
          ],
        };
    fake.volumeReviewPayload = <Map<String, dynamic>>[proposal('review-dismiss')];
    await _pumpProgram(tester, fake,
        languageCode: 'ar', size: const Size(360, 800));
    await _pumpUntilFound(tester, find.text('مراجعة مجموعات التدريب'));
    expect(find.textContaining('الصدر'), findsNWidgets(2));
    expect(tester.takeException(), isNull);
    await tester.tap(find.text('تجاهل'));
    await tester.pumpAndSettle();
    expect(fake.volumeReviewDecisions, contains('review-dismiss:dismiss'));

    fake.volumeReviewPayload = <Map<String, dynamic>>[proposal('review-accept')];
    await tester.pumpWidget(const SizedBox.shrink());
    await _pumpProgram(tester, fake,
        languageCode: 'ar', size: const Size(360, 800));
    await _pumpUntilFound(tester, find.text('مراجعة مجموعات التدريب'));
    await tester.tap(find.text('قبول'));
    await tester.pumpAndSettle();
    expect(fake.volumeReviewDecisions, contains('review-accept:accept'));
    expect(tester.takeException(), isNull);
  });

  testWidgets('informational volume note has no accept action', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.volumeReviewPayload = <Map<String, dynamic>>[
      <String, dynamic>{
        'review_id': 'review-info',
        'program_version': 1,
        'status': 'informational',
        'muscles': <Map<String, dynamic>>[
          <String, dynamic>{
            'muscle': 'Chest',
            'verdict': 'progressing',
            'reason': 'Chest is progressing.',
            'set_delta': 0,
          },
        ],
      },
    ];
    await _pumpProgram(tester, fake,
        languageCode: 'ar', size: const Size(360, 800));
    await _pumpUntilFound(tester, find.text('مراجعة مجموعات التدريب'));
    expect(find.text('قبول'), findsNothing);
    expect(find.text('تجاهل'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('volume ceiling note explains the limit without a zero change',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.volumeReviewPayload = <Map<String, dynamic>>[
      <String, dynamic>{
        'review_id': 'review-ceiling',
        'program_version': 1,
        'status': 'informational',
        'muscles': <Map<String, dynamic>>[
          <String, dynamic>{
            'muscle': 'Chest',
            'verdict': 'at_ceiling',
            'reason': 'Chest is at its weekly set ceiling; keep volume steady.',
            'set_delta': 0,
          },
          <String, dynamic>{
            'muscle': 'Back',
            'verdict': 'holding',
            'reason': 'Back is holding its strength while losing fat.',
            'set_delta': 0,
          },
          <String, dynamic>{
            'muscle': 'Chest',
            'verdict': 'at_floor',
            'reason': 'Chest is at the four-set weekly floor; keep volume steady.',
            'set_delta': 0,
          },
        ],
      },
    ];
    await _pumpProgram(tester, fake,
        languageCode: 'ar', size: const Size(360, 800));
    await _pumpUntilFound(tester, find.text('مراجعة مجموعات التدريب'));

    expect(find.textContaining('عند الحد الأعلى للمجموعات الأسبوعية'), findsOneWidget);
    expect(find.textContaining('عند الحد الأدنى البالغ ٤ مجموعات أسبوعيًا'), findsOneWidget);
    expect(find.textContaining('مع خسارة الدهون'), findsOneWidget);
    expect(find.textContaining('0 مجموعة أسبوعيًا'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  for (final (String language, String text) in <(String, String)>[
    ('en', 'Biceps exercises changed recently; they will be checked from Jan 17.'),
    ('ar', 'وستُراجع بدءًا من'),
  ]) {
    testWidgets('volume review shows a muscle waiting after an edit in $language',
        (tester) async {
      final FakeMayosApi fake = _signedInFake();
      fake.volumeReviewPayload = <Map<String, dynamic>>[
        <String, dynamic>{
          'review_id': 'review-waiting',
          'program_version': 1,
          'status': 'informational',
          'muscles': <Map<String, dynamic>>[],
          'waiting': <Map<String, dynamic>>[
            <String, dynamic>{
              'muscle': 'biceps',
              'changed_on': '2026-12-20',
              'check_on': '2027-01-17',
            },
          ],
        },
      ];
      await _pumpProgram(tester, fake,
          languageCode: language, size: const Size(360, 800));
      await _pumpUntilFound(tester, find.textContaining(text));
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('Arabic phone program offer weak point step can be skipped',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true;
    await _pumpProgram(
      tester,
      fake,
      languageCode: 'ar',
      size: const Size(360, 800),
    );

    expect(find.text('برنامج تدريبي بتصميم جديد'), findsOneWidget);
    expect(find.text('إنشاء برنامج جديد'), findsOneWidget);
    expect(tester.takeException(), isNull);
    expect(find.text('أصبح تمرين Push يستهدف أعلى الصدر، ويمكنك الآن تحديد نقاط ضعفك.'), findsOneWidget);
    await tester.tap(find.text('إنشاء برنامج جديد'));
    await tester.pumpAndSettle();
    expect(find.text('حدد نقاط ضعفك'), findsOneWidget);
    await tester.tap(find.text('تخطي'));
    await tester.pumpAndSettle();
    expect(fake.acceptProgramDesignOfferRequests, 1);
    expect(find.text('برنامج تدريبي بتصميم جديد'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('female lifter can accept the offer with the default Weak point',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..gender = 'female'
      ..offerProgramDesignRegeneration = true;
    await _pumpProgram(tester, fake, size: const Size(360, 800));
    await tester.tap(find.text('Regenerate program'));
    await tester.pumpAndSettle();
    final FilterChip glutes = tester.widget<FilterChip>(
      find.byKey(const ValueKey<String>('design_offer_weak_point_glutes')),
    );
    expect(glutes.selected, isTrue);
    await tester.tap(find.text('Regenerate program').last);
    await tester.pumpAndSettle();
    expect(fake.lastDesignOfferWeakPoints, <dynamic>[
      <String, String>{'muscle': 'glutes', 'source': 'default'},
    ]);
    expect(fake.acceptProgramDesignOfferRequests, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Weak point regenerate offer shows its localized reason',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true
      ..regenerationOfferReason = 'focus_muscles_changed';
    await _pumpProgram(tester, fake, size: const Size(360, 800));
    expect(
      find.text('Your Weak points changed — rebuild your program to focus on them?'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('Arabic Weak point regenerate offer uses Arabic reason copy',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true
      ..regenerationOfferReason = 'focus_muscles_changed';
    await _pumpProgram(
      tester, fake,
      languageCode: 'ar',
      size: const Size(360, 800),
    );
    expect(
      find.text('تغيّرت نقاط ضعفك. أعد إنشاء برنامجك التدريبي ليركّز عليها؟'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  for (final (String language, String body) in <(String, String)>[
    ('en', 'Your level changed — rebuild your program to match it?'),
    ('ar', 'مستواك اتغيّر. نعيد إنشاء برنامجك عشان يناسبه؟'),
  ]) {
    testWidgets('a changed level offers a rebuild in $language',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..offerProgramDesignRegeneration = true
        ..regenerationOfferReason = 'training_experience_changed';
      await _pumpProgram(tester, fake,
          languageCode: language, size: const Size(360, 800));
      expect(find.text(body), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  for (final (String language, String question) in <(String, String)>[
    ('en', 'How does a 20-minute brisk walk feel?'),
    ('ar', 'لو مشيت 20 دقيقة بسرعة، بتحس بإيه؟'),
  ]) {
    testWidgets('the starting walk question sends one answer in $language',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..cardioStep = <String, dynamic>{
          'step': 1,
          'ask_start': true,
          'change': null,
        };
      await _pumpProgram(tester, fake,
          languageCode: language, size: const Size(360, 800));
      expect(find.text(question), findsOneWidget);
      await tester.tap(
          find.byKey(const ValueKey<String>('program.cardio_start.not_sure')));
      await tester.pumpAndSettle();
      expect(fake.cardioWalkRequests, <Map<String, dynamic>>[
        <String, dynamic>{'feel': 'not_sure'},
      ]);
      expect(find.text(question), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  for (final (String language, String reason, int from, int to, String title,
          String why) in <(String, String, int, int, String, String)>[
    ('en', 'ready', 1, 2, 'Your walk is a little harder now', 'You finished 3 sessions well.'),
    ('en', 'too_hard', 2, 1, 'Your walk is a little easier now', 'The walk was too hard, so we made it easier.'),
    ('en', 'break', 2, 1, 'Your walk is a little easier now', "It's been a while, so we start a little easier."),
    ('ar', 'ready', 1, 2, 'المشي بقى أصعب شوية', 'خلصت 3 مرات كويس.'),
  ]) {
    testWidgets('a changed walk ($reason) says why and can go back in $language',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..cardioStep = <String, dynamic>{
          'step': to,
          'ask_start': false,
          'change': <String, dynamic>{
            'id': 7,
            'from_step': from,
            'to_step': to,
            'reason': reason,
            'before': <String, dynamic>{'speed_kmh': 3.0, 'incline_pct': 4.0},
            'now': <String, dynamic>{'speed_kmh': 3.0, 'incline_pct': 8.0},
          },
        };
      await _pumpProgram(tester, fake,
          languageCode: language, size: const Size(360, 800));
      expect(find.text(title), findsOneWidget);
      expect(find.text(why), findsOneWidget);
      await tester.tap(
          find.byKey(const ValueKey<String>('program.cardio_step.keep_old')));
      await tester.pumpAndSettle();
      expect(fake.cardioWalkRequests, <Map<String, dynamic>>[
        <String, dynamic>{'change_id': 7},
      ]);
      expect(find.text(title), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  for (final (String language, String body) in <(String, String)>[
    ('en', 'Your easier first 4 weeks are done — rebuild your program for your level?'),
    ('ar', 'أول 4 أسابيع الأسهل خلصوا. نعيد إنشاء برنامجك على مستواك؟'),
  ]) {
    testWidgets('a finished easier start offers a rebuild in $language (#1289)',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..offerProgramDesignRegeneration = true
        ..regenerationOfferReason = 'easier_start_finished';
      await _pumpProgram(tester, fake,
          languageCode: language, size: const Size(360, 800));
      expect(find.text(body), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('dismissing the program design offer hides its card',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true;
    await _pumpProgram(tester, fake);
    expect(find.text('A program with the new design'), findsOneWidget);
    await tester.tap(find.text('Dismiss'));
    await tester.pumpAndSettle();
    expect(fake.offerProgramDesignRegeneration, isFalse);
    expect(find.text('A program with the new design'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a later offer shows after an earlier one was dismissed (#1298)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true
      ..regenerationOfferReason = 'training_experience_changed';
    await _pumpProgram(tester, fake);
    final Finder offer =
        find.byKey(const ValueKey<String>('program.design_offer'));
    await tester.tap(find.text('Dismiss'));
    await tester.pumpAndSettle();
    expect(offer, findsNothing);

    // Saving Profile shares the reloaded program with this open tab.
    fake.offerProgramDesignRegeneration = true;
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byKey(const Key('program_day_heading'))),
      listen: false,
    );
    final TrainingProgram updated = (await _waitWithPumps(
        tester, container.read(apiClientProvider).activeProgram()))!;
    container.read(playerProgramUpdateProvider.notifier).state =
        PlayerProgramUpdate(
      accountId: 'account-alice',
      program: updated,
      fromCache: false,
    );
    await tester.pumpAndSettle();
    expect(offer, findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a refresh from before the dismissal keeps the offer hidden (#1298)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true;
    await _pumpProgram(tester, fake);
    final Finder offer =
        find.byKey(const ValueKey<String>('program.design_offer'));
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byKey(const Key('program_day_heading'))),
      listen: false,
    );
    final Completer<void> release = Completer<void>();
    final Completer<void> held = Completer<void>();
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path.endsWith('/programs/active')) {
        if (!held.isCompleted) held.complete();
        await release.future;
      }
    };
    container.read(reconnectProvider.notifier).state += 1;
    await _waitWithPumps(tester, held.future);
    await tester.tap(find.text('Dismiss'));
    await tester.pumpAndSettle();
    expect(offer, findsNothing);

    // The held answer was made before the dismissal, so it still has the offer.
    fake.offerProgramDesignRegeneration = true;
    final int requests = fake.activeProgramRequests;
    release.complete();
    await tester.pumpAndSettle();
    expect(fake.activeProgramRequests, greaterThan(requests));
    expect(offer, findsNothing);

    // A refresh that starts after the dismissal shows a new offer.
    container.read(reconnectProvider.notifier).state += 1;
    await tester.pumpAndSettle();
    expect(offer, findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('coach-controlled program does not show the design offer',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..offerProgramDesignRegeneration = true
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);
    expect(find.text('A program with the new design'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Arabic program substitution keeps the permanent name distinct',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake, languageCode: 'ar');

    await _openSubstitutePicker(tester, languageCode: 'ar');

    expect(find.text('تبديل تمرين في البرنامج'), findsOneWidget);
    expect(find.text('استبدال تمرين لهذه الحصة'), findsNothing);
    expect(find.text('Bench Press'), findsOneWidget);
    expect(find.textContaining('RIR'), findsWidgets);
  });

  testWidgets('multi-week Program opens on the next week and lets any week open',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 3
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'week_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <dynamic>[],
          'cardio': null,
        },
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'week_order': 2,
          'warmup_exercises': <dynamic>[],
          'exercises': <dynamic>[],
          'cardio': null,
        },
      ]
      ..programWeeksOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'week_name': 'Base',
          'week_order': 1,
          'days': <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Upper 1',
              'day_order': 1,
              'week_order': 1,
              'warmup_exercises': <dynamic>[],
              'exercises': <dynamic>[],
              'cardio': null,
            },
          ],
        },
        <String, dynamic>{
          'week_name': 'Build',
          'week_order': 2,
          'days': <Map<String, dynamic>>[
            <String, dynamic>{
              'day_name': 'Upper 1',
              'day_order': 1,
              'week_order': 2,
              'warmup_exercises': <dynamic>[],
              'exercises': <dynamic>[],
              'cardio': null,
            },
          ],
        },
      ]
      ..programCurrentWeekOverride = 1;

    await _pumpProgram(tester, fake);

    expect(find.text('Week 1 of 2'), findsOneWidget);
    expect(find.text('Base'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('program_day_1_1')), findsOneWidget);
    expect(find.text('Log workout'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_next_week')));
    await tester.pumpAndSettle();
    expect(find.text('Week 2 of 2'), findsOneWidget);
    expect(find.text('Build'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('program_day_2_1')), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('program_day_1_1')), findsNothing);
    expect(find.text('Log workout'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Player sees Coach exercise details without offering it as a substitute',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.coachExerciseRows.add(<String, dynamic>{
      'id': 'coach:pin-squat',
      'name': 'Pin Squat',
      'body_part': 'Quads',
      'equipment': 'barbell',
      'note': 'Pause on the pins.',
      'video_url': 'https://example.com/pin-squat',
      'image_path': null,
      'gif_path': null,
      'is_coach_exercise': true,
    });
    fake.programDaysOverride = <Map<String, dynamic>>[
      <String, dynamic>{
        'day_name': 'Lower 1',
        'day_order': 1,
        'warmup_exercises': <dynamic>[],
        'exercises': <Map<String, dynamic>>[
          <String, dynamic>{
            'exercise_id': 'coach:pin-squat',
            'exercise_name': 'Pin Squat',
            'body_part': 'Quads',
            'equipment': 'barbell',
            'note': 'Pause on the pins.',
            'video_url': 'https://example.com/pin-squat',
            'is_coach_exercise': true,
            'target_sets': 2,
            'target_reps_min': 5,
            'target_reps_max': 8,
            'target_rpe': 8.0,
            'rest_seconds': 180,
            'suggested_substitutes': <dynamic>[],
          },
        ],
      },
    ];

    await _pumpProgram(tester, fake);
    expect(find.text('Pause on the pins.'), findsOneWidget);
    expect(find.text('Watch exercise video'), findsOneWidget);

    final Finder actions = find.byTooltip('More actions for Pin Squat');
    await tester.ensureVisible(actions);
    await tester.tap(actions);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Substitute exercise'));
    await tester.pumpAndSettle();
    fake.movementRestrictions = <String>['Knee flexion'];
    await _pumpUntilFound(tester, find.text('Replace exercise'));
    await tester.enterText(find.byType(TextField).last, 'Pin Squat');
    await tester.tap(find.text('Search').last);
    await _pumpUntilFound(tester, find.text(
      'Exercises that conflict with your saved movement restrictions are hidden.',
    ));
    final request = fake.adapter.requests.lastWhere(
      (candidateRequest) => candidateRequest.path == '/workouts/exercises',
    );
    expect(request.query['replacing_exercise_id'], 'coach:pin-squat');
    expect(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.byIcon(Icons.fitness_center),
      ),
      findsNothing,
    );
  });

  testWidgets(
      'Arabic program labels translate while split and exercise names remain',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake, languageCode: 'ar');
    // A program with one day shows no buttons and needs no day number (#1360).
    expect(find.text('Upper 1'), findsOneWidget);
    expect(find.text('4 تمارين · 12 مجموعة'), findsOneWidget);
    expect(find.text('الإحماء · حركة واحدة'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_warmup_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Bench Press'), findsOneWidget);
    expect(find.textContaining('4 أيام في الأسبوع'), findsOneWidget);
    final Finder warmupPrescription =
        find.text('\u20662 × 15\u2069 · راحة \u206645\u2069 ثانية');
    expect(warmupPrescription, findsOneWidget);
    expect(
      Directionality.of(tester.element(warmupPrescription)),
      TextDirection.rtl,
    );
    expect(find.text('2 × 15 · rest 45s'), findsNothing);
    expect(
      find.text('هل تريد برنامجًا تدريبيًا مختلفًا؟ اسأل المساعد.'),
      findsOneWidget,
    );
    expect(find.text('إنشاء البرنامج التدريبي من جديد'), findsNothing);
  });

  testWidgets('without a coach, player authority points to the assistant chat',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake);

    expect(find.textContaining('preparing your program'), findsNothing);
    expect(
      find.text('Want a different program? Ask the assistant.'),
      findsOneWidget,
    );
    expect(find.text('Regenerate program'), findsNothing);

    await tester.ensureVisible(find.byKey(const Key('program_authority_action')));
    await tester.tap(find.byKey(const Key('program_authority_action')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
    expect(find.byKey(const Key('chat_composer')), findsOneWidget);
  });

  testWidgets('assigned player sees the named coach preparing the program',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);

    expect(
      find.text(
        "Your coach, Coach Alice, is preparing your program. You're on a starting program until then.",
      ),
      findsOneWidget,
    );
  });

  testWidgets('published program hides the preparing banner', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..coachPreparingProgram = false
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);

    expect(find.textContaining('preparing your program'), findsNothing);
  });

  testWidgets('ending the assignment removes the preparing banner',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);
    expect(find.textContaining('preparing your program'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.settings_outlined));
    await _pumpUntilFound(tester, find.text('Appearance'));
    await tester.tap(find.byIcon(Icons.badge_outlined));
    await _pumpUntilFound(tester, find.text('My coach'));
    await tester.tap(find.widgetWithText(OutlinedButton, 'Leave coach'));
    await _pumpUntilFound(tester, find.text('Leave coach?'));
    await tester.tap(find.widgetWithText(FilledButton, 'Leave coach'));
    await _pumpUntilFound(tester, find.text('Invite code from your coach'));

    await tester.binding.handlePopRoute();
    await _pumpUntilFound(tester, find.text('Appearance'));
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.byKey(const Key('program_day_heading')));

    expect(find.textContaining('preparing your program'), findsNothing);
  });

  testWidgets('Home removes the preparing banner after the player ends assignment',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);
    await tester.tap(find.text('Home'));
    await _pumpUntilFound(tester, find.text('Coach Alice'));
    expect(find.textContaining('preparing your program'), findsOneWidget);

    await tester.tap(find.byIcon(Icons.settings_outlined));
    await _pumpUntilFound(tester, find.text('Appearance'));
    await tester.tap(find.byIcon(Icons.badge_outlined));
    await _pumpUntilFound(tester, find.text('My coach'));
    await tester.tap(find.widgetWithText(OutlinedButton, 'Leave coach'));
    await _pumpUntilFound(tester, find.text('Leave coach?'));
    await tester.tap(find.widgetWithText(FilledButton, 'Leave coach'));
    await _pumpUntilFound(tester, find.text('Invite code from your coach'));

    await tester.binding.handlePopRoute();
    await _pumpUntilFound(tester, find.text('Appearance'));
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();

    expect(find.textContaining('preparing your program'), findsNothing);
  });

  testWidgets('Home shows the preparing banner above its program card',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);
    await tester.tap(find.text('Home'));
    await _pumpUntilFound(tester, find.text('Coach Alice'));

    expect(
      find.text(
        "Your coach, Coach Alice, is preparing your program. You're on a starting program until then.",
      ),
      findsOneWidget,
    );
  });

  testWidgets('Home hides the preparing banner after coach publication',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..coachPreparingProgram = false
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);
    await tester.tap(find.text('Home'));
    await _pumpUntilFound(tester, find.byKey(const Key('program_day_heading')));

    expect(find.textContaining('preparing your program'), findsNothing);
  });

  testWidgets('Home tab switch refreshes only the assignment', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);
    final int assignmentRequests = fake.myAssignmentRequests;
    final int programRequests = fake.activeProgramRequests;

    await tester.tap(find.text('Home'));
    await _pumpUntilFound(tester, find.text('Coach Alice'));

    expect(fake.myAssignmentRequests, assignmentRequests + 1);
    expect(fake.activeProgramRequests, programRequests);
  });

  testWidgets('Program tab refresh hides the banner after coach ends assignment',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);
    expect(find.textContaining('preparing your program'), findsOneWidget);

    await tester.tap(find.text('Home'));
    await _pumpUntilFound(tester, find.text('Coach Alice'));
    fake.activeAssignmentId = null;
    final int assignmentRequests = fake.myAssignmentRequests;
    final int programRequests = fake.activeProgramRequests;

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.byKey(const Key('program_day_heading')));

    expect(fake.myAssignmentRequests, assignmentRequests + 1);
    expect(fake.activeProgramRequests, programRequests);
    expect(find.textContaining('preparing your program'), findsNothing);
  });

  testWidgets('Arabic preparing banner names the coach in Display language',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake, languageCode: 'ar');

    expect(
      find.text(
        'مدربك Coach Alice يُعدّ برنامجك التدريبي. ستتدرب على برنامج مبدئي حتى ذلك الحين.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('an unpublished assignment still leaves program authority with the player',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice';
    await _pumpProgram(tester, fake);

    expect(
      find.text('Want a different program? Ask the assistant.'),
      findsOneWidget,
    );
    expect(find.text('Your coach manages this program.'), findsNothing);
  });

  testWidgets('coach authority opens the program change request flow',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);

    expect(find.text('Your coach manages this program.'), findsOneWidget);
    expect(find.text('Want a different program? Ask the assistant.'), findsNothing);
    expect(find.text('Published by your coach'), findsOneWidget);
    expect(find.text('Regenerate program'), findsNothing);

    await tester.ensureVisible(find.text('Request a change'));
    await tester.tap(find.text('Request a change'));
    await tester.pumpAndSettle();
    expect(find.text('Request a program change'), findsOneWidget);

    await tester.tap(find.byKey(const Key('program_request_kind_field')));
    await tester.pumpAndSettle();
    expect(find.text('Split change'), findsOneWidget);
    await tester.tap(find.text('Split change'));
    await tester.enterText(
      find.byKey(const Key('program_request_reason_field')),
      'I would prefer a different split.',
    );
    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await tester.pumpAndSettle();
    await _pumpUntilFound(
      tester,
      find.text('Your program change request was sent to your coach.'),
    );

    expect(fake.programRequests, hasLength(1));
    expect(fake.programRequests.single, containsPair('kind', 'split_change'));
    expect(fake.programRequests.single,
        containsPair('desired_weekly_frequency', 4));
  });

  testWidgets('player program shows its source template name', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..programSourceTemplateName = 'Strength Base'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);

    expect(find.text('From template: Strength Base'), findsOneWidget);
  });

  testWidgets('Arabic coach authority message uses the coaching vocabulary',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake, languageCode: 'ar');

    expect(find.text('يدير مدربك هذا البرنامج التدريبي.'), findsOneWidget);
    expect(find.text('طلب تغيير'), findsOneWidget);
    expect(find.text('إنشاء البرنامج التدريبي من جديد'), findsNothing);
  });

  testWidgets('empty Program state opens the assistant in English and Arabic',
      (tester) async {
    for (final String languageCode in <String>['en', 'ar']) {
      final FakeMayosApi fake = _signedInFake()..noActiveProgram = true;
      await _pumpProgram(
        tester,
        fake,
        languageCode: languageCode,
      );

      final String openAssistant =
          languageCode == 'ar' ? 'فتح المساعد' : 'Open assistant';
      expect(find.text(openAssistant), findsOneWidget);
      expect(find.text('Regenerate program'), findsNothing);
      expect(find.text('إنشاء البرنامج التدريبي من جديد'), findsNothing);

      await tester.tap(find.text(openAssistant));
      await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
      expect(find.byKey(const Key('chat_composer')), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });

  testWidgets('Arabic Program translates app-composed deload labels',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()..prescriptionOffline = true;
    final InMemoryWorkoutCacheStore cache = InMemoryWorkoutCacheStore();
    await cache.writePrescription(
      'account-alice',
      1,
      const Prescription(
        deload: DeloadDecision(
          state: DeloadState.suggested,
          reason: 'Acute readiness floor (1/5 logged).',
          volumeMultiplier: 0.5,
          intensityCapRpe: 7.0,
        ),
        targets: <PrescriptionTarget>[],
      ),
    );
    await _pumpProgram(
      tester,
      fake,
      languageCode: 'ar',
      workoutCacheStore: cache,
    );
    await _pumpUntilFound(tester, find.text('اقتُرح تخفيف التدريب'));

    expect(find.text('اقتُرح تخفيف التدريب'), findsOneWidget);
    expect(find.text('Acute readiness floor (1/5 logged).'), findsOneWidget);
    final Finder deloadSummary = find.text(
      'عند التطبيق: خُفضت المجموعات إلى \u206650%\u2069 من البرنامج · '
      'ضُبط الجهد عند RIR \u2066≥ 3\u2069. أُبلغ مدربك.',
    );
    expect(deloadSummary, findsOneWidget);
    expect(tester.widget<Text>(deloadSummary).textDirection, isNull);
    expect(
      Directionality.of(tester.element(deloadSummary)),
      TextDirection.rtl,
    );
    // The deload banner's button; the program's own one is a single line now.
    expect(find.text('اسأل المساعد'), findsOneWidget);
    expect(find.byKey(const Key('program_authority_action')), findsOneWidget);
  });

  testWidgets('program shows a suggested deload and opens the assistant',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()..prescriptionOffline = true;
    final InMemoryWorkoutCacheStore cache = InMemoryWorkoutCacheStore();
    await cache.writePrescription(
      'account-alice',
      1,
      const Prescription(
        deload: DeloadDecision(
          state: DeloadState.suggested,
          reason: 'Acute readiness floor (1/5 logged).',
          volumeMultiplier: 0.5,
          intensityCapRpe: 7.0,
        ),
        targets: <PrescriptionTarget>[],
      ),
    );
    await _pumpProgram(tester, fake, workoutCacheStore: cache);
    await _pumpUntilFound(tester, find.text('Deload suggested'));

    expect(find.text('Acute readiness floor (1/5 logged).'), findsOneWidget);
    expect(
      find.text(
        'If applied: sets scaled to 50% of plan · RPE capped at 7. '
        'Your coach has been told.',
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('deload_banner.chat')));
    await _pumpUntilFound(tester, find.text('Assistant'));

    expect(find.byKey(const Key('chat_composer')), findsOneWidget);
  });

  testWidgets('program overview shows real days, prescriptions, and provenance',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.programVersion = 6;
    fake.programPublishedByCoachAccountId = 'account-coach-1';
    await _pumpProgram(tester, fake);

    expect(find.text('Upper/Lower 4x'), findsOneWidget);
    expect(find.text('Upper/Lower · 4 days/week'), findsOneWidget);
    expect(find.text('Version 6'), findsNothing);
    expect(find.text('Former coach'), findsOneWidget);

    // The warm-up stays on one line until it is tapped (#1360).
    expect(find.text('4 exercises · 12 sets'), findsOneWidget);
    expect(find.text('Warm-up · 1 move'), findsOneWidget);
    expect(find.text('Band Pull-Apart'), findsNothing);
    await tester.tap(find.byKey(const Key('program_warmup_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('Bench Press'), findsOneWidget);
    expect(
        find.text('Suggested substitutes: Incline DB Press'), findsOneWidget);
    expect(find.textContaining('3 × 5–8'), findsOneWidget);
    expect(find.textContaining('2 warm-up sets · rest 180s'), findsOneWidget);
    expect(find.text('Band Pull-Apart'), findsOneWidget);
    expect(find.text('2 × 15 · rest 45s'), findsOneWidget);
    expect(find.text('Pause on the chest.'), findsOneWidget);
    expect(find.text('Tempo: 3-1-1'), findsOneWidget);
    expect(find.text('Squeeze at the top.'), findsOneWidget);
    expect(find.text('Cardio'), findsOneWidget);
  });

  testWidgets('program overview compactly shows each set group and AMRAP',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'target_sets': 1,
              'target_reps_min': 5,
              'target_reps_max': 5,
              'target_rpe': 8,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 1, 'reps_min': 5, 'reps_max': 5, 'target_rir': 2},
                <String, dynamic>{
                  'sets': 2, 'reps_min': 10, 'reps_max': 12, 'target_rir': 1,
                  'load': <String, dynamic>{'kind': 'pct_of_first_group', 'value': 90},
                  'amrap_last_set': true,
                },
              ],
            },
          ],
        },
      ];
    await _pumpProgram(tester, fake);

    expect(find.textContaining('1 × 5 @ RIR 2'), findsOneWidget);
    expect(find.textContaining('2 × 10–12 @ RIR 1 · −10% · AMRAP'), findsOneWidget);
  });

  testWidgets('program load line shows the e1RM estimate in English and Arabic',
      (tester) async {
    for (final String languageCode in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      final FakeMayosApi fake = _signedInFake()
        ..baselinesBody = <Map<String, dynamic>>[
          <String, dynamic>{
            'exercise_id': 'bench_press',
            'sessions_logged': 1,
            'max_weight_kg': 100,
            'best_e1rm_kg': 110,
            'last_session': <String, dynamic>{},
          },
        ]
        ..programDaysOverride = <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Upper 1',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'exercise_id': 'bench_press',
                'exercise_name': 'Bench Press',
                'target_sets': 3,
                'target_reps_min': 5,
                'target_reps_max': 8,
                'target_rpe': 8.5,
                'load': <String, dynamic>{
                  'kind': 'pct_e1rm',
                  'value': 75,
                },
              },
            ],
          },
        ];
      await _pumpProgram(tester, fake, languageCode: languageCode);

      final Finder loadLine = find.textContaining('75% e1RM');
      expect(loadLine, findsOneWidget);
      expect(
        tester.widget<Text>(loadLine).data,
        contains('75% e1RM ≈ 82.5 kg'),
      );
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('exercise detail keeps notes and technique available',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake);

    expect(find.text('Pause on the chest.'), findsNothing);
    await tester.tap(find.text('Bench Press'));
    await _pumpUntilFound(tester, find.text('Pause on the chest.'));

    expect(find.text('Notes'), findsOneWidget);
    expect(find.text('Pause on the chest.'), findsOneWidget);
    expect(find.text('Technique'), findsOneWidget);

    await tester.tap(find.text('Technique'));
    await _pumpUntilFound(tester, find.textContaining('Lie on a flat bench'));
    expect(find.textContaining('Lie on a flat bench'), findsOneWidget);
  });

  testWidgets('program change summary is localized, capped, and dismissible in English',
      (tester) async {
    await _expectProgramChangeSummary(tester, 'en');
  });

  testWidgets('program change summary is localized, capped, and dismissible in Arabic',
      (tester) async {
    await _expectProgramChangeSummary(tester, 'ar');
  });

  testWidgets('approval without changes uses its English confirmation', (tester) async {
    await _expectProgramChangeSummary(tester, 'en', unchanged: true);
  });

  testWidgets('approval without changes uses its Arabic confirmation', (tester) async {
    await _expectProgramChangeSummary(tester, 'ar', unchanged: true);
  });

  testWidgets('unitemized program details are stated in English', (tester) async {
    await _expectOtherDetailsSummary(tester, 'en');
  });

  testWidgets('unitemized program details are stated in Arabic', (tester) async {
    await _expectOtherDetailsSummary(tester, 'ar');
  });

  testWidgets('fixed reps and fractional RIR render in English', (tester) async {
    await _expectPrescriptionFormatting(tester, 'en');
  });

  testWidgets('fixed reps and fractional RIR render in Arabic', (tester) async {
    await _expectPrescriptionFormatting(tester, 'ar');
  });

  testWidgets('a dismissed newest summary supersedes older unread summaries',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.playerNotices.addAll(<Map<String, dynamic>>[
      <String, dynamic>{
        'notice_id': 'newest-summary',
        'kind': 'program_published',
        'message': 'Your coach published program version 3.',
        'created_at': '2026-10-05T10:03:00Z',
        'read_at': null,
        'summary_dismissed_at': '2026-10-05T10:04:00Z',
        'program_change_summary': <String, dynamic>{
          'version': 1,
          'unchanged': false,
          'changes': <Map<String, dynamic>>[
            <String, dynamic>{
              'type': 'exercise_added',
              'day': 'Upper 1',
              'exercise': 'Newest summary exercise',
            },
          ],
        },
      },
      <String, dynamic>{
        'notice_id': 'older-summary',
        'kind': 'program_published',
        'message': 'Your coach published program version 2.',
        'created_at': '2026-10-05T10:02:00Z',
        'read_at': null,
        'summary_dismissed_at': null,
        'program_change_summary': <String, dynamic>{
          'version': 1,
          'unchanged': false,
          'changes': <Map<String, dynamic>>[
            <String, dynamic>{
              'type': 'exercise_added',
              'day': 'Upper 1',
              'exercise': 'Older summary exercise',
            },
          ],
        },
      },
    ]);

    await _pumpProgram(tester, fake);

    expect(find.textContaining('Newest summary exercise'), findsNothing);
    expect(find.textContaining('Older summary exercise'), findsNothing);
    expect(find.text('Program changes'), findsNothing);
  });

  for (final ThemeMode mode in <ThemeMode>[ThemeMode.light, ThemeMode.dark]) {
    testWidgets('program renders in ${mode.name} theme without overflow',
        (tester) async {
      final FakeMayosApi fake = _signedInFake();
      await _pumpProgram(
        tester,
        fake,
        mode: mode,
        size: const Size(360, 640),
      );

      expect(
        Theme.of(tester.element(find.text('Upper/Lower 4x'))).brightness,
        mode == ThemeMode.dark ? Brightness.dark : Brightness.light,
      );

      tester.platformDispatcher.textScaleFactorTestValue = 2.0;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await tester.pump(const Duration(milliseconds: 200));
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'substitution picker and other-day option fit 360dp in ${mode.name} theme',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..repeatBenchPressOnOtherDays = true;
      await _pumpProgram(
        tester,
        fake,
        mode: mode,
        size: const Size(360, 640),
      );

      await _chooseCableFly(tester);
      expect(find.text('Also replace on 2 other days'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.tap(find.text('Also replace on 2 other days'));
      await tester.pump();
      await tester.tap(find.text('Substitute'));
      await tester.pumpAndSettle();
      await _pumpUntilFound(tester, find.text('Undo'));
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets(
      'issue 170: previous coach publication leaves the new assignment in direct control',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..programPublishedByCoachAccountId = 'account-former-coach';
    await _pumpProgram(tester, fake);

    await _chooseCableFly(tester);
    await _pumpUntilFound(tester, find.text('Cable Fly'));
    expect(fake.programSubstitutionRequests, hasLength(1));
    expect(fake.programRequests, isEmpty);
    expect(fake.programSubstitutionRequests.single, <String, dynamic>{
      'day_name': 'Upper 1',
      'week_order': 1,
      'day_order': 1,
      'exercise_id': 'bench_press',
      'replacement_exercise_id': 'cable_fly',
      'all_occurrences': false,
    });
    expect(find.text('Undo'), findsOneWidget);

    await tester.tap(find.text('Undo'));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Bench Press'));
    expect(fake.programSubstitutionRequests, hasLength(1));
    expect(fake.programSubstitutionUndoRequests, hasLength(1));
    expect(fake.programSubstitutionUndoRequests.single, <String, dynamic>{
      'restore_version': 1,
      'expected_active_version': 2,
    });
  });

  for (final ThemeMode mode in <ThemeMode>[ThemeMode.light, ThemeMode.dark]) {
    testWidgets(
        'coach substitution requests are prefilled and fit 360dp in ${mode.name} theme',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..activeAssignmentId = 'assignment-1'
        ..activeCoachDisplayName = 'Coach Alice'
        ..programPublishedByCoachAccountId = 'account-coach-1'
        ..coachControlsProgram = true;
      await _pumpProgram(
        tester,
        fake,
        mode: mode,
        size: const Size(360, 640),
      );

      await _openSubstitutePicker(tester);
      await tester.tap(find.text('Cable Fly'));
      await usePreviewedExercise(tester);
      await tester.pumpAndSettle();

      final Finder requestDialog = find.byType(AlertDialog);
      expect(
        find.descendant(of: requestDialog, matching: find.text('Upper 1')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: requestDialog, matching: find.text('Bench Press')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: requestDialog, matching: find.text('Cable Fly')),
        findsOneWidget,
      );
      expect(find.byKey(const Key('program_request_day_field')), findsNothing);
      expect(find.byKey(const Key('program_request_exercise_field')),
          findsNothing);
      expect(find.byKey(const Key('program_request_replacement_field')),
          findsNothing);
      expect(
        find.descendant(of: requestDialog, matching: find.text('bench_press')),
        findsNothing,
      );

      await tester.tap(find.byKey(const Key('program_request_submit_button')));
      await tester.pumpAndSettle();
      expect(find.text('A reason is required.'), findsOneWidget);
      await tester.enterText(
        find.byKey(const Key('program_request_reason_field')),
        'The current movement hurts my shoulder.',
      );
      await tester.tap(find.byKey(const Key('program_request_submit_button')));
      await tester.pumpAndSettle();
      await _pumpUntilFound(
        tester,
        find.textContaining('Your coach has been asked to replace'),
      );

      expect(fake.programRequests, hasLength(1));
      expect(fake.programRequests.single,
          containsPair('kind', 'exercise_substitution'));
      expect(fake.programRequests.single, containsPair('day_name', 'Upper 1'));
      expect(fake.programRequests.single, containsPair('week_order', 1));
      expect(fake.programRequests.single, containsPair('day_order', 1));
      expect(fake.programRequests.single,
          containsPair('exercise_id', 'bench_press'));
      expect(fake.programRequests.single,
          containsPair('replacement_exercise_id', 'cable_fly'));
      expect(fake.programRequests.single,
          containsPair('reason', 'The current movement hurts my shoulder.'));
      expect(fake.programSubstitutionRequests, isEmpty);
      expect(find.text('Bench Press'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('stale request authority refreshes into direct substitution',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..activeAssignmentId = 'assignment-1'
      ..activeCoachDisplayName = 'Coach Alice'
      ..programPublishedByCoachAccountId = 'account-coach-1'
      ..coachControlsProgram = true;
    await _pumpProgram(tester, fake);

    await _openSubstitutePicker(tester);
    await tester.tap(find.text('Cable Fly'));
    await usePreviewedExercise(tester);
    await tester.pumpAndSettle();
    fake.coachControlsProgram = false;
    await tester.enterText(
      find.byKey(const Key('program_request_reason_field')),
      'The current movement hurts my shoulder.',
    );
    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Undo'));

    expect(fake.programRequests, isEmpty);
    expect(fake.programSubstitutionRequests, hasLength(1));
    expect(
      find.textContaining(
          'Program authority changed. Continuing with direct substitution.'),
      findsOneWidget,
    );
    expect(find.text('Cable Fly'), findsOneWidget);
  });

  testWidgets('stale direct authority refreshes into a coach request',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake);

    await _openSubstitutePicker(tester);
    fake.coachControlsProgram = true;
    await tester.tap(find.text('Cable Fly'));
    await usePreviewedExercise(tester);
    await tester.pumpAndSettle();

    expect(
        find.byKey(const Key('program_request_reason_field')), findsOneWidget);
    expect(fake.programSubstitutionRequests, isEmpty);
    await tester.enterText(
      find.byKey(const Key('program_request_reason_field')),
      'The current movement hurts my shoulder.',
    );
    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await tester.pumpAndSettle();

    expect(fake.programRequests, hasLength(1));
    expect(fake.programRequests.single['replacement_exercise_id'], 'cable_fly');
    expect(fake.programSubstitutionRequests, isEmpty);
  });

  testWidgets(
      'substitution leaves an active workout frozen and seeds the next one',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    final InMemoryActiveWorkoutStore activeWorkouts =
        InMemoryActiveWorkoutStore();
    await _pumpProgram(tester, fake, activeWorkoutStore: activeWorkouts);
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byKey(const Key('program_day_heading'))),
      listen: false,
    );
    final ApiClient api = container.read(apiClientProvider);
    final TrainingProgram initialProgram =
        (await _waitWithPumps(tester, api.activeProgram()))!;
    final ActiveWorkoutController controller =
        container.read(activeWorkoutControllerProvider.notifier);
    expect(
      await _waitWithPumps(
        tester,
        controller.startFromDay(
          accountId: 'account-alice',
          day: initialProgram.days.first,
          programVersion: initialProgram.version,
        ),
      ),
      StartWorkoutOutcome.started,
    );
    ActiveWorkout? frozenWorkout = await activeWorkouts.read('account-alice');
    expect(frozenWorkout, isNotNull);
    expect(frozenWorkout!.exercises.map((e) => e.exerciseId),
        contains('bench_press'));
    await _chooseCableFly(tester);
    await _pumpUntilFound(tester, find.text('Cable Fly'));

    frozenWorkout = await activeWorkouts.read('account-alice');
    expect(frozenWorkout!.exercises.map((e) => e.exerciseId),
        contains('bench_press'));
    expect(frozenWorkout.exercises.map((e) => e.exerciseId),
        isNot(contains('cable_fly')));

    await _waitWithPumps(
      tester,
      controller.discard(
        accountId: 'account-alice',
        workoutId: frozenWorkout.id,
      ),
    );
    final TrainingProgram updatedProgram =
        (await _waitWithPumps(tester, api.activeProgram()))!;
    expect(
      await _waitWithPumps(
        tester,
        controller.startFromDay(
          accountId: 'account-alice',
          day: updatedProgram.days.first,
          programVersion: updatedProgram.version,
        ),
      ),
      StartWorkoutOutcome.started,
    );
    final ActiveWorkout? nextWorkout =
        await activeWorkouts.read('account-alice');
    expect(nextWorkout, isNotNull);
    expect(
        nextWorkout!.exercises.map((e) => e.exerciseId), contains('cable_fly'));
    expect(nextWorkout.exercises.map((e) => e.exerciseId),
        isNot(contains('bench_press')));
  });

  testWidgets('a picker candidate opens the shared exercise screen; Back changes nothing (#803)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgram(tester, fake);

    await _openSubstitutePicker(tester);
    await tester.tap(find.text('Cable Fly'));
    await tester.pumpAndSettle();

    final ExerciseDetailScreen preview =
        tester.widget<ExerciseDetailScreen>(find.byType(ExerciseDetailScreen));
    expect(preview.exerciseId, 'cable_fly');
    expect(preview.offer, ExerciseDetailOffer.use);
    expect(find.text('Use this exercise'), findsOneWidget);

    // Back: the route pops without a result.
    Navigator.of(tester.element(find.byType(ExerciseDetailScreen))).pop();
    await tester.pumpAndSettle();
    expect(find.byType(ExerciseDetailScreen), findsNothing);
    expect(find.text('Cable Fly'), findsOneWidget); // still in the picker
    expect(fake.programSubstitutionRequests, isEmpty);

    await tester.tap(find.text('Cable Fly'));
    await tester.pumpAndSettle();
    await usePreviewedExercise(tester);
    expect(find.byType(ExerciseDetailScreen), findsNothing);
  });

  testWidgets('other-day choice substitutes all occurrences', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..repeatBenchPressOnOtherDays = true;
    await _pumpProgram(tester, fake);

    await _chooseCableFly(tester);
    expect(find.text('Also replace on 2 other days'), findsOneWidget);
    await tester.tap(find.text('Also replace on 2 other days'));
    await tester.pump();
    await tester.tap(find.text('Substitute'));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Cable Fly'));

    expect(fake.programSubstitutionRequests.single['all_occurrences'], isTrue);
    expect(
      (fake.programDaysOverride ?? <Map<String, dynamic>>[])
          .expand(
              (Map<String, dynamic> day) => day['exercises'] as List<dynamic>)
          .where((dynamic row) =>
              (row as Map<String, dynamic>)['exercise_id'] == 'bench_press'),
      isEmpty,
    );
  });

  testWidgets('Edit day saves reordered exercises and counts once', (tester) async {
    final SemanticsHandle semantics = tester.ensureSemantics();
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    expect(_inEditDialog('Edit day'), findsOneWidget);
    expect(find.text('Bench Press'), findsWidgets);
    await tester.tap(find.byTooltip('Increase working sets for Bench Press'));
    await tester.pump();
    expect(find.bySemanticsLabel('Bench Press: 4 working sets'), findsOneWidget);
    await tester.tap(find.byTooltip('Decrease working sets for Bench Press'));
    await tester.pump();
    expect(find.bySemanticsLabel('Bench Press: 3 working sets'), findsOneWidget);
    final Finder benchHandle = find.bySemanticsLabel('Reorder Bench Press');
    final Offset benchStart = tester.getCenter(benchHandle);
    await tester.dragFrom(benchStart, benchStart + const Offset(0, 120));
    await tester.pumpAndSettle();
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    expect(fake.programEditRequests, hasLength(1));
    expect(fake.programEditRequests.single, <String, dynamic>{
      'day_name': 'Upper 1',
      'week_order': 1,
      'day_order': 1,
      'expected_active_version': 1,
      'exercises': <Map<String, dynamic>>[
        <String, dynamic>{'source_index': 1, 'exercise_id': 'overhead_press', 'target_sets': 3},
        <String, dynamic>{'source_index': 2, 'exercise_id': 'barbell_row', 'target_sets': 3},
        <String, dynamic>{'source_index': 3, 'exercise_id': 'lat_pulldown', 'target_sets': 3},
        <String, dynamic>{'source_index': 0, 'exercise_id': 'bench_press', 'target_sets': 3},
      ],
    });
    expect(
      tester.getTopLeft(find.text('Overhead Press')).dy,
      lessThan(tester.getTopLeft(find.text('Barbell Row')).dy),
    );
    expect(
      tester.getTopLeft(find.text('Barbell Row')).dy,
      lessThan(tester.getTopLeft(find.text('Lat Pulldown')).dy),
    );
    expect(
      tester.getTopLeft(find.text('Lat Pulldown')).dy,
      lessThan(tester.getTopLeft(find.text('Bench Press').last).dy),
    );
    expect(find.textContaining('3 × 5–8'), findsOneWidget);
    semantics.dispose();
  });

  testWidgets('Edit day add flow starts at two sets and allows one through four in both languages', (tester) async {
    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi fake = _signedInFake()..programVersion = 1;
      await _pumpProgram(tester, fake, languageCode: language);
      await tester.tap(find.byKey(const Key('program_edit_day_1')));
      await tester.pumpAndSettle();
      final String addLabel = language == 'ar' ? 'إضافة تمرين إلى البرنامج' : 'Add exercise';
      expect(find.text(addLabel), findsOneWidget);
      await tester.tap(find.text(addLabel));
      await tester.pumpAndSettle();
      expect(find.text(language == 'ar' ? 'عرض كل المعدات' : 'Show all equipment'), findsOneWidget);
      expect(find.text(language == 'ar' ? 'حسب المعدات المتاحة' : 'Equipment access'), findsOneWidget);
      await tester.tap(find.text(language == 'ar' ? 'عرض كل المعدات' : 'Show all equipment'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, 'Bicep Curl');
      await tester.tap(find.text(language == 'ar' ? 'بحث' : 'Search').last);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Bicep Curl').last);
      await usePreviewedExercise(tester);
      await tester.pumpAndSettle();
      expect(find.text('Bicep Curl'), findsWidgets);
      expect(find.text('2'), findsWidgets);
      await tester.tap(find.byTooltip(language == 'ar'
          ? 'تقليل مجموعات التدريب لتمرين Bicep Curl'
          : 'Decrease working sets for Bicep Curl'));
      await tester.pump();
      expect(find.bySemanticsLabel(language == 'ar'
          ? 'عدد مجموعات التدريب لتمرين Bicep Curl: مجموعة تدريب واحدة'
          : 'Bicep Curl: 1 working set'), findsOneWidget);
      for (var i = 0; i < 3; i++) {
        await tester.tap(find.byTooltip(language == 'ar'
            ? 'زيادة مجموعات التدريب لتمرين Bicep Curl'
            : 'Increase working sets for Bicep Curl'));
        await tester.pump();
      }
      expect(find.bySemanticsLabel(language == 'ar'
          ? 'عدد مجموعات التدريب لتمرين Bicep Curl: '
              '\u20664\u2069 مجموعات تدريب'
          : 'Bicep Curl: 4 working sets'), findsOneWidget);
      await tester.tap(find.byKey(const Key('program_edit_save_button')));
      await tester.pumpAndSettle();
      final List<dynamic> requested = fake.programEditRequests.single['exercises'] as List<dynamic>;
      expect((requested.last as Map<String, dynamic>)['show_all_equipment'], isTrue);
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });

  testWidgets('Edit day previews and shows a non-blocking volume warning', (tester) async {
    for (final String language in <String>['en', 'ar']) {
      await tester.pumpWidget(const SizedBox.shrink());
      final FakeMayosApi fake = _signedInFake()
        ..programVersion = 1
        ..programEditPreviewWarnings = <Map<String, dynamic>>[
          <String, dynamic>{'muscle': 'Chest', 'weekly_sets': 11, 'ceiling': 10},
        ];
      await _pumpProgram(tester, fake, languageCode: language);
      await tester.tap(find.byKey(const Key('program_edit_day_1')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('program_edit_save_button')));
      await tester.pumpAndSettle();
      expect(find.text(language == 'ar' ? 'تنبيه بشأن حجم التدريب' : 'Volume warning'), findsOneWidget);
      expect(
        find.textContaining(language == 'ar'
            ? 'سيصل تدريب الصدر إلى'
            : 'Chest will reach 11 weekly working sets'),
        findsOneWidget,
      );
      await tester.tap(find.text(language == 'ar' ? 'حفظ على أي حال' : 'Save anyway'));
      await tester.pumpAndSettle();
      expect(fake.programEditRequests.where((row) => row['preview'] != true), hasLength(1));
    }
  });

  testWidgets('Edit day keeps duplicate rows within their own set caps',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'warmup_sets': 1,
              'target_sets': 2,
              'target_reps_min': 5,
              'target_reps_max': 8,
              'target_rpe': 8.5,
              'rest_seconds': 90,
              'notes': 'First copy.',
            },
            <String, dynamic>{
              'exercise_id': 'overhead_press',
              'exercise_name': 'Overhead Press',
              'warmup_sets': 1,
              'target_sets': 3,
              'target_reps_min': 6,
              'target_reps_max': 10,
              'target_rpe': 8,
              'rest_seconds': 150,
              'notes': null,
            },
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'warmup_sets': 2,
              'target_sets': 4,
              'target_reps_min': 8,
              'target_reps_max': 12,
              'target_rpe': 7,
              'rest_seconds': 180,
              'notes': 'Second copy.',
            },
          ],
        },
      ];
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_edit_decrease_0')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_increase_0')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_increase_0')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_decrease_2')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_increase_2')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_increase_2')));
    await tester.pump();

    expect(find.bySemanticsLabel('Bench Press: 3 working sets'), findsOneWidget);
    expect(find.bySemanticsLabel('Bench Press: 4 working sets'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    expect(fake.programEditRequests.single['exercises'], <Map<String, dynamic>>[
      <String, dynamic>{
        'source_index': 0,
        'exercise_id': 'bench_press',
        'target_sets': 3,
      },
      <String, dynamic>{
        'source_index': 1,
        'exercise_id': 'overhead_press',
        'target_sets': 3,
      },
      <String, dynamic>{
        'source_index': 2,
        'exercise_id': 'bench_press',
        'target_sets': 4,
      },
    ]);
  });

  testWidgets('Edit day stepper increments the total across set groups', (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press', 'exercise_name': 'Bench Press',
              'target_sets': 1, 'target_reps_min': 5, 'target_reps_max': 8,
              'target_rpe': 8, 'rest_seconds': 90,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 1, 'reps_min': 5, 'reps_max': 8, 'target_rir': 2},
                <String, dynamic>{'sets': 2, 'reps_min': 8, 'reps_max': 12, 'target_rir': 3},
              ],
            },
          ],
        },
      ];
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    expect(find.bySemanticsLabel('Bench Press: 3 working sets'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_edit_increase_0')));
    await tester.pump();
    expect(find.bySemanticsLabel('Bench Press: 4 working sets'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();
    final List<dynamic> requested = fake.programEditRequests.single['exercises'] as List<dynamic>;
    expect((requested.single as Map<String, dynamic>)['target_sets'], 4);
  });

  List<Map<String, dynamic>> backoffDay() => <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press', 'exercise_name': 'Bench Press',
              'target_sets': 1, 'target_reps_min': 5, 'target_reps_max': 8,
              'target_rpe': 8, 'rest_seconds': 90,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 1, 'reps_min': 5, 'reps_max': 8, 'target_rir': 2},
                <String, dynamic>{'sets': 2, 'reps_min': 8, 'reps_max': 12, 'target_rir': 3},
              ],
            },
            <String, dynamic>{
              'exercise_id': 'row', 'exercise_name': 'Barbell Row',
              'target_sets': 3, 'target_reps_min': 8, 'target_reps_max': 12,
              'target_rpe': 8, 'rest_seconds': 90,
            },
          ],
        },
      ];

  testWidgets('Edit day sends an untouched back-off exercise as its total (#787)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = backoffDay();
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    // Change only the other exercise; Bench Press (1 top set + 2 back-offs) is untouched.
    await tester.tap(find.byKey(const Key('program_edit_decrease_1')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    final List<dynamic> requested = fake.programEditRequests.single['exercises'] as List<dynamic>;
    expect((requested[0] as Map<String, dynamic>)['target_sets'], 3);
    expect((requested[1] as Map<String, dynamic>)['target_sets'], 2);
  });

  testWidgets('a refused day edit keeps the dialog open with the edits and names the exercise',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = backoffDay()
      ..programEditRefusal = <String, dynamic>{
        'detail': 'Working sets must be from 1 to 4.',
        'code': 'invalid_set_count',
        'message_code': 'program.edit.invalid_set_count.v1',
        'message_params': <String, dynamic>{},
        'message_fallback': 'Working sets must be from 1 to 4.',
        'exercise_position': 1,
      };
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_edit_decrease_1')));
    await tester.pump();
    expect(find.bySemanticsLabel('Barbell Row: 2 working sets'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('program_edit_save_button')), findsOneWidget);
    expect(
      find.text("Couldn't save Barbell Row: Working sets must be from 1 to 4."),
      findsOneWidget,
    );
    expect(find.bySemanticsLabel('Barbell Row: 2 working sets'), findsOneWidget);
    expect(fake.programEditRequests, isEmpty);
  });

  testWidgets('grouped day edit lowers to one set with no locked rows (#824)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'target_sets': 3,
              'target_reps_min': 3,
              'target_reps_max': 3,
              'target_rpe': 9,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 3, 'reps_min': 3, 'reps_max': 3, 'target_rir': 1},
                <String, dynamic>{'sets': 2, 'reps_min': 8, 'reps_max': 8, 'target_rir': 2},
              ],
            },
          ],
        },
      ];
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    expect(find.textContaining('back-off'), findsNothing);
    for (final int sets in <int>[4, 3, 2, 1]) {
      await tester.tap(find.byKey(const Key('program_edit_decrease_0')));
      await tester.pump();
      expect(find.bySemanticsLabel('Bench Press: $sets ${sets == 1 ? 'working set' : 'working sets'}'), findsOneWidget);
    }
    expect(tester.widget<IconButton>(find.byKey(const Key('program_edit_decrease_0'))).onPressed, isNull);
    expect(find.textContaining('back-off'), findsNothing);
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    expect(fake.programEditRequests.single['exercises'], <Map<String, dynamic>>[
      <String, dynamic>{
        'source_index': 0,
        'exercise_id': 'bench_press',
        'target_sets': 1,
      },
    ]);
  });

  testWidgets('grouped exercise stepper caps an existing five-set total at five',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <dynamic>[],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press', 'exercise_name': 'Bench Press',
              'target_sets': 3, 'target_reps_min': 5, 'target_reps_max': 8,
              'target_rpe': 8,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 3, 'reps_min': 5, 'reps_max': 8, 'target_rir': 2},
                <String, dynamic>{'sets': 2, 'reps_min': 8, 'reps_max': 12, 'target_rir': 3},
              ],
            },
          ],
        },
      ];
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();

    expect(find.bySemanticsLabel('Bench Press: 5 working sets'), findsOneWidget);
    expect(tester.widget<IconButton>(find.byKey(const Key('program_edit_increase_0'))).onPressed, isNull);
    expect(tester.widget<IconButton>(find.byKey(const Key('program_edit_decrease_0'))).onPressed, isNotNull);
    await tester.tap(find.byKey(const Key('program_edit_decrease_0')));
    await tester.pump();
    expect(find.bySemanticsLabel('Bench Press: 4 working sets'), findsOneWidget);
    expect(tester.widget<IconButton>(find.byKey(const Key('program_edit_increase_0'))).onPressed, isNotNull);
    await tester.tap(find.byKey(const Key('program_edit_increase_0')));
    await tester.pump();
    expect(find.bySemanticsLabel('Bench Press: 5 working sets'), findsOneWidget);
    expect(tester.widget<IconButton>(find.byKey(const Key('program_edit_increase_0'))).onPressed, isNull);
  });

  testWidgets('Edit day Cancel discards changes and the last row cannot be removed',
      (tester) async {
    final SemanticsHandle semantics = tester.ensureSemantics();
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    await _pumpProgram(tester, fake);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Decrease working sets for Bench Press'));
    await tester.pump();
    final Finder benchHandle = find.bySemanticsLabel('Reorder Bench Press');
    final Offset benchStart = tester.getCenter(benchHandle);
    await tester.dragFrom(benchStart, benchStart + const Offset(0, 120));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Remove Bench Press'));
    await tester.tap(find.byTooltip('Remove Overhead Press'));
    await tester.tap(find.byTooltip('Remove Barbell Row'));
    await tester.pump();
    await tester.tap(find.byTooltip('Remove Lat Pulldown'));
    await tester.pump();
    expect(find.text('Lat Pulldown'), findsWidgets);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();

    expect(fake.programEditRequests, isEmpty);
    expect(
      tester.getTopLeft(find.text('Bench Press')).dy,
      lessThan(tester.getTopLeft(find.text('Overhead Press')).dy),
    );
    expect(find.textContaining('3 × 5–8'), findsOneWidget);
    semantics.dispose();
  });

  testWidgets('Edit day is hidden when a coach controls the program',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..coachControlsProgram = true
      ..programPublishedByCoachAccountId = 'account-coach-1';
    await _pumpProgram(tester, fake);

    expect(find.byKey(const Key('program_edit_day_1')), findsNothing);
  });

  testWidgets('Edit day count controls and reorder handle are accessible in Arabic',
      (tester) async {
    final SemanticsHandle semantics = tester.ensureSemantics();
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    await _pumpProgram(tester, fake, languageCode: 'ar');

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();

    expect(
      find.byTooltip('تقليل مجموعات التدريب لتمرين Bench Press'),
      findsOneWidget,
    );
    expect(
      find.byTooltip('زيادة مجموعات التدريب لتمرين Bench Press'),
      findsOneWidget,
    );
    expect(find.bySemanticsLabel('إعادة ترتيب Bench Press'), findsOneWidget);
    await tester.tap(
      find.byTooltip('تقليل مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    expect(
      find.bySemanticsLabel(
        'عدد مجموعات التدريب لتمرين Bench Press: مجموعتا تدريب',
      ),
      findsOneWidget,
    );
    await tester.tap(
      find.byTooltip('تقليل مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    await tester.tap(
      find.byTooltip('تقليل مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    expect(
      find.bySemanticsLabel(
        'عدد مجموعات التدريب لتمرين Bench Press: مجموعة تدريب واحدة',
      ),
      findsOneWidget,
    );
    await tester.tap(
      find.byTooltip('زيادة مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    await tester.tap(
      find.byTooltip('زيادة مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    await tester.tap(
      find.byTooltip('زيادة مجموعات التدريب لتمرين Bench Press'),
    );
    await tester.pump();
    expect(
      find.bySemanticsLabel(
        'عدد مجموعات التدريب لتمرين Bench Press: '
        '\u20664\u2069 مجموعات تدريب',
      ),
      findsOneWidget,
    );

    await tester.tap(find.text('إلغاء'));
    await tester.pumpAndSettle();
    expect(fake.programEditRequests, isEmpty);
    semantics.dispose();
  });

  testWidgets('the next workout starts with the edited order and counts',
      (tester) async {
    final SemanticsHandle semantics = tester.ensureSemantics();
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    final InMemoryActiveWorkoutStore activeWorkouts =
        InMemoryActiveWorkoutStore();
    await _pumpProgram(tester, fake, activeWorkoutStore: activeWorkouts);

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Decrease working sets for Bench Press'));
    await tester.pump();
    final Finder benchHandle = find.bySemanticsLabel('Reorder Bench Press');
    final Offset benchStart = tester.getCenter(benchHandle);
    await tester.dragFrom(benchStart, benchStart + const Offset(0, 120));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Log workout'));
    await _pumpUntilFound(tester, find.byType(WorkoutLoggerScreen));
    expect(find.byType(WorkoutLoggerScreen), findsOneWidget);

    expect(find.text('Overhead Press'), findsOneWidget);
    expect(find.text('Bench Press'), findsOneWidget);
    expect(find.text('Barbell Row'), findsOneWidget);
    expect(
      tester.getTopLeft(find.text('Overhead Press')).dy,
      lessThan(tester.getTopLeft(find.text('Barbell Row')).dy),
    );
    expect(
      tester.getTopLeft(find.text('Barbell Row')).dy,
      lessThan(tester.getTopLeft(find.text('Lat Pulldown')).dy),
    );
    expect(
      tester.getTopLeft(find.text('Lat Pulldown')).dy,
      lessThan(tester.getTopLeft(find.text('Bench Press')).dy),
    );
    expect(find.text('0/11 sets'), findsOneWidget);
    expect(fake.programEditRequests, hasLength(1));
    semantics.dispose();
  });

  testWidgets('Arabic program logging reaches a summary with original facts',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programDaysOverride = <Map<String, dynamic>>[
        <String, dynamic>{
          'day_name': 'Upper 1',
          'day_order': 1,
          'warmup_exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'band_pull_apart',
              'exercise_name': 'Band Pull-Apart',
              'sets': 1,
              'reps': 15,
              'rest_seconds': 45,
            },
          ],
          'exercises': <Map<String, dynamic>>[
            <String, dynamic>{
              'exercise_id': 'bench_press',
              'exercise_name': 'Bench Press',
              'warmup_sets': 0,
              'target_sets': 1,
              'target_reps_min': 5,
              'target_reps_max': 8,
              'target_rpe': 8.5,
              'rest_seconds': 180,
            },
          ],
        },
      ];
    tester.view.viewPadding = const FakeViewPadding();
    addTearDown(tester.view.resetViewPadding);
    await _pumpProgram(
      tester,
      fake,
      languageCode: 'ar',
      activeWorkoutStore: InMemoryActiveWorkoutStore(),
      clock: finishFlowTestClock(),
    );

    await tester.tap(find.text('تسجيل حصة تدريبية'));
    final Finder logger = find.byType(WorkoutLoggerScreen);
    await _pumpUntilFound(tester, logger);
    expect(logger, findsOneWidget);
    await _pumpUntilFound(
      tester,
      find.byKey(const ValueKey<String>('logger.cell.0.0.rir')),
    );
    expect(
      find.byKey(const ValueKey<String>('logger.cell.0.0.rir')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: logger, matching: find.text('Bench Press')),
      findsOneWidget,
    );
    expect(find.text('حركة إحماء'), findsOneWidget);
    expect(find.text('تكرارات'), findsWidgets);
    expect(find.text('RIR'), findsOneWidget);
    await tester.tap(
      find.byKey(const ValueKey<String>('logger.cell.0.0.rir')),
    );
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('RIR'), findsWidgets);
    expect(find.text('التكرارات المتبقية'), findsNothing);
    await tester.tap(find.byKey(const ValueKey<String>('logger.key.hide')));
    await tester.pump(const Duration(milliseconds: 100));

    await tester.tap(
      find.byKey(const ValueKey<String>('logger.cell.0.0.kg')),
    );
    await tester.pump(const Duration(milliseconds: 100));
    for (final String digit in <String>['1', '0', '0']) {
      await tester.tap(find.byKey(ValueKey<String>('logger.key.$digit')));
    }
    await tester.tap(find.byKey(const ValueKey<String>('logger.key.hide')));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(
      find.byKey(const ValueKey<String>('logger.cell.0.0.reps')),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byKey(const ValueKey<String>('logger.key.5')));
    await tester.tap(find.byKey(const ValueKey<String>('logger.key.hide')));
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byKey(const ValueKey<String>('logger.tick.0.0')));

    final Finder finish = find.widgetWithText(FilledButton, 'إنهاء الحصة');
    await tester.ensureVisible(finish);
    await tester.tap(finish);
    await _pumpUntilFound(tester, find.text('ملخص الحصة'));

    expect(find.text('ملخص الحصة'), findsOneWidget);
    expect(find.text('إجمالي الوزن المرفوع'), findsOneWidget);
    expect(find.text('kg'), findsOneWidget);
    final String renderedText = find
        .byType(Text)
        .evaluate()
        .map((Element element) => (element.widget as Text).data ?? '')
        .join('\n');
    expect(renderedText, contains('500'));
    expect(renderedText, isNot(matches(RegExp(r'[٠-٩۰-۹]'))));
    expect(tester.takeException(), isNull);
  });

  testWidgets('Edit day stale version reloads the program and explains in English',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..programVersion = 1
      ..programEditVersionConflict = true;
    await _pumpProgram(tester, fake);
    final int initialReads = fake.activeProgramRequests;

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();
    await _pumpUntilFound(
      tester,
      find.text('Your program changed while you were editing. Your changes were not saved.'),
    );

    expect(fake.activeProgramRequests, initialReads + 1);
    expect(fake.programEditRequests, isEmpty);
  });

  testWidgets('Edit day lost authority reloads the program and explains in Arabic',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    await _pumpProgram(tester, fake, languageCode: 'ar');
    final int initialReads = fake.activeProgramRequests;

    expect(find.text('تعديل اليوم'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    expect(_inEditDialog('تعديل اليوم'), findsOneWidget);
    expect(find.text('حفظ'), findsOneWidget);
    expect(find.byTooltip('إزالة Bench Press'), findsOneWidget);
    fake.coachControlsProgram = true;
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();
    await _pumpUntilFound(
      tester,
      find.text('يتحكم مدربك الآن في هذا البرنامج. لم تُحفظ تغييراتك.'),
    );

    expect(fake.activeProgramRequests, initialReads + 1);
    expect(fake.programEditRequests, isEmpty);
    expect(find.byKey(const Key('program_edit_day_1')), findsNothing);
  });

  testWidgets('Program edit leaves an open workout unchanged', (tester) async {
    final FakeMayosApi fake = _signedInFake()..programVersion = 1;
    final InMemoryActiveWorkoutStore activeWorkouts =
        InMemoryActiveWorkoutStore();
    await _pumpProgram(tester, fake, activeWorkoutStore: activeWorkouts);
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byKey(const Key('program_day_heading'))),
      listen: false,
    );
    final TrainingProgram initialProgram =
        (await _waitWithPumps(tester, container.read(apiClientProvider).activeProgram()))!;
    final ActiveWorkoutController controller =
        container.read(activeWorkoutControllerProvider.notifier);
    expect(
      await _waitWithPumps(
        tester,
        controller.startFromDay(
          accountId: 'account-alice',
          day: initialProgram.days.first,
          programVersion: initialProgram.version,
        ),
      ),
      StartWorkoutOutcome.started,
    );
    final ActiveWorkout before = (await activeWorkouts.read('account-alice'))!;

    await tester.tap(find.byKey(const Key('program_edit_day_1')));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Remove Bench Press'));
    await tester.tap(find.byKey(const Key('program_edit_save_button')));
    await tester.pumpAndSettle();

    final ActiveWorkout after = (await activeWorkouts.read('account-alice'))!;
    expect(after.id, before.id);
    expect(
      after.exercises.map((ActiveWorkoutExercise item) => item.exerciseId),
      before.exercises.map((ActiveWorkoutExercise item) => item.exerciseId),
    );
    expect(after.programVersion, before.programVersion);
    expect(fake.programEditRequests, hasLength(1));
  });

  testWidgets('Player sees the final-week message in English and Arabic',
      (tester) async {
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _signedInFake();
      _setTwoWeekProgram(fake, finalWeekCompleted: false);
      await _pumpProgram(tester, fake, languageCode: language);

      expect(
        find.text(language == 'ar'
            ? 'الأسبوع الأخير في برنامجك التدريبي'
            : "Your program's final week"),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey<String>('program.final_week_message')),
          findsOneWidget);

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
    }
  });

  testWidgets('Coach-controlled Player waits after the final week in both languages',
      (tester) async {
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _signedInFake();
      _setTwoWeekProgram(
        fake,
        finalWeekCompleted: true,
        coachControlsProgram: true,
      );
      await _pumpProgram(tester, fake, languageCode: language);

      expect(
        find.text(language == 'ar'
            ? 'بانتظار المرحلة التالية من مدربك'
            : "Waiting for your coach's next block"),
        findsOneWidget,
      );
      expect(
        find.text(language == 'ar' ? 'كرّر من الأسبوع 1' : 'Repeat from week 1'),
        findsNothing,
      );
      expect(
        find.text(language == 'ar'
            ? 'أنشئ برنامجًا تدريبيًا جديدًا'
            : 'Generate a new program'),
        findsNothing,
      );

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
    }
  });

  testWidgets('Player with Program authority gets both next-block choices',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    _setTwoWeekProgram(fake, finalWeekCompleted: true);
    await _pumpProgram(tester, fake);

    expect(find.byKey(const ValueKey<String>('program.final_week_choices')),
        findsOneWidget);
    expect(find.text('Repeat from week 1'), findsOneWidget);
    expect(find.text('Generate a new program'), findsOneWidget);

    await tester.ensureVisible(find.text('Repeat from week 1'));
    await tester.tap(find.text('Repeat from week 1'));
    await tester.pumpAndSettle();
    expect(fake.programVersion, 2);
    expect(fake.programCurrentWeekOverride, 1);
    expect(fake.programFinalWeekCompleted, isFalse);
  });

  testWidgets('Generate new program choice calls the Player program generator',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    _setTwoWeekProgram(fake, finalWeekCompleted: true);
    await _pumpProgram(tester, fake);

    await tester.ensureVisible(find.text('Generate a new program'));
    await tester.tap(find.text('Generate a new program'));
    await tester.pumpAndSettle();
    expect(fake.generateProgramRequests, 1);
    expect(fake.programFinalWeekCompleted, isFalse);
    expect(find.text('Generated program'), findsOneWidget);
  });

  group('Training style (#1339)', () {
    const TrainingStyleCopy copy = TrainingStyleCopy('en');

    testWidgets('a program day lists its stretches', (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..programDaysOverride = <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Push',
            'day_order': 1,
            'warmup_exercises': <dynamic>[],
            'exercises': <dynamic>[],
            'cardio': null,
            'stretches': <dynamic>[
              <String, dynamic>{'muscle': 'chest', 'seconds': 30, 'per_side': false},
              <String, dynamic>{'muscle': 'shoulders', 'seconds': 30, 'per_side': true},
            ],
          },
        ];
      await _pumpProgram(tester, fake);
      expect(find.text('Chest · Shoulders'), findsOneWidget);
      expect(find.byKey(const ValueKey<String>('program.hybrid')), findsNothing);
    });

    testWidgets('a Hybrid program says so, with its cardio days and stretches',
        (tester) async {
      Map<String, dynamic> day(int order, {required bool cardio}) =>
          <String, dynamic>{
            'day_name': 'Upper $order',
            'day_order': order,
            'warmup_exercises': <dynamic>[],
            'exercises': <dynamic>[],
            'cardio': cardio ? '10 min incline walk' : null,
            'stretches': <dynamic>[
              <String, dynamic>{'muscle': 'chest', 'seconds': 30, 'per_side': false},
            ],
          };
      final FakeMayosApi fake = _signedInFake()
        ..programTrainingStyle = 'hybrid'
        ..programDaysOverride = <Map<String, dynamic>>[
          day(1, cardio: true),
          day(2, cardio: false),
          day(3, cardio: true),
        ];
      await _pumpProgram(tester, fake);
      expect(find.byKey(const ValueKey<String>('program.hybrid')), findsOneWidget);
      expect(find.text('2 days a week'), findsOneWidget);
      expect(find.text('After each workout'), findsOneWidget);
    });

    testWidgets('a Gym program has no Hybrid label', (tester) async {
      await _pumpProgram(tester, _signedInFake());
      expect(find.byKey(const ValueKey<String>('program.hybrid')), findsNothing);
      expect(find.byKey(const ValueKey<String>('program.hybrid_summary')),
          findsNothing);
    });

    test('a saved copy keeps the style', () {
      final TrainingProgram program =
          TrainingProgram.fromJson(const <String, dynamic>{
        'program_name': 'P',
        'weekly_frequency': 3,
        'training_style': 'hybrid',
      });
      expect(TrainingProgram.fromJson(program.toJson()).trainingStyle, 'hybrid');
    });

    Future<FakeMayosApi> askForNewProgram(WidgetTester tester,
        {String? style, String goal = 'build_muscle'}) async {
      final FakeMayosApi fake = _signedInFake()
        ..currentGoal = goal
        ..offersTrainingStyle = true
        ..trainingStyle = style
        ..offerProgramDesignRegeneration = true;
      await _pumpProgram(tester, fake);
      await tester.tap(find.text('Regenerate program'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Regenerate program').last);
      await tester.pumpAndSettle();
      return fake;
    }

    for (final String choice in <String>['hybrid', 'gym']) {
      testWidgets('$choice is saved before the program is made',
          (tester) async {
        final FakeMayosApi fake = await askForNewProgram(tester);
        expect(find.text(copy.offerTitle), findsOneWidget);
        expect(fake.acceptProgramDesignOfferRequests, 0);
        await tester
            .tap(find.byKey(ValueKey<String>('training_style_offer.$choice')));
        await tester.pumpAndSettle();
        expect(fake.trainingStyle, choice);
        expect(fake.hybridCardioDays, choice == 'hybrid' ? 2 : null);
        expect(fake.acceptProgramDesignOfferRequests, 1);
      });
    }

    testWidgets('the question saves the chosen cardio days', (tester) async {
      final FakeMayosApi fake = await askForNewProgram(tester);
      expect(find.text(copy.cardioDays), findsOneWidget);
      await tester
          .tap(find.byKey(const ValueKey<String>('training_style.days.3')));
      await tester.pumpAndSettle();
      await tester
          .tap(find.byKey(const ValueKey<String>('training_style_offer.hybrid')));
      await tester.pumpAndSettle();
      expect(fake.profileUpdateBodies.last,
          <String, dynamic>{'training_style': 'hybrid', 'hybrid_cardio_days': 3});
    });

    testWidgets('a fat loss goal is not asked for cardio days', (tester) async {
      final FakeMayosApi fake =
          await askForNewProgram(tester, goal: 'lose_fat');
      expect(find.text(copy.offerBody(fatLoss: true)), findsOneWidget);
      expect(find.text(copy.cardioDays), findsNothing);
      await tester
          .tap(find.byKey(const ValueKey<String>('training_style_offer.hybrid')));
      await tester.pumpAndSettle();
      expect(fake.profileUpdateBodies.last,
          <String, dynamic>{'training_style': 'hybrid'});
    });

    testWidgets('closing the question changes nothing', (tester) async {
      final FakeMayosApi fake = await askForNewProgram(tester);
      await tester.tapAt(const Offset(5, 5));
      await tester.pumpAndSettle();
      expect(find.text(copy.offerTitle), findsNothing);
      expect(fake.profileUpdateBodies, isEmpty);
      expect(fake.acceptProgramDesignOfferRequests, 0);
    });

    testWidgets('a Player who chose is not asked again', (tester) async {
      final FakeMayosApi fake = await askForNewProgram(tester, style: 'gym');
      expect(find.text(copy.offerTitle), findsNothing);
      expect(fake.acceptProgramDesignOfferRequests, 1);
    });

    testWidgets('the next block asks too', (tester) async {
      final FakeMayosApi fake = _signedInFake()..offersTrainingStyle = true;
      _setTwoWeekProgram(fake, finalWeekCompleted: true);
      await _pumpProgram(tester, fake);
      await tester.ensureVisible(find.text('Generate a new program'));
      await tester.tap(find.text('Generate a new program'));
      await tester.pumpAndSettle();
      expect(fake.generateProgramRequests, 0);
      await tester
          .tap(find.byKey(const ValueKey<String>('training_style_offer.hybrid')));
      await tester.pumpAndSettle();
      expect(fake.trainingStyle, 'hybrid');
      expect(fake.generateProgramRequests, 1);
    });

    testWidgets('a style change is made without more questions',
        (tester) async {
      final FakeMayosApi fake = _signedInFake()
        ..offersTrainingStyle = true
        ..trainingStyle = 'hybrid'
        ..offerProgramDesignRegeneration = true
        ..regenerationOfferReason = 'training_style_hybrid';
      await _pumpProgram(tester, fake);
      expect(find.text(copy.changed('hybrid')), findsOneWidget);
      expect(find.text(copy.keepThisOne), findsOneWidget);
      await tester.tap(find.text(copy.newProgram));
      await tester.pumpAndSettle();
      expect(fake.acceptProgramDesignOfferRequests, 1);
    });
  });
}
