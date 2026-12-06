import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_bottom_navigation.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/exercise/exercise_detail_screen.dart';
import 'package:mayos_mobile/src/features/player/progress/progress_tab.dart';
import 'package:mayos_mobile/src/features/player/progress/progress_chart.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

String _todayIso() {
  final DateTime now = DateTime.now();
  return '${now.year.toString().padLeft(4, '0')}-'
      '${now.month.toString().padLeft(2, '0')}-'
      '${now.day.toString().padLeft(2, '0')}';
}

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

/// Five real-shaped Bench Press sessions, oldest first.
List<Map<String, dynamic>> _benchPoints() => <Map<String, dynamic>>[
      <String, dynamic>{
        'date': '2026-06-03',
        'weight_kg': 95.0,
        'reps': 5,
        'rpe': 8.0,
        'e1rm': 110.0,
      },
      <String, dynamic>{
        'date': '2026-06-10',
        'weight_kg': 97.5,
        'reps': 5,
        'rpe': 8.0,
        'e1rm': 112.9,
      },
      <String, dynamic>{
        'date': '2026-06-17',
        'weight_kg': 100.0,
        'reps': 5,
        'rpe': 8.0,
        'e1rm': 115.6,
      },
      <String, dynamic>{
        'date': '2026-06-24',
        'weight_kg': 102.5,
        'reps': 3,
        'rpe': 9.0,
        'e1rm': 116.8,
      },
      <String, dynamic>{
        'date': '2026-07-01',
        'weight_kg': 105.0,
        'reps': 3,
        'rpe': 9.0,
        'e1rm': 119.7,
      },
    ];

FakeMayosApi _signedInFake({int points = 5}) {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  fake.dashboardExerciseHistories = <String, Map<String, dynamic>>{
    'bench_press': <String, dynamic>{
      'history': _benchPoints().take(points).toList(growable: false),
      'caption': null,
      'records': <dynamic>[],
    },
    'overhead_press': <String, dynamic>{
      'history': <Map<String, dynamic>>[
        <String, dynamic>{
          'date': '2026-06-05',
          'weight_kg': 40.0,
          'reps': 8,
          'rpe': 8.0,
          'e1rm': 50.0,
        },
      ],
      'caption': null,
      'records': <dynamic>[],
    },
  };
  return fake;
}

Override _apiOverride(FakeMayosApi fake, InMemoryTokenStore tokens) {
  return apiClientProvider.overrideWith((ref) {
    final ApiClient client = ApiClient(
      tokens: tokens,
      baseUrl: 'http://test.local',
      adapter: fake.adapter,
      retryDelay: (_) async {},
    );
    client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
    return client;
  });
}

Future<void> _pumpProgress(
  WidgetTester tester,
  FakeMayosApi fake, {
  ThemeMode mode = ThemeMode.light,
  Size size = const Size(1080, 2400),
  double textScale = 1.0,
  String languageCode = 'en',
  Finder? ready,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        _apiOverride(fake, tokens),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
      ],
      child: MaterialApp(
        theme: MayosTheme.light,
        darkTheme: MayosTheme.dark,
        themeMode: mode,
        locale: Locale(languageCode),
        supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: const Scaffold(body: ProgressTab()),
      ),
    ),
  );
  await _pumpUntilFound(
      tester,
      ready ?? find.text(languageCode == 'ar'
          ? 'الحد الأقصى التقديري لتكرار واحد'
          : 'Estimated 1RM'));
}

Future<void> _pumpApp(WidgetTester tester, FakeMayosApi fake) async {
  tester.view.physicalSize = const Size(412, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore()),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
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
  await _pumpUntilFound(tester, find.text('Home'));
}

Future<void> _openProgressTab(WidgetTester tester) async {
  await tester.tap(find.descendant(
    of: find.byType(MayosBottomNavigation),
    matching: find.text('Progress'),
  ));
  await _pumpUntilFound(tester, find.text('Estimated 1RM'));
}

void main() {
  testWidgets('weight Progress chart shows dated points and target reference',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..weightHistoryPoints = <Map<String, dynamic>>[
        <String, dynamic>{'date': '2026-09-01', 'weight_kg': 81.0},
        <String, dynamic>{'date': '2026-09-15', 'weight_kg': 82.5},
      ]
      ..targetWeightKg = 80.0;
    await _pumpProgress(tester, fake);
    await tester.tap(find.text('Body weight'));
    await _pumpUntilFound(tester, find.byKey(const Key('progress.weight_chart')));

    final ProgressLineChart chart = tester.widget<ProgressLineChart>(
      find.byKey(const Key('progress.weight_chart')),
    );
    expect(chart.points.map((ProgressChartPoint point) => point.date),
        <String>['2026-09-01', '2026-09-15']);
    expect(chart.points.map((ProgressChartPoint point) => point.value),
        <double>[81, 82.5]);
    expect(chart.referenceValue, 80.0);
    expect(find.text('Target weight · 80 kg'), findsOneWidget);
    expect(chart.semanticsSummary, contains('Target weight: 80 kg'));
  });

  testWidgets('empty weight history explains how to start', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);
    await tester.tap(find.text('Body weight'));
    await _pumpUntilFound(tester, find.byKey(const Key('progress.add_weight')));

    expect(
      find.text('Log your weight to start tracking changes over time.'),
      findsOneWidget,
    );
    expect(find.byKey(const Key('progress.add_weight')), findsOneWidget);
    expect(find.byKey(const Key('progress.weight_chart')), findsNothing);
  });

  testWidgets('Arabic weight target isolates its Western value and unit',
      (tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..weightHistoryPoints = <Map<String, dynamic>>[
        <String, dynamic>{'date': '2026-09-01', 'weight_kg': 81.0},
        <String, dynamic>{'date': '2026-09-15', 'weight_kg': 82.5},
      ]
      ..targetWeightKg = 80.0;
    await _pumpProgress(tester, fake, languageCode: 'ar');
    await tester.tap(find.text('وزن الجسم'));
    await _pumpUntilFound(tester, find.byKey(const Key('progress.weight_chart')));

    final String isolateStart = String.fromCharCode(0x2066);
    final String isolateEnd = String.fromCharCode(0x2069);
    final String expectedValue = '${isolateStart}80 kg$isolateEnd';
    final Text target = tester.widget<Text>(
      find.byKey(const Key('progress.weight_target')),
    );
    final ProgressLineChart chart = tester.widget<ProgressLineChart>(
      find.byKey(const Key('progress.weight_chart')),
    );

    expect(target.data, contains(expectedValue));
    expect(chart.semanticsSummary, contains(expectedValue));
  });

  testWidgets('Progress weight entry uses the shared weight endpoint',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);
    await tester.tap(find.text('Body weight'));
    await _pumpUntilFound(tester, find.byKey(const Key('progress.add_weight')));
    await tester.tap(find.byKey(const Key('progress.add_weight')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('progress.weight_entry_field')));
    await tester.enterText(
        find.byKey(const Key('progress.weight_entry_field')), '82.5');
    await tester.tap(find.byKey(const Key('progress.weight_entry_submit')));
    await _pumpUntilFound(
        tester, find.text('Weight logged for ${_todayIso()}.'));

    expect(fake.weightEntryRequests, 1);
    expect(fake.lastLoggedWeightKg, 82.5);
    expect(fake.weightHistoryPoints, hasLength(1));
  });

  testWidgets('Arabic Progress shows localized labels and Western chart digits',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake, languageCode: 'ar');
    expect(find.text('محطات التقدم'), findsOneWidget);
    expect(find.text('القوة'), findsOneWidget);
    expect(find.text('مجموعات محسوبة لكل عضلة'), findsOneWidget);
    expect(find.text('الحد الأقصى التقديري لتكرار واحد'), findsOneWidget);
    expect(find.text('٣'), findsNothing);
    expect(Directionality.of(tester.element(find.text('القوة'))),
        TextDirection.rtl);

    await tester.tap(find.text('مجموعات محسوبة لكل عضلة'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('مجموعات محسوبة لكل عضلة'), findsNWidgets(2));
    expect(
      find.text('تُحسب مجموعة التدريب بقيمة 1 للعضلة الأساسية و0.5 لكل عضلة مساعدة.'),
      findsOneWidget,
    );
    expect(find.textContaining('إجمالي الوزن المرفوع'), findsNothing);
  });

  testWidgets('strength maps real history into the chart, rows, and units',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);

    expect(find.text('Estimated 1RM'), findsOneWidget);
    expect(find.textContaining('Bench Press · kg'), findsOneWidget);
    expect(find.byKey(const Key('progress.chart')), findsOneWidget);
    // Recent-session rows carry the real values and dates (not the reference's).
    expect(find.textContaining('95 kg × 5 @ RIR 2'), findsOneWidget);
    expect(find.textContaining('Jun 3'), findsOneWidget);
    expect(find.textContaining('105 kg × 3 @ RIR 1'), findsOneWidget);
    expect(find.textContaining('e1RM 110'), findsOneWidget);
  });

  testWidgets('Progress lists Checkpoints newest first',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..checkpointReviewRows = <Map<String, dynamic>>[
        for (final int checkpoint in <int>[25, 10])
          <String, dynamic>{
            'checkpoint': checkpoint,
            'period_start': '2026-01-01',
            'period_end': '2026-09-30',
            'rating': <Map<String, dynamic>>[
              <String, dynamic>{'part': 'Consistency', 'label': 'Strong'},
            ],
            'opened': false,
          },
      ];
    await _pumpProgress(tester, fake);

    final Finder newest =
        find.byKey(const ValueKey<String>('progress.checkpoint.25'));
    final Finder older =
        find.byKey(const ValueKey<String>('progress.checkpoint.10'));
    expect(newest, findsOneWidget);
    expect(older, findsOneWidget);
    expect(tester.getTopLeft(newest).dy, lessThan(tester.getTopLeft(older).dy));
  });

  testWidgets('tapping a chart point shows that session\'s real values',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);

    // Tapping the chart centre selects the middle (third of five) session.
    await tester.tap(find.byKey(const Key('progress.chart')));
    await tester.pump(const Duration(milliseconds: 400));

    final Finder callout = find.byKey(const Key('progress.callout'));
    expect(callout, findsOneWidget);
    expect(
      find.descendant(
          of: callout, matching: find.textContaining('100 kg × 5 reps')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: callout, matching: find.textContaining('Jun 17')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: callout, matching: find.textContaining('e1RM 115.6')),
      findsOneWidget,
    );
  });

  testWidgets('the details box shows the latest session and a tap never moves the page',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);

    final Finder callout = find.byKey(const Key('progress.callout'));
    expect(
      find.descendant(
          of: callout, matching: find.textContaining('105 kg × 3 reps')),
      findsOneWidget,
    );
    final Finder recent = find.text('Recent sessions');
    final double recentBefore = tester.getTopLeft(recent).dy;

    await tester.tap(find.byKey(const Key('progress.chart')));
    await tester.pump(const Duration(milliseconds: 400));

    expect(
      find.descendant(
          of: callout, matching: find.textContaining('100 kg × 5 reps')),
      findsOneWidget,
    );
    expect(tester.getTopLeft(recent).dy, recentBefore);
  });

  testWidgets('zero-load body-weight history uses BW without e1RM',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake()
      ..loggedExercises = <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'push_up',
          'name': 'Push-Up',
          'equipment': 'body weight',
        },
      ]
      ..dashboardExerciseHistories = <String, Map<String, dynamic>>{
        'push_up': <String, dynamic>{
          'equipment': 'body weight',
          'history': <Map<String, dynamic>>[
            <String, dynamic>{
              'date': '2026-06-10',
              'weight_kg': 0.0,
              'reps': 10,
              'rpe': 8.0,
              'e1rm': 0.0,
            },
            <String, dynamic>{
              'date': '2026-06-17',
              'weight_kg': 0.0,
              'reps': 12,
              'rpe': 8.0,
              'e1rm': 0.0,
            },
          ],
          'caption': 'Latest Recorded: **0.0 kg × 12 reps**',
          'records': <dynamic>[],
        },
      };
    await _pumpProgress(tester, fake);

    await tester.tap(find.byKey(const Key('progress.chart')));
    await tester.pump(const Duration(milliseconds: 400));

    final Finder callout = find.byKey(const Key('progress.callout'));
    expect(
      find.descendant(of: callout, matching: find.textContaining('BW ×')),
      findsOneWidget,
    );
    expect(find.textContaining('0 kg × 12'), findsNothing);
    expect(find.textContaining('e1RM'), findsNothing);
  });

  testWidgets('selecting another logged exercise reloads its history',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);

    await tester.tap(find.byType(DropdownButton<String>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Overhead Press').last);
    await tester.pumpAndSettle();

    expect(
      fake.adapter.requests
          .any((request) => request.path.contains('overhead_press/history')),
      isTrue,
    );
    expect(find.textContaining('40 kg × 8 @'), findsOneWidget);
  });

  testWidgets('volume period switching requests days=7, 28, and 90',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);

    await tester.tap(find.text('Volume'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(fake.volumeDaysRequests, contains(7));
    expect(find.textContaining('Last 7 days'), findsOneWidget);

    await tester.tap(find.text('28 days'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(fake.volumeDaysRequests, contains(28));
    expect(find.textContaining('Last 28 days'), findsOneWidget);

    await tester.tap(find.text('90 days'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(fake.volumeDaysRequests, contains(90));
    expect(find.textContaining('Last 90 days'), findsOneWidget);
  });

  testWidgets('volume shows weighted sets per muscle with numbers',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(tester, fake);
    await tester.tap(find.text('Volume'));
    await tester.pump(const Duration(milliseconds: 200));

    expect(find.text('Weighted sets'), findsOneWidget);
    expect(find.text('Chest'), findsOneWidget);
    expect(find.text('12.5'), findsOneWidget);
    expect(find.textContaining('weighted sets'), findsWidgets);
  });

  testWidgets('a single session shows one marker and a trend explanation',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake(points: 1);
    await _pumpProgress(tester, fake);

    expect(find.byKey(const Key('progress.chart')), findsOneWidget);
    expect(find.textContaining('at least two sessions'), findsOneWidget);
    // The one session is already shown in the details box.
    expect(
      find.descendant(
          of: find.byKey(const Key('progress.callout')),
          matching: find.textContaining('95 kg × 5 reps')),
      findsOneWidget,
    );
  });

  testWidgets('no history shows an honest empty state with a Program action',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.loggedExercises = <Map<String, dynamic>>[];
    await _pumpProgress(tester, fake);

    expect(find.text('No training history yet'), findsOneWidget);
    expect(find.text('Go to Program'), findsOneWidget);
    expect(find.byKey(const Key('progress.chart')), findsNothing);
  });

  testWidgets('no volume in the period shows a period-specific message',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.volumeEmpty = true;
    await _pumpProgress(tester, fake);
    await tester.tap(find.text('Volume'));
    await tester.pump(const Duration(milliseconds: 200));

    expect(find.text('No weighted sets logged in the last 7 days.'),
        findsOneWidget);
  });

  for (final String languageCode in <String>['en', 'ar']) {
    testWidgets('offline first load shows retry guidance ($languageCode)',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _signedInFake();
      fake.loggedExercisesFails = true;
      final String message = languageCode == 'ar'
          ? 'أنت غير متصل بالإنترنت. سنعيد المحاولة عند عودة الاتصال.'
          : "You're offline. We'll retry when you're back online.";
      await _pumpProgress(
        tester,
        fake,
        languageCode: languageCode,
        ready: find.text(message),
      );

      expect(find.text(message), findsOneWidget);
      expect(
        find.text(languageCode == 'ar' ? 'إعادة المحاولة' : 'Retry'),
        findsOneWidget,
      );
    });
  }

  testWidgets('View exercise opens the exercise detail History tab',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpApp(tester, fake);
    await _openProgressTab(tester);

    await tester.tap(find.text('View exercise'));
    await _pumpUntilFound(tester, find.text('History'));

    expect(find.byType(ExerciseDetailScreen), findsOneWidget);
    expect(find.text('History'), findsOneWidget);
    // The History tab is active and renders the same real ledger rows.
    expect(find.textContaining('95 kg × 5 @ RIR 2'), findsWidgets);
  });

  testWidgets('bottom navigation exposes the five Player destinations',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpApp(tester, fake);

    final MayosBottomNavigation nav = tester
        .widget<MayosBottomNavigation>(find.byType(MayosBottomNavigation));
    expect(nav.items.map((MayosNavItem item) => item.label),
        <String>['Home', 'Program', 'AI Assistant', 'Nutrition', 'Progress']);
  });

  testWidgets('progress has no overflow at 360x640 and text scale 2.0',
      (WidgetTester tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpProgress(
      tester,
      fake,
      size: const Size(360, 640),
      textScale: 2.0,
    );
    await tester.pump(const Duration(milliseconds: 400));
    expect(tester.takeException(), isNull);

    await tester.ensureVisible(find.text('Volume'));
    await tester.tap(find.text('Volume'));
    await tester.pump(const Duration(milliseconds: 400));
    expect(tester.takeException(), isNull);
  });

  testWidgets('progress chart renders in both themes',
      (WidgetTester tester) async {
    for (final ThemeMode mode in <ThemeMode>[
      ThemeMode.light,
      ThemeMode.dark,
    ]) {
      final FakeMayosApi fake = _signedInFake();
      await _pumpProgress(tester, fake, mode: mode);
      await tester.pump(const Duration(milliseconds: 400));

      expect(tester.takeException(), isNull);
      final Finder chart = find.byKey(const Key('progress.chart'));
      expect(chart, findsOneWidget);
      final Brightness brightness = Theme.of(tester.element(chart)).brightness;
      expect(brightness,
          mode == ThemeMode.dark ? Brightness.dark : Brightness.light);
    }
  });
}
