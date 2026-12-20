import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/connectivity.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/exercise/exercise_detail_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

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

FakeMayosApi _signedInFake() {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-alice';
  fake.currentUsername = 'alice';
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = 'alice@example.com';
  return fake;
}

Future<void> _pumpDetail(
  WidgetTester tester,
  FakeMayosApi fake,
  String exerciseId, {
  ThemeMode mode = ThemeMode.light,
  int? dayOrder = 1,
  bool showProgram = true,
  String initialTab = 'overview',
  bool showHistory = true,
  ExerciseDetailOffer offer = ExerciseDetailOffer.none,
  Size size = const Size(1080, 2400),
  String languageCode = 'en',
  Stream<bool> connectivityEvents = const Stream<bool>.empty(),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        browserConnectivityEventsProvider.overrideWithValue(connectivityEvents),
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore(mode)),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
        chatCacheStoreProvider.overrideWithValue(InMemoryChatCacheStore()),
        apiClientProvider.overrideWith((ref) {
          final ApiClient client = ApiClient(
            tokens: ref.watch(tokenStoreProvider),
            baseUrl: 'http://test.local',
            adapter: fake.adapter,
            retryDelay: (_) async {},
          );
          client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
          return client;
        }),
      ],
      child: MaterialApp(
        theme: MayosTheme.light,
        darkTheme: MayosTheme.dark,
        themeMode: mode,
        locale: Locale(languageCode),
        supportedLocales: const <Locale>[Locale('en'), Locale('ar')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        home: ExerciseDetailScreen(
          exerciseId: exerciseId,
          options: ExerciseDetailOptions(
            dayOrder: dayOrder,
            showProgram: showProgram,
            initialTab: initialTab,
            showHistory: showHistory,
            offer: offer,
          ),
        ),
      ),
    ),
  );
  await _pumpUntilFound(
      tester, find.text(languageCode == 'ar' ? 'نظرة عامة' : 'Overview'));
}

Future<void> _pumpApp(WidgetTester tester, FakeMayosApi fake) async {
  tester.view.physicalSize = const Size(1080, 2400);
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

void main() {
  for (final String recovery in <String>['browser reconnect', 'app resume']) {
    testWidgets('visible exercise detail refetches after $recovery',
        (WidgetTester tester) async {
      const String path = '/workouts/exercises/bench_press';
      const String offline =
          "You're offline. We'll retry when you're back online.";
      final FakeMayosApi fake = _signedInFake()..failOffline('GET', path);
      final StreamController<bool> events = StreamController<bool>.broadcast();
      addTearDown(events.close);
      await _pumpDetail(tester, fake, 'bench_press',
          showProgram: false,
          showHistory: false,
          connectivityEvents: events.stream);
      await _pumpUntilFound(tester, find.text(offline));
      expect(find.text(offline), findsOneWidget);
      final int failedReads = fake.adapter.requests
          .where((request) => request.path == path)
          .length;
      expect(failedReads, 4);

      // Browser online/offline and app resume enter through real platform
      // seams. The Android banner flag remains false throughout this test.
      events.add(false);
      await tester.pump();
      fake.offlineRequests.clear();
      if (recovery == 'browser reconnect') {
        events.add(true);
      } else {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      }
      await _pumpUntilFound(tester, find.text('Bench Press'));

      expect(find.text('Bench Press'), findsOneWidget);
      expect(find.text(offline), findsNothing);
      expect(fake.adapter.requests.where((request) => request.path == path),
          hasLength(failedReads + 1));
      await tester.pump(const Duration(seconds: 1));
      expect(fake.adapter.requests.where((request) => request.path == path),
          hasLength(failedReads + 1));
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('a second reconnect waits for the current refresh then refetches',
      (WidgetTester tester) async {
    const String path = '/workouts/exercises/bench_press';
    final FakeMayosApi fake = _signedInFake();
    final StreamController<bool> events = StreamController<bool>.broadcast();
    addTearDown(events.close);
    await _pumpDetail(tester, fake, 'bench_press',
        showProgram: false,
        showHistory: false,
        connectivityEvents: events.stream);
    final int initialReads = fake.adapter.requests
        .where((request) => request.path == path)
        .length;
    final Completer<void> release = Completer<void>();
    fake.adapter.beforeRespond = (request) async {
      if (request.path == path) await release.future;
    };

    events.add(false);
    await tester.pump();
    events.add(true);
    for (int frame = 0; frame < 10; frame++) {
      await tester.pump(const Duration(milliseconds: 10));
    }
    expect(fake.adapter.requests.where((request) => request.path == path),
        hasLength(initialReads + 1));
    events.add(false);
    await tester.pump();
    events.add(true);
    await tester.pump();
    await tester.pump();
    expect(fake.adapter.requests.where((request) => request.path == path),
        hasLength(initialReads + 1));

    release.complete();
    await _pumpUntilFound(tester, find.text('Bench Press'));
    expect(fake.adapter.requests.where((request) => request.path == path),
        hasLength(initialReads + 2));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('covered exercise detail does not refetch on reconnect',
      (WidgetTester tester) async {
    const String path = '/workouts/exercises/bench_press';
    final FakeMayosApi fake = _signedInFake();
    final StreamController<bool> events = StreamController<bool>.broadcast();
    addTearDown(events.close);
    await _pumpDetail(tester, fake, 'bench_press',
        showProgram: false,
        showHistory: false,
        connectivityEvents: events.stream);
    final NavigatorState navigator = Navigator.of(
        tester.element(find.byType(ExerciseDetailScreen)));
    unawaited(navigator.push<void>(MaterialPageRoute<void>(
      builder: (_) => const Scaffold(body: Text('Another screen')),
    )));
    await tester.pumpAndSettle();
    final int reads = fake.adapter.requests
        .where((request) => request.path == path)
        .length;
    events.add(false);
    await tester.pump();
    events.add(true);
    await tester.pump();
    await tester.pump();
    expect(fake.adapter.requests.where((request) => request.path == path),
        hasLength(reads));
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('coach detail omits account prescription and history',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(
      tester,
      fake,
      'bench_press',
      initialTab: 'history',
      showProgram: false,
      showHistory: false,
    );
    expect(find.text('Overview'), findsOneWidget);
    expect(find.text('Technique'), findsOneWidget);
    expect(find.text('History'), findsNothing);
    expect(find.text('Sets'), findsNothing);
    expect(find.text('Reps'), findsNothing);
    expect(find.text('RIR'), findsNothing);
  });

  testWidgets(
      'Arabic exercise tabs and prescription labels preserve exercise names',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press', languageCode: 'ar');
    expect(find.text('نظرة عامة'), findsOneWidget);
    expect(find.text('الأسلوب'), findsOneWidget);
    expect(find.text('السجل'), findsOneWidget);
    expect(find.text('Bench Press'), findsOneWidget);
    expect(find.text('الصدر'), findsOneWidget);
    expect(find.text('الحركة الأساسية'), findsOneWidget);
    expect(find.text('التقريب الأفقي للكتف'), findsOneWidget);
    expect(find.text('الحركات الثانوية'), findsOneWidget);
    expect(find.text('ثني الكتف'), findsOneWidget);
    expect(find.text('RIR ≥ 2'), findsOneWidget);
    expect(Directionality.of(tester.element(find.text('نظرة عامة'))),
        TextDirection.rtl);
  });

  testWidgets('exercise detail renders Equipment category and Load type in English',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'machine_row', dayOrder: null);

    expect(find.text('Equipment category'), findsOneWidget);
    expect(find.text('Machine'), findsOneWidget);
    expect(find.text('Load type'), findsOneWidget);
    expect(find.text('Pin-loaded'), findsOneWidget);
  });

  testWidgets('exercise detail localizes Equipment category and Load type in Arabic',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(
      tester,
      fake,
      'machine_row',
      dayOrder: null,
      languageCode: 'ar',
    );

    expect(find.text('فئة المعدات'), findsOneWidget);
    expect(find.text('أجهزة'), findsOneWidget);
    expect(find.text('نوع التحميل'), findsOneWidget);
    expect(find.text('محمل بدبوس الأوزان'), findsOneWidget);
  });

  testWidgets('Program exercise opens detail with prescription stats',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpApp(tester, fake);

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Day 1: Upper 1'));
    await tester.tap(find.text('Bench Press'));
    await _pumpUntilFound(tester, find.text('RIR ≥ 2'));

    // Serif name, prescription trio, and muscle/equipment chips from the catalog.
    expect(find.text('Bench Press'), findsOneWidget);
    expect(find.text('3 × 5–8'), findsOneWidget);
    expect(find.text('RIR ≥ 2'), findsOneWidget);
    expect(find.text('180s'), findsOneWidget);
    // Title-cased catalog strings.
    expect(find.text('Chest'), findsWidgets);
    expect(find.text('Barbell'), findsWidgets);
    // Category and body part collapse into one row when equal.
    expect(find.text('Body part'), findsNothing);
  });

  testWidgets('Program tab detail shows Alternatives; Swap opens the Substitute flow (#803)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpApp(tester, fake);

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Day 1: Upper 1'));
    await tester.tap(find.text('Bench Press'));
    await _pumpUntilFound(tester, find.text('Alternatives'));

    await tester.tap(find.text('Alternatives'));
    await tester.pumpAndSettle();
    // The same list the swap picker suggests, with muscle and equipment.
    expect(find.text('Incline DB Press'), findsOneWidget);
    expect(find.text('Upper Chest · Dumbbell'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey<String>('exercise.detail.swap')));
    // The existing Substitute picker opens over the Program tab.
    await _pumpUntilFound(tester, find.text('Suggested substitutes'));
    await tester.pumpAndSettle();
    expect(find.byType(ExerciseDetailScreen), findsNothing);
  });

  testWidgets('an alternative opens the same exercise screen, read-only', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpApp(tester, fake);

    await tester.tap(find.text('Program'));
    await _pumpUntilFound(tester, find.text('Day 1: Upper 1'));
    await tester.tap(find.text('Bench Press'));
    await _pumpUntilFound(tester, find.text('Alternatives'));
    await tester.tap(find.text('Alternatives'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(
        const ValueKey<String>('exercise.alternative.incline_db_press')));
    await tester.pumpAndSettle();

    final Iterable<ExerciseDetailScreen> screens =
        tester.widgetList<ExerciseDetailScreen>(find.byType(ExerciseDetailScreen,
            skipOffstage: false));
    expect(screens.last.exerciseId, 'incline_db_press');
    expect(screens.last.offer, ExerciseDetailOffer.none);
    expect(find.text('Alternatives'), findsNothing);
  });

  testWidgets('an exercise outside the program shows library alternatives (#1093)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'overhead_press',
        showProgram: false,
        offer: ExerciseDetailOffer.swap,
        initialTab: 'alternatives');
    expect(find.text('Machine Shoulder Press'), findsOneWidget);
    expect(find.text('Front Delts · Leverage Machine'), findsOneWidget);
  });

  testWidgets('the Alternatives tab is absent without a swap offer', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press');
    expect(find.text('Overview'), findsOneWidget);
    expect(find.text('Alternatives'), findsNothing);
    expect(find.byKey(const ValueKey<String>('exercise.detail.use')), findsNothing);
  });

  testWidgets('the Alternatives tab and Use button read in Arabic', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press',
        offer: ExerciseDetailOffer.swap,
        initialTab: 'alternatives',
        languageCode: 'ar');
    expect(find.text('البدائل'), findsOneWidget);
    expect(find.text('تبديل هذا التمرين'), findsOneWidget);
  });

  test('options round-trip through the shared route query', () {
    const ExerciseDetailOptions options = ExerciseDetailOptions(
      dayOrder: 2,
      showProgram: false,
      showHistory: false,
      initialTab: 'history',
      offer: ExerciseDetailOffer.use,
    );
    final ExerciseDetailOptions parsed =
        ExerciseDetailOptions.fromQuery(options.toQuery());
    expect(parsed.dayOrder, 2);
    expect(parsed.showProgram, isFalse);
    expect(parsed.showHistory, isFalse);
    expect(parsed.initialTab, 'history');
    expect(parsed.offer, ExerciseDetailOffer.use);
    expect(const ExerciseDetailOptions().toQuery(), isEmpty);
  });

  testWidgets('detail without a day keeps the Progress-tab prescription',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(
      tester,
      fake,
      'bench_press',
      dayOrder: null,
      initialTab: 'history',
    );

    expect(find.text('3 × 5–8'), findsOneWidget);
    expect(find.text('RIR ≥ 2'), findsOneWidget);
    expect(find.text('180s'), findsOneWidget);
  });

  testWidgets('technique tab renders instructions with an empty state fallback',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press');
    await tester.tap(find.text('Technique'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('Lie on a flat bench'), findsOneWidget);
  });

  testWidgets('technique tab shows an honest empty state without instructions',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'machine_row', dayOrder: null);
    await tester.tap(find.text('Technique'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(
      find.text('Instructions aren\'t available for this exercise yet.'),
      findsOneWidget,
    );
  });

  testWidgets('history tab shows real points', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press');
    await tester.tap(find.text('History'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('100 kg × 5'), findsOneWidget);
  });

  testWidgets('band zero-load history is labeled Band', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    fake.dashboardExerciseHistories['band_pull_apart'] =
        <String, dynamic>{
      'history': <Map<String, dynamic>>[
        <String, dynamic>{
          'date': '2026-09-20',
          'weight_kg': 0.0,
          'reps': 12,
          'rpe': 8.0,
          'e1rm': 0.0,
        },
      ],
      'caption': 'Latest Recorded: **0.0 kg × 12 reps @ RIR 2** (e1RM: 0.0 kg)',
      'records': <dynamic>[],
    };
    await _pumpDetail(
      tester,
      fake,
      'band_pull_apart',
      dayOrder: null,
      initialTab: 'history',
    );
    await _pumpUntilFound(tester, find.textContaining('Band × 12'));

    expect(find.textContaining('Band × 12'), findsOneWidget);
    expect(find.textContaining('0.0 kg'), findsNothing);
    expect(find.textContaining('e1RM'), findsNothing);
  });

  testWidgets('history tab shows an honest empty state', (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'overhead_press', dayOrder: null);
    await tester.tap(find.text('History'));
    await tester.pump(const Duration(milliseconds: 200));
    expect(
      find.text(
          'No history for this exercise yet. Log a workout to see it here.'),
      findsOneWidget,
    );
  });

  testWidgets(
      'catalog media: the GIF through /media, capped at 180dp, credited (#53)',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press');
    await tester.pump(const Duration(milliseconds: 300));

    // The relative catalog path resolved through mediaUrlFor: the GIF first
    // (the still-picture Image only exists inside its failure fallback).
    final Image image = tester.widget<Image>(find.byType(Image).first);
    final ImageProvider provider = image.image is ResizeImage
        ? (image.image as ResizeImage).imageProvider
        : image.image;
    expect(provider, isA<NetworkImage>());
    expect(
      (provider as NetworkImage).url,
      'http://10.0.2.2:8000/media/videos/bench_press.gif',
    );

    // Never larger than Gym visual's native size, and always credited.
    final Size box = tester.getSize(find.byType(Image).first);
    expect(box.width, lessThanOrEqualTo(180));
    expect(box.height, lessThanOrEqualTo(180));
    expect(find.text('© Gym visual — gymvisual.com'), findsOneWidget);
    // The hero's own header still renders underneath.
    expect(find.text('Bench Press'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('exercise detail renders in both themes without overflow',
      (tester) async {
    for (final ThemeMode mode in <ThemeMode>[ThemeMode.light, ThemeMode.dark]) {
      final FakeMayosApi fake = _signedInFake();
      await _pumpDetail(tester, fake, 'bench_press', mode: mode);

      tester.platformDispatcher.textScaleFactorTestValue = 2.0;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await tester.pump(const Duration(milliseconds: 200));
      expect(tester.takeException(), isNull);

      final Brightness brightness = Theme.of(
        tester.element(find.text('Bench Press')),
      ).brightness;
      expect(brightness,
          mode == ThemeMode.dark ? Brightness.dark : Brightness.light);
    }
  });

  testWidgets('exercise detail has no overflow at 360x640 and text scale 2.0',
      (tester) async {
    final FakeMayosApi fake = _signedInFake();
    await _pumpDetail(tester, fake, 'bench_press', size: const Size(360, 640));
    tester.platformDispatcher.textScaleFactorTestValue = 2.0;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    await tester.pump(const Duration(milliseconds: 200));
    expect(tester.takeException(), isNull);
  });
}
