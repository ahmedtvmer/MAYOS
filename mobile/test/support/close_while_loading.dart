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
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'fake_mayos_api.dart';

/// Holds matching HTTP requests until [gate] completes, signalling
/// [requestStarted] as soon as the first matching request arrives.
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

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (shouldHold(options)) {
      if (!requestStarted.isCompleted) {
        requestStarted.complete();
      }
      await gate.future;
    }
    return inner.fetch(options, requestStream, cancelFuture);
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
  await tokens.save(fake.issuedToken!);
  final InMemoryChatCacheStore chatCache = InMemoryChatCacheStore();
  final InMemoryWorkoutCacheStore workoutCache = InMemoryWorkoutCacheStore();

  final ProviderContainer container = ProviderContainer(
    overrides: <Override>[
      tokenStoreProvider.overrideWithValue(tokens),
      apiClientProvider.overrideWith((ref) {
        return ApiClient(
          tokens: ref.watch(tokenStoreProvider),
          baseUrl: 'http://test.local',
          adapter: gatedAdapter,
          retryDelay: (_) async {},
        );
      }),
      systemDisplayLanguageProvider.overrideWithValue('en'),
      chatCacheStoreProvider.overrideWithValue(chatCache),
      workoutCacheStoreProvider.overrideWithValue(workoutCache),
      activeWorkoutStoreProvider.overrideWithValue(InMemoryActiveWorkoutStore()),
      draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
      baselineCacheStoreProvider.overrideWithValue(InMemoryBaselineCacheStore()),
      deviceTimezoneProvider
          .overrideWithValue(Future<String>.value('America/New_York')),
      deviceTimezoneOrNullProvider
          .overrideWithValue(Future<String?>.value('America/New_York')),
      ...extraOverrides,
    ],
  );
  addTearDown(container.dispose);

  // Establish a real authenticated session before mounting the screen so
  // screens that read `authControllerProvider` have a valid accountId.
  await container.read(authControllerProvider.notifier).initialize();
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

  for (int i = 0; i < 40 && !gatedAdapter.requestStarted.isCompleted; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
  expect(
    gatedAdapter.requestStarted.isCompleted,
    isTrue,
    reason: 'Expected $T to start a request to $holdPath before closing.',
  );

  // Remove the screen while the held request is still in flight.
  showScreen.value = false;
  await tester.pump();
  expect(find.byType(T), findsNothing);

  if (onClose != null) {
    await onClose(tester, container);
  }

  // Complete the held request and let every async continuation finish.
  gate.complete();
  await tester.pump();
  for (int i = 0; i < 10; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }

  expect(tester.takeException(), isNull);

  return CloseWhileLoadingResult(
    container: container,
    fake: fake,
    chatCache: chatCache,
    workoutCache: workoutCache,
    accountId: accountId,
  );
}
