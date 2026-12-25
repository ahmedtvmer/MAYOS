import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/connection_failures.dart';
import 'package:mayos_mobile/src/core/connectivity.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/recovery_email_reminder_store.dart';
import 'package:mayos_mobile/src/core/rest_alerts.dart';
import 'package:mayos_mobile/src/core/rest_length.dart';
import 'package:mayos_mobile/src/core/saved_player_data.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'fake_google_auth.dart';
import 'fake_mayos_api.dart';

/// Pumps fake time in a bounded loop until [future] settles, yielding brief
/// real-time slices via `tester.runAsync` between pumps so real asynchronous
/// work (platform channels, storage, isolates) can complete. Gives up only
/// after both [maxPumps] fake pumps and [maxRealTime] of real time have been
/// used.
///
/// Must not be called from inside `tester.runAsync`.
Future<T> pumpUntilDone<T>(
  WidgetTester tester,
  Future<T> future, {
  required String label,
  int maxPumps = 60,
  Duration step = const Duration(milliseconds: 50),
  Duration realDelay = const Duration(milliseconds: 10),
  Duration maxRealTime = const Duration(seconds: 5),
}) async {
  bool done = false;
  T? value;
  Object? error;
  StackTrace? stackTrace;
  unawaited(future.then<void>(
    (T result) {
      value = result;
      done = true;
    },
    onError: (Object err, StackTrace st) {
      error = err;
      stackTrace = st;
      done = true;
    },
  ));
  await pumpUntilCondition(
    tester,
    () => done,
    label: label,
    maxPumps: maxPumps,
    step: step,
    realDelay: realDelay,
    maxRealTime: maxRealTime,
  );
  if (error != null) {
    Error.throwWithStackTrace(error!, stackTrace!);
  }
  return value as T;
}

/// Pumps fake time in a bounded loop until [condition] becomes true, yielding
/// brief real-time slices via `tester.runAsync` between pumps so real
/// asynchronous work can finish.
///
/// Advances fake time by [step] at most [maxPumps] times so long real-time
/// waits do not trip unrelated fake-clock timeouts, then pumps with zero fake
/// delta while waiting for [maxRealTime] to elapse. Gives up only when both
/// [maxPumps] fake pumps and [maxRealTime] of real time have been used (so a
/// slow machine still runs all [maxPumps] fake pumps). Must not be called from
/// inside `tester.runAsync`.
Future<void> pumpUntilCondition(
  WidgetTester tester,
  bool Function() condition, {
  required String label,
  int maxPumps = 60,
  Duration step = const Duration(milliseconds: 50),
  Duration realDelay = const Duration(milliseconds: 10),
  Duration maxRealTime = const Duration(seconds: 5),
}) async {
  if (condition()) {
    return;
  }
  final Stopwatch realTime = Stopwatch()..start();
  int fakePumps = 0;
  while (true) {
    if (fakePumps < maxPumps) {
      await tester.pump(step);
      fakePumps++;
    } else {
      await tester.pump();
    }
    if (condition()) {
      return;
    }
    if (fakePumps >= maxPumps && realTime.elapsed >= maxRealTime) {
      break;
    }
    if (realTime.elapsed < maxRealTime) {
      await tester.runAsync(() => Future<void>.delayed(realDelay));
      if (condition()) {
        return;
      }
    }
  }
  fail(
    'Timed out after ${fakePumps * step.inMilliseconds}ms fake time '
    '(${realTime.elapsedMilliseconds}ms real time) waiting for $label.',
  );
}

/// Holds matching HTTP requests until [gate] completes, signalling
/// [requestStarted] when the first matching request arrives and
/// [requestCompleted] once its response has been returned.
class GatedHttpClientAdapter implements HttpClientAdapter {
  GatedHttpClientAdapter(
    this.inner, {
    required this.gate,
    required this.shouldHold,
  });

  final HttpClientAdapter inner;
  final Completer<void> gate;
  final bool Function(RequestOptions options) shouldHold;
  final Completer<void> requestStarted = Completer<void>();
  final Completer<void> requestCompleted = Completer<void>();

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    final bool held = shouldHold(options);
    if (held) {
      if (!requestStarted.isCompleted) {
        requestStarted.complete();
      }
      await gate.future;
    }
    try {
      return await inner.fetch(options, requestStream, cancelFuture);
    } finally {
      if (held && !requestCompleted.isCompleted) {
        requestCompleted.complete();
      }
    }
  }

  @override
  void close({bool force = false}) => inner.close(force: force);
}

/// Artifacts returned by [pumpAndCloseWhileLoading] so callers can assert
/// post-dispose side effects (such as persisted history or cleared providers).
class CloseWhileLoadingResult {
  const CloseWhileLoadingResult({
    required this.container,
    required this.fake,
    required this.chatCache,
    required this.workoutCache,
    required this.accountId,
  });

  final ProviderContainer container;
  final FakeMayosApi fake;
  final InMemoryChatCacheStore chatCache;
  final InMemoryWorkoutCacheStore workoutCache;
  final String accountId;
}

/// Pumps [screen] with a signed-in player session while holding [holdPath]
/// open, removes [screen] once the request is in flight, completes the request,
/// pumps the continuations, and expects no uncaught exception.
Future<CloseWhileLoadingResult> pumpAndCloseWhileLoading<T extends Widget>(
  WidgetTester tester, {
  required T screen,
  required String holdPath,
  void Function(FakeMayosApi fake)? configureApi,
  Future<void> Function(WidgetTester tester, ProviderContainer container)?
      beforeClose,
  Future<void> Function(WidgetTester tester, ProviderContainer container)?
      onClose,
  List<Override> extraOverrides = const <Override>[],
}) async {
  final FakeMayosApi fake = FakeMayosApi()
    ..issuedToken = 'close-while-loading-token'
    ..tokenValid = true
    ..profileExists = true
    ..currentUsername = 'close-player';
  configureApi?.call(fake);

  final Completer<void> gate = Completer<void>();
  final GatedHttpClientAdapter gatedAdapter = GatedHttpClientAdapter(
    fake.adapter,
    gate: gate,
    shouldHold: (RequestOptions options) => options.uri.path == holdPath,
  );

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await pumpUntilDone<void>(
    tester,
    tokens.save(fake.issuedToken!),
    label: 'saving test auth token',
  );
  final InMemoryChatCacheStore chatCache = InMemoryChatCacheStore();
  final InMemoryWorkoutCacheStore workoutCache = InMemoryWorkoutCacheStore();

  final ProviderContainer container = ProviderContainer(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      savedPlayerDataStoreProvider.overrideWith((ref) {
        final SavedPlayerDataStore store = SavedPlayerDataStore(
          browser: ref.watch(browserKeyValueStoreProvider),
        );
        ref.onDispose(store.dispose);
        return store;
      }),
      googleAuthGatewayProvider.overrideWithValue(FakeGoogleAuthGateway()),
      apiClientProvider.overrideWith((ref) {
        return ApiClient(
          tokens: ref.watch(tokenStoreProvider),
          baseUrl: 'http://test.local',
          adapter: gatedAdapter,
          retryDelay: (_) async {},
        );
      }),
      systemDisplayLanguageProvider.overrideWithValue('en'),
      displayLanguageStoreProvider
          .overrideWithValue(InMemoryDisplayLanguageStore()),
      browserConnectivityEventsProvider
          .overrideWithValue(const Stream<bool>.empty()),
      chatCacheStoreProvider.overrideWithValue(chatCache),
      workoutCacheStoreProvider.overrideWithValue(workoutCache),
      activeWorkoutStoreProvider
          .overrideWithValue(InMemoryActiveWorkoutStore()),
      draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
      baselineCacheStoreProvider
          .overrideWithValue(InMemoryBaselineCacheStore()),
      restLengthStoreProvider.overrideWithValue(InMemoryRestLengthStore()),
      restAlertsProvider.overrideWithValue(const NoopRestAlerts()),
      connectionFailureStoreProvider
          .overrideWithValue(MemoryConnectionFailureStore()),
      recoveryEmailReminderStoreProvider
          .overrideWithValue(InMemoryRecoveryEmailReminderStore()),
      deviceTimezoneProvider
          .overrideWithValue(Future<String>.value('America/New_York')),
      deviceTimezoneOrNullProvider
          .overrideWithValue(Future<String?>.value('America/New_York')),
      ...extraOverrides,
    ],
  );
  addTearDown(container.dispose);

  // Establish a real authenticated session via bounded pumps so FakeAsync
  // timers inside AuthController.initialize() always advance.
  await pumpUntilDone<bool>(
    tester,
    container.read(authControllerProvider.notifier).initialize(),
    label: 'AuthController.initialize()',
  );
  final String accountId =
      container.read(authControllerProvider).session!.account.accountId;

  final ValueNotifier<bool> showScreen = ValueNotifier<bool>(true);
  addTearDown(showScreen.dispose);

  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        home: Scaffold(
          body: ValueListenableBuilder<bool>(
            valueListenable: showScreen,
            builder: (BuildContext context, bool show, Widget? child) =>
                show ? screen : const SizedBox.shrink(),
          ),
        ),
      ),
    ),
  );
  await tester.pump();

  if (beforeClose != null) {
    await beforeClose(tester, container);
  }

  await pumpUntilCondition(
    tester,
    () => gatedAdapter.requestStarted.isCompleted,
    label: '$T starting request to $holdPath',
  );

  // Remove the screen while the held request is still in flight.
  showScreen.value = false;
  await tester.pump();
  expect(find.byType(T), findsNothing);

  if (onClose != null) {
    await onClose(tester, container);
  }

  // Complete the held request and pump until the response and continuations settle.
  gate.complete();
  await pumpUntilCondition(
    tester,
    () => gatedAdapter.requestCompleted.isCompleted,
    label: 'completing held request to $holdPath',
  );
  for (int i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 10)),
    );
  }
  // Draft sync runs for as long as the app does, not the screen: it checks again
  // every minute. Pause it the way the app does in the background.
  if (container.exists(draftSyncServiceProvider)) {
    container.read(draftSyncServiceProvider).pauseForeground();
  }
  // Loads the screen left behind may still hold a time limit (`.timeout`) of a
  // few seconds. Let those run out; a timer that never stops still fails the
  // test, because the test framework allows no pending timers.
  await tester.pump(const Duration(seconds: 30));
  await tester.pump();

  expect(tester.takeException(), isNull);

  return CloseWhileLoadingResult(
    container: container,
    fake: fake,
    chatCache: chatCache,
    workoutCache: workoutCache,
    accountId: accountId,
  );
}
