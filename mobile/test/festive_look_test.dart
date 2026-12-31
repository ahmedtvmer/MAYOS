import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/festive_look.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/festive_art.dart';
import 'package:mayos_mobile/src/core/ui/mayos_logo.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/dashboard/dashboard_tab.dart';
import 'package:mayos_mobile/src/features/player/dashboard/festive_greeting_card.dart';
import 'package:mayos_mobile/src/features/player/dashboard/home_question_store.dart';
import 'package:mayos_mobile/src/features/player/tour/feature_list.dart';
import 'package:mayos_mobile/src/features/player/tour/tab_guide_controller.dart';
import 'package:mayos_mobile/src/features/player/tour/tour_controller.dart';
import 'package:mayos_mobile/src/features/shared/install_prompt.dart';
import 'package:mayos_mobile/src/features/shared/splash_screen.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';
import 'support/fake_guides_seen_retry_store.dart';
import 'support/fake_whats_new_seen_retry_store.dart';

class _MemoryStore implements FestiveLookStore {
  _MemoryStore([Map<String, String>? values])
      : values = values ?? <String, String>{};

  final Map<String, String> values;

  @override
  String? read(String key) => values[key];

  @override
  void write(String key, String value) => values[key] = value;
}

class _BrokenStore implements FestiveLookStore {
  @override
  Future<String?> read(String key) async => throw StateError('no storage');

  @override
  Future<void> write(String key, String value) async =>
      throw StateError('no storage');
}

FestiveLookState _stateOf(FestiveLookController controller) {
  late FestiveLookState current;
  controller.addListener((FestiveLookState state) => current = state)();
  return current;
}

final DateTime _newYear = DateTime(2027, 1, 1, 9);
final DateTime _after = DateTime(2027, 1, 11, 9);

/// The snow is the only thing [FestiveSnowCap] stacks over the card.
final Finder _snowOnHome = find.byWidgetPredicate((Widget widget) =>
    widget is CustomPaint &&
    widget.painter.runtimeType.toString() == '_SnowCapPainter');

Future<void> _pumpHome(
  WidgetTester tester, {
  required DateTime now,
  FestiveLookStore? store,
  bool serverAllows = true,
  String language = 'en',
  ThemeMode theme = ThemeMode.dark,
  Size size = const Size(390, 844),
  double textScale = 1,
  String? lastWorkout,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);

  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'token-alice'
    ..currentUsername = 'alice'
    ..tokenValid = true
    ..profileExists = true
    ..recoveryEmail = 'alice@example.com'
    ..whatsNewSeenRelease = currentFeatureRelease
    ..displayLanguage = language
    ..festiveLook = serverAllows;
  if (lastWorkout != null) {
    fake.latestSessionBody = <String, dynamic>{
      'session_id': 'last-workout',
      'session_date': lastWorkout,
      'split_name': 'Push',
    };
  }
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        installPromptDelayProvider.overrideWithValue(Duration.zero),
        clockProvider.overrideWithValue(() => now),
        festiveLookStoreProvider.overrideWithValue(store ?? _MemoryStore()),
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore(theme)),
        systemDisplayLanguageProvider.overrideWithValue(language),
        guidesSeenRetryStoreProvider.overrideWithValue(FakeGuidesSeenRetryStore()),
        whatsNewSeenRetryStoreProvider
            .overrideWithValue(FakeWhatsNewSeenRetryStore()),
        draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
        workoutCacheStoreProvider
            .overrideWithValue(InMemoryWorkoutCacheStore()),
        activeWorkoutStoreProvider
            .overrideWithValue(InMemoryActiveWorkoutStore()),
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
  for (int i = 0;
      i < 60 &&
          (find.byKey(DashboardTab.listKey).evaluate().isEmpty ||
              // It has its own lights, and fades out over Home.
              find.byType(SplashScreen).evaluate().isNotEmpty);
      i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
  await tester.pump(const Duration(milliseconds: 300));
  expect(find.byType(SplashScreen), findsNothing);
  expect(find.byKey(DashboardTab.listKey), findsOneWidget);
}

Future<void> _pumpSplash(
  WidgetTester tester,
  FestiveSeason? season, {
  Size size = const Size(390, 844),
  double textScale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  tester.platformDispatcher.textScaleFactorTestValue = textScale;
  addTearDown(tester.view.reset);
  addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
  await tester.pumpWidget(MaterialApp(
    theme: MayosTheme.dark,
    home: SplashScreen(festiveSeason: season),
  ));
  await tester.pump();
}

void main() {
  setUp(() => debugFestiveLookEnabled = true);
  tearDown(() => debugFestiveLookEnabled = false);

  test('the season follows the local date', () {
    for (final (DateTime day, FestiveSeason? expected)
        in <(DateTime, FestiveSeason?)>[
      (DateTime(2026, 12, 25, 23, 59), null),
      (DateTime(2026, 12, 26), FestiveSeason.newYear),
      (DateTime(2026, 12, 31), FestiveSeason.newYear),
      (DateTime(2027, 1, 10, 23, 59), FestiveSeason.newYear),
      (DateTime(2027, 1, 11), null),
      (DateTime(2027, 12, 31), null),
    ]) {
      expect(festiveSeasonFor(day), expected, reason: '$day');
    }
  });

  group('off switch', () {
    test('a saved off answer counts until the server answers again', () {
      final _MemoryStore store =
          _MemoryStore(<String, String>{FestiveLookStore.offKey: '1'});
      final FestiveLookController controller = FestiveLookController(store);
      addTearDown(controller.dispose);
      expect(_stateOf(controller).ready, isTrue);
      expect(_stateOf(controller).allowed, isFalse);

      controller.setAllowed(true);
      expect(_stateOf(controller).allowed, isTrue);
      expect(store.values[FestiveLookStore.offKey], '0');
    });

    test('unreadable storage leaves the dates in charge', () async {
      final FestiveLookController controller =
          FestiveLookController(_BrokenStore());
      addTearDown(controller.dispose);
      expect(_stateOf(controller).ready, isFalse);
      await pumpEventQueue();
      expect(_stateOf(controller).ready, isTrue);
      expect(_stateOf(controller).allowed, isTrue);
      controller.setAllowed(false);
      await pumpEventQueue();
      expect(_stateOf(controller).allowed, isFalse);
    });

    test('an older server without the setting keeps the look on', () {
      const String store = 'https://play.example.test/mayos';
      expect(AppVersionPolicy.tryParse(0, store)!.festiveLook, isTrue);
      expect(
        AppVersionPolicy.tryParse(0, store, festiveLook: false)!.festiveLook,
        isFalse,
      );
    });

    testWidgets('the server turns the look off on Home', (tester) async {
      final _MemoryStore store = _MemoryStore();
      await _pumpHome(tester,
          now: _newYear, store: store, serverAllows: false);
      expect(find.byType(FestiveLights), findsNothing);
      expect(find.byKey(FestiveGreetingCard.cardKey), findsNothing);
      expect(store.values[FestiveLookStore.offKey], '1');
    });
  });

  group('Home', () {
    testWidgets('New Year: lights, hat, snow and a greeting that stays closed',
        (tester) async {
      final _MemoryStore store = _MemoryStore();
      await _pumpHome(tester, now: _newYear, store: store);
      expect(find.byType(FestiveLights), findsOneWidget);
      expect(find.byType(FestiveMarkOrnament), findsOneWidget);
      expect(find.text('Happy New Year from MAYOS'), findsOneWidget);
      expect(find.byType(FestiveBauble), findsOneWidget);
      expect(_snowOnHome, findsOneWidget);
      expect(find.textContaining('Christmas'), findsNothing);

      await tester.tap(find.byTooltip('Close'));
      await tester.pump();
      expect(find.byKey(FestiveGreetingCard.cardKey), findsNothing);
      expect(find.byType(FestiveLights), findsOneWidget);

      await _pumpHome(tester, now: DateTime(2027, 1, 10), store: store);
      expect(find.byKey(FestiveGreetingCard.cardKey), findsNothing);
    });

    testWidgets('the greeting changes after the first workout of 2027',
        (tester) async {
      const String waiting = 'Your first workout of 2027 is waiting 💪';
      const String going = 'Keep it going in 2027 💪';
      for (final (String? lastWorkout, String line) in <(String?, String)>[
        (null, waiting),
        ('2026-12-31', waiting),
        ('2027-01-01', going),
      ]) {
        await _pumpHome(tester,
            now: DateTime(2027, 1, 4, 9), lastWorkout: lastWorkout);
        expect(find.text(line), findsOneWidget, reason: '$lastWorkout');
      }
    });

    testWidgets('normal again from 11 January', (tester) async {
      await _pumpHome(tester, now: _after);
      expect(find.byType(FestiveLights), findsNothing);
      expect(find.byType(FestiveMarkOrnament), findsNothing);
      expect(_snowOnHome, findsNothing);
      expect(find.byKey(FestiveGreetingCard.cardKey), findsNothing);
    });

    testWidgets('the lights stay on Home when the Player opens another tab',
        (tester) async {
      await _pumpHome(tester, now: _newYear);
      await tester.tap(find.text('Program').last);
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.byType(FestiveLights), findsNothing);
      expect(find.byType(FestiveMarkOrnament), findsOneWidget);
    });

    testWidgets('no cheerful greeting while training is paused',
        (tester) async {
      await _pumpHome(tester, now: _newYear);
      expect(find.byKey(FestiveGreetingCard.cardKey), findsOneWidget);
      ProviderScope.containerOf(tester.element(find.byType(MayosApp)))
          .read(trainingPausedVisibleProvider.notifier)
          .state = true;
      await tester.pump();
      expect(find.byKey(FestiveGreetingCard.cardKey), findsNothing);
    });

    for (final String language in <String>['en', 'ar']) {
      for (final ThemeMode theme in <ThemeMode>[
        ThemeMode.light,
        ThemeMode.dark,
      ]) {
        testWidgets(
            'fits 360 dp with 1.3x text: '
            '$language ${theme.name}', (tester) async {
          await _pumpHome(tester,
              now: _newYear,
              language: language,
              theme: theme,
              size: const Size(360, 640),
              textScale: 1.3);
          expect(find.byKey(FestiveGreetingCard.cardKey), findsOneWidget);
          expect(tester.takeException(), isNull);
        });
      }
    }
  });

  group('opening screen', () {
    testWidgets('is unchanged without a season', (tester) async {
      await _pumpSplash(tester, null);
      expect(find.text('Progress, Engineered.'), findsOneWidget);
      expect(find.byType(FestiveSplashArt), findsNothing);
      expect(find.byType(FestiveLights), findsNothing);
      expect(find.byType(FestiveMarkOrnament), findsNothing);
    });

    testWidgets('New Year greets and keeps the logo centred', (tester) async {
      const Size size = Size(360, 640);
      await _pumpSplash(tester, FestiveSeason.newYear,
          size: size, textScale: 1.3);
      expect(find.text('Happy New Year'), findsOneWidget);
      expect(find.byType(FestiveSplashArt), findsOneWidget);
      expect(find.byType(FestiveLights), findsOneWidget);
      expect(find.byType(FestiveMarkOrnament), findsOneWidget);
      final Offset centre = tester.getCenter(find.byType(MayosBrandLockup));
      expect(centre.dx, closeTo(size.width / 2, 0.5));
      expect(centre.dy, closeTo(size.height / 2, 0.5));
      expect(tester.takeException(), isNull);
    });
  });
}
