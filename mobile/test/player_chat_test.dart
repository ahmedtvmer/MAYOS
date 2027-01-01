import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart' show MaxLengthEnforcement;
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/account_data_eraser.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';
import 'package:mayos_mobile/src/core/chat_message_limit.dart';
import 'package:mayos_mobile/src/core/display_language/catalog.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/connectivity_message.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/workout_start_notice_store.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/sse.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/ui/mayos_markdown.dart';
import 'package:mayos_mobile/src/core/ui/selection_safe_child_delegate.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/auth/auth_repository.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

/// Pumps finite frames until [finder] matches, then a few more so transitions
/// settle without relying on `pumpAndSettle` (indeterminate spinners never settle).
Future<void> _pumpUntilFound(WidgetTester tester, Finder finder,
    {int attempts = 60}) async {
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

Override _apiOverride(FakeMayosApi fake) =>
    apiClientProvider.overrideWith((ref) {
      final ApiClient client = ApiClient(
        tokens: ref.watch(tokenStoreProvider),
        baseUrl: 'http://test.local',
        adapter: fake.adapter,
        retryDelay: (_) async {},
      );
      client.onUnauthorized = ref.watch(unauthorizedEventsProvider).signal;
      return client;
    });

FakeMayosApi _fakePlayer(String username) {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-$username';
  fake.currentUsername = username;
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = '$username@example.com';
  return fake;
}

Map<String, dynamic> _lifterAllowance({
  required String status,
  required int resourceUsed,
  int remaining = 2,
  String resetAt = '2026-10-18T00:00:00+00:00',
}) =>
    <String, dynamic>{
      'mode': 'launch',
      'status': status,
      'request_limit': 5,
      'requests_used': 3 - remaining,
      'requests_remaining': remaining,
      'resource_limit': 100,
      'resource_used': resourceUsed,
      'reset_at': resetAt,
    };

Future<void> _pumpChat(
  WidgetTester tester,
  FakeMayosApi fake, {
  required InMemoryChatCacheStore store,
  InMemoryWorkoutCacheStore? workoutCache,
  ActiveWorkoutStore? activeWorkout,
  DraftStore? drafts,
  BaselineCacheStore? baselineCache,
  Key? scopeKey,
  ThemeMode? themeMode,
  Size? size,
  String languageCode = 'en',
}) async {
  fake.displayLanguage = languageCode;
  await _pumpHome(tester, fake,
      chatCache: store,
      workoutCache: workoutCache,
      activeWorkout: activeWorkout,
      drafts: drafts,
      baselineCache: baselineCache,
      scopeKey: scopeKey,
      themeMode: themeMode,
      size: size,
      languageCode: languageCode);
  await tester
      .tap(find.byIcon(Icons.chat_bubble_outline).first);
  await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
}

/// Pumps the app to the player home screen.
Future<void> _pumpHome(
  WidgetTester tester,
  FakeMayosApi fake, {
  InMemoryChatCacheStore? chatCache,
  InMemoryWorkoutCacheStore? workoutCache,
  ActiveWorkoutStore? activeWorkout,
  DraftStore? drafts,
  BaselineCacheStore? baselineCache,
  Key? scopeKey,
  ThemeMode? themeMode,
  Size? size,
  String languageCode = 'en',
}) async {
  tester.view.physicalSize = size ?? const Size(1080, 2400);
  tester.view.devicePixelRatio = size == null ? 2.0 : 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save(fake.issuedToken!);
  await tester.pumpWidget(
    ProviderScope(
      key: scopeKey,
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        themeModeStoreProvider
            .overrideWithValue(InMemoryThemeModeStore(themeMode)),
        _apiOverride(fake),
        chatCacheStoreProvider
            .overrideWithValue(chatCache ?? InMemoryChatCacheStore()),
        workoutCacheStoreProvider
            .overrideWithValue(workoutCache ?? InMemoryWorkoutCacheStore()),
        if (activeWorkout != null)
          activeWorkoutStoreProvider.overrideWithValue(activeWorkout),
        if (drafts != null) draftStoreProvider.overrideWithValue(drafts),
        if (baselineCache != null)
          baselineCacheStoreProvider.overrideWithValue(baselineCache),
        deviceTimezoneProvider
            .overrideWithValue(Future<String>.value('America/New_York')),
        deviceTimezoneOrNullProvider
            .overrideWithValue(Future<String?>.value('America/New_York')),
      ],
      child: const MayosApp(),
    ),
  );
  await _pumpUntilFound(
      tester, find.text(languageCode == 'ar' ? 'الرئيسية' : 'Home'));
}

Future<void> _acceptDisclosure(WidgetTester tester) async {
  await tester.ensureVisible(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump();
  await tester.tap(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
}

TextField _composer(WidgetTester tester) =>
    tester.widget<TextField>(find.byKey(const Key('chat_composer')));

/// Forty question-and-reply pairs: far taller than the chat on screen.
void _addLongHistory(FakeMayosApi fake) {
  for (int i = 0; i < 40; i++) {
    final String minute = i.toString().padLeft(2, '0');
    fake.chatHistory
      ..add(<String, dynamic>{
        'id': 'long-q-$i',
        'role': 'user',
        'content': 'Long history question $i',
        'created_at': '2026-10-02T10:$minute:00Z',
      })
      ..add(<String, dynamic>{
        'id': 'long-a-$i',
        'role': 'assistant',
        'content': 'Long history reply $i',
        'created_at': '2026-10-02T10:$minute:30Z',
      });
  }
}

Finder _chatMarkdown(String source) => find.byWidgetPredicate(
      (Widget widget) => widget is MayosMarkdown && widget.source == source,
    );

Finder _renderedMarkdownText(String text) =>
    find.textContaining(text, findRichText: true);

Future<void> _openSettings(WidgetTester tester) async {
  await tester.tap(find.byIcon(Icons.settings_outlined));
  await _pumpUntilFound(tester, find.text('Appearance'));
}

void main() {
  testWidgets('leaving chat while its history loads uses no disposed screen (#894)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice')..chatConsent = true;
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    final Completer<void> release = Completer<void>();
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path == '/chat/history') await release.future;
    };
    // A resume refetches the visible chat; its history request is held.
    // Step through Android's real transitions: chat listens to lifecycle.
    for (final AppLifecycleState state in <AppLifecycleState>[
      AppLifecycleState.inactive,
      AppLifecycleState.hidden,
      AppLifecycleState.paused,
      AppLifecycleState.hidden,
      AppLifecycleState.inactive,
      AppLifecycleState.resumed,
    ]) {
      tester.binding.handleAppLifecycleStateChanged(state);
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('chat_composer')), findsNothing);

    release.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  test('chat message limit and localized counter copy match the service', () {
    expect(chatMessageMaxChars, 400);
    const MayosCopy english = MayosCopy('en');
    const MayosCopy arabic = MayosCopy('ar');
    expect(english.chatCharactersLeft(80), '80 characters left');
    expect(english.chatCharactersLeft(1), '1 character left');
    expect(
      arabic.chatCharactersLeft(80),
      'المتبقي: \u{2066}80\u{2069} حرفًا',
    );
    expect(arabic.chatCharactersLeft(1), 'المتبقي: حرف واحد');
    expect(arabic.chatCharactersLeft(2), 'المتبقي: حرفان');
    expect(arabic.chatCharactersLeft(3), 'المتبقي: \u{2066}3\u{2069} أحرف');
    expect(
      arabic.chatCharactersLeft(11),
      'المتبقي: \u{2066}11\u{2069} حرفًا',
    );
  });

  test('chat input formatter counts Unicode code points', () {
    const ChatMessageCodePointLengthFormatter formatter =
        ChatMessageCodePointLengthFormatter();
    const String combiningCharacter = 'e\u0301';
    final TextEditingValue bounded = formatter.formatEditUpdate(
      TextEditingValue.empty,
      TextEditingValue(
        text: combiningCharacter * 201,
        selection: TextSelection.collapsed(
          offset: (combiningCharacter * 201).length,
        ),
      ),
    );

    expect(bounded.text.runes.length, 400);
    expect(bounded.text, combiningCharacter * 200);
  });

  testWidgets('chat composer localizes its counter and caps input at 400',
      (tester) async {
    for (final String languageCode in <String>['en', 'ar']) {
      final FakeMayosApi fake = _fakePlayer('alice');
      await _pumpChat(
        tester,
        fake,
        store: InMemoryChatCacheStore(),
        scopeKey: UniqueKey(),
        languageCode: languageCode,
      );
      await _acceptDisclosure(tester);

      expect(_composer(tester).maxLength, chatMessageMaxChars);
      expect(
        _composer(tester).maxLengthEnforcement,
        MaxLengthEnforcement.enforced,
      );
      expect(_composer(tester).decoration!.counterText, '');
      final String character = languageCode == 'ar' ? 'ا' : 'a';
      final Finder composer = find.byKey(const Key('chat_composer'));

      await tester.enterText(composer, character * 319);
      await tester.pump();
      expect(
        find.text(MayosCopy('en').chatCharactersLeft(81)),
        findsNothing,
      );
      expect(
        find.text(MayosCopy('ar').chatCharactersLeft(81)),
        findsNothing,
      );

      await tester.enterText(composer, character * 320);
      await tester.pump();
      expect(
        find.text(const MayosCopy('en').chatCharactersLeft(80)),
        languageCode == 'en' ? findsOneWidget : findsNothing,
      );
      expect(
        find.text(const MayosCopy('ar').chatCharactersLeft(80)),
        languageCode == 'ar' ? findsOneWidget : findsNothing,
      );

      // Simulates a paste above the boundary; the formatter clips it before
      // the send action can pass it to the API.
      await tester.enterText(composer, character * 401);
      await tester.pump();
      expect(_composer(tester).controller!.text.runes.length, 400);
      expect(
        find.text(const MayosCopy('en').chatCharactersLeft(0)),
        languageCode == 'en' ? findsOneWidget : findsNothing,
      );
      expect(
        find.text(const MayosCopy('ar').chatCharactersLeft(0)),
        languageCode == 'ar' ? findsOneWidget : findsNothing,
      );

      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
      final Map<String, dynamic> sent = fake.chatHistory
          .singleWhere(
              (Map<String, dynamic> message) => message['role'] == 'user');
      expect((sent['content'] as String).runes.length, 400);
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('SseDecoder', () {
    test('splits whole frames and survives chunk boundaries', () {
      final SseDecoder decoder = SseDecoder();
      expect(decoder.addChunk('data: {"token": "Ke'), isEmpty);
      final List<SseEvent> first =
          decoder.addChunk('ep "}\n\ndata: {"token": "x"}\n');
      expect(first.length, 1);
      expect(first.single.event, 'message');
      expect(first.single.data, '{"token": "Keep "}');
      final List<SseEvent> second =
          decoder.addChunk('\nevent: error\ndata: {"detail": "nope"}\n\n');
      expect(second.length, 2);
      expect(second.first.data, '{"token": "x"}');
      expect(second.last.event, 'error');
      expect(second.last.data, '{"detail": "nope"}');
    });

    test('ignores comment lines and events without data', () {
      final SseDecoder decoder = SseDecoder();
      expect(decoder.addChunk(': keep-alive\n\n').isEmpty, true);
    });

    test('holds a trailing carriage return across a chunk boundary', () {
      final SseDecoder decoder = SseDecoder();
      // A frame's terminating CRLF+CRLF is split between two chunks; the pair
      // split at the boundary must not become a false blank line.
      // Frame A: `...a"}\r\n\r\n`, delivered as `...a"}\r` + `\n\r\n...`.
      expect(decoder.addChunk('data: {"token": "a"}\r').isEmpty, true);
      final List<SseEvent> events =
          decoder.addChunk('\n\r\ndata: {"token": "b"}\r\n\r\n');
      expect(events.length, 2);
      expect(events.first.data, '{"token": "a"}');
      expect(events.last.data, '{"token": "b"}');
    });

    test('close() returns a final frame without a trailing blank line', () {
      final SseDecoder decoder = SseDecoder();
      expect(decoder.addChunk('data: {"done": true}').isEmpty, true);
      final List<SseEvent> events = decoder.close();
      expect(events.length, 1);
      expect(events.single.data, '{"done": true}');
    });
  });

  test('streaming UTF-8 reassembles a multibyte char split across chunks',
      () async {
    // The euro sign (U+20AC) is 3 bytes; split it mid-sequence across chunks.
    final List<int> bytes = utf8.encode('data: {"token": "€"}\n\n');
    final int firstLen = bytes.indexOf(0xE2) + 1;
    final ApiClient client = ApiClient(
      tokens: InMemoryTokenStore(),
      baseUrl: 'http://test.local',
      adapter: _ChunkedBytesAdapter(<List<int>>[
        bytes.sublist(0, firstLen),
        bytes.sublist(firstLen),
      ]),
    );
    final List<ChatStreamEvent> events =
        await client.streamChatMessage('x').toList();
    expect(events.length, 1);
    expect((events.single as ChatToken).token, '€');
  });

  testWidgets('Arabic chat chrome preserves assistant text from the API',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice');
    fake.chatHistory.add(<String, dynamic>{
      'id': 'server-reply-1',
      'role': 'assistant',
      'content': 'Server supplied coaching text.',
      'created_at': '2026-10-02T10:00:00Z',
    });
    await _pumpChat(tester, fake,
        store: InMemoryChatCacheStore(), languageCode: 'ar');
    expect(find.byTooltip('مسح سجل المحادثة'), findsOneWidget);
    expect(find.text('قبل أن تبدأ'), findsOneWidget);
    expect(
      find.text(
        const MayosCopy('ar').hostedChatDisclosure,
      ),
      findsOneWidget,
    );
    expect(_chatMarkdown('Server supplied coaching text.'), findsOneWidget);
    expect(
      Directionality.of(tester.element(find.byTooltip('مسح سجل المحادثة'))),
      TextDirection.rtl,
    );
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets('a long chat opens at its latest message ($language) (#1049)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('alice');
      _addLongHistory(fake);
      await _pumpChat(tester, fake,
          store: InMemoryChatCacheStore(), languageCode: language);
      await tester.pump(const Duration(milliseconds: 100));

      final Rect view = tester.getRect(find.byKey(const Key('chat_scroll')));
      final Finder last = _chatMarkdown('Long history reply 39');
      expect(last, findsOneWidget);
      expect(tester.getRect(last).bottom, lessThanOrEqualTo(view.bottom + 1));
      expect(tester.getRect(last).top, greaterThanOrEqualTo(view.top));
      expect(_chatMarkdown('Long history reply 0'), findsNothing);
    });
  }

  testWidgets('selected chat text does not keep a message alive off screen (MAYOS-APP-7)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice');
    _addLongHistory(fake);
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    await tester.pump(const Duration(milliseconds: 100));
    final SliverList messages = tester.widget<SliverList>(find
        .descendant(
            of: find.byKey(const Key('chat_scroll')),
            matching: find.byType(SliverList))
        .first);
    expect(messages.delegate, isA<SelectionSafeChildBuilderDelegate>());
  });

  testWidgets('scrolling up during a streamed reply keeps the reading spot (#1049)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice');
    _addLongHistory(fake);
    await _pumpChat(tester, fake,
        store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    // The chat's own list: the first Scrollable under it (reply markdown can
    // hold scrollables of its own).
    final ScrollPosition position = tester
        .state<ScrollableState>(find
            .descendant(
                of: find.byKey(const Key('chat_scroll')),
                matching: find.byType(Scrollable))
            .first)
        .position;
    // The chat opens at the latest message, so the disclosure at the top of
    // the history is scrolled to before it is accepted.
    position.jumpTo(0);
    await tester.pump();
    await _acceptDisclosure(tester);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'Cue my bench?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await tester.pump(const Duration(milliseconds: 50));
    await tester.pump();
    await tester.pump();
    // Sending follows the conversation to its end.
    expect(position.pixels, closeTo(position.maxScrollExtent, 1));

    await tester.drag(
        find.byKey(const Key('chat_scroll')), const Offset(0, 400));
    await tester.pumpAndSettle(const Duration(milliseconds: 50));
    final double reading = position.pixels;
    expect(reading, lessThan(position.maxScrollExtent - 100));

    await tester.pump(const Duration(milliseconds: 120));
    await tester.pump(const Duration(milliseconds: 120));
    await tester.pump(const Duration(milliseconds: 120));
    await tester.pump();
    expect(position.pixels, closeTo(reading, 1));
  });

  testWidgets('chat displays the transient tool status then clears it at reply start',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('tool-status-player');
    fake.chatStatuses = <String>['Checking your profile…'];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    await _acceptDisclosure(tester);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'What do you know about me?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await tester.pump(const Duration(milliseconds: 150));
    expect(find.text('Checking your profile…'), findsOneWidget);
    expect(find.text('MAYOS is replying…'), findsNothing);

    await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
    expect(find.byKey(const Key('chat_tool_status')), findsNothing);
  });

  testWidgets('leaving chat during a streamed reply clears the Tour gate safely',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('stream-exit-player')
      ..chatReplyChunks = <String>['A long reply', ' that is still streaming.'];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    await _acceptDisclosure(tester);
    final ProviderContainer container =
        ProviderScope.containerOf(tester.element(find.byType(MayosApp)));

    await tester.enterText(find.byKey(const Key('chat_composer')), 'Explain');
    await tester.tap(find.byKey(const Key('chat_send')));
    await tester.pump();
    expect(container.read(playerChatStreamingProvider), isTrue);
    await tester.tap(find.byTooltip('Back'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(container.read(playerChatStreamingProvider), isFalse);
  });

  testWidgets('preferred name captured in chat appears in Settings',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice');
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    await _acceptDisclosure(tester);

    await tester.enterText(
      find.byKey(const Key('chat_composer')),
      'my name is Noura',
    );
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _chatMarkdown('Nice to meet you, Noura.'));
    expect(fake.preferredName, 'Noura');

    await tester.tap(find.byTooltip('Back'));
    await _pumpUntilFound(tester, find.byIcon(Icons.settings_outlined));
    await _openSettings(tester);
    final Finder personalization =
        find.byKey(const Key('personalization_entry'));
    await _pumpUntilFound(tester, personalization);
    await tester.tap(personalization);
    final Finder preferredName =
        find.byKey(const Key('preferred_name_field'));
    await _pumpUntilFound(tester, preferredName);

    expect(
      tester.widget<TextField>(preferredName).controller!.text,
      'Noura',
    );
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('disclosure gates the composer and persists per account',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final FakeMayosApi alice = _fakePlayer('alice');
    await _pumpChat(tester, alice, store: store, scopeKey: UniqueKey());

    expect(find.byKey(const Key('chat_disclosure')), findsOneWidget);
    expect(_composer(tester).enabled, isFalse);

    await _acceptDisclosure(tester);
    expect(find.byKey(const Key('chat_disclosure')), findsNothing);
    expect(_composer(tester).enabled, isTrue);
    expect(alice.chatConsent, isTrue);

    // A fresh device (empty local store) for the same account skips the dialog
    // because consent is saved on the server.
    await tester.pumpWidget(const SizedBox());
    await _pumpChat(
      tester,
      alice,
      store: InMemoryChatCacheStore(),
      scopeKey: UniqueKey(),
    );
    expect(find.byKey(const Key('chat_disclosure')), findsNothing);
    expect(_composer(tester).enabled, isTrue);

    // A different account on the same device sees it again.
    final FakeMayosApi bob = _fakePlayer('bob');
    await tester.pumpWidget(const SizedBox());
    await _pumpChat(tester, bob, store: store, scopeKey: UniqueKey());
    expect(find.byKey(const Key('chat_disclosure')), findsOneWidget);
    expect(_composer(tester).enabled, isFalse);
  });

  for (final ({String label, int used, String status, bool warning}) item in
      <({String label, int used, String status, bool warning})>[
    (label: 'below 80 percent has no warning', used: 79, status: 'available', warning: false),
    (label: 'exactly 80 percent shows a warning', used: 80, status: 'warning', warning: true),
    (label: 'above 80 percent shows a warning', used: 81, status: 'warning', warning: true),
  ]) {
    testWidgets('Lifter resource threshold: ${item.label}', (tester) async {
      for (final String language in <String>['en', 'ar']) {
        final FakeMayosApi fake = _fakePlayer('allowance-$language-${item.used}');
        fake.lifterAiAllowance = _lifterAllowance(
          status: item.status,
          resourceUsed: item.used,
        );
        await _pumpChat(
          tester,
          fake,
          store: InMemoryChatCacheStore(),
          scopeKey: UniqueKey(),
          languageCode: language,
        );

        expect(find.byKey(const Key('chat_allowance_summary')), findsOneWidget);
        if (item.warning) {
          expect(find.byKey(const Key('chat_allowance_warning')), findsOneWidget);
          expect(find.textContaining('2'), findsWidgets);
          expect(find.textContaining('2026-10-18'), findsWidgets);
        } else {
          expect(find.byKey(const Key('chat_allowance_warning')), findsNothing);
          expect(find.byKey(const Key('chat_allowance_cutoff')), findsNothing);
        }
        await tester.pumpWidget(const SizedBox());
      }
    });
  }

  testWidgets('resource cutoff state stays visible in English and Arabic',
      (tester) async {
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _fakePlayer('allowance-cutoff-$language');
      fake.lifterAiAllowance = _lifterAllowance(
        status: 'resource_cutoff',
        resourceUsed: 100,
      );
      await _pumpChat(
        tester,
        fake,
        store: InMemoryChatCacheStore(),
        scopeKey: UniqueKey(),
        languageCode: language,
      );

      expect(find.byKey(const Key('chat_allowance_cutoff')), findsOneWidget);
      expect(find.textContaining('2'), findsWidgets);
      expect(find.textContaining('2026-10-18'), findsWidgets);
      if (language == 'ar') {
        expect(find.textContaining('حد موارد'), findsWidgets);
        expect(find.textContaining('المتبقي من الطلبات'), findsWidgets);
      }
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('pre-stream resource cutoff errors show remaining and reset in both languages',
      (tester) async {
    for (final String language in <String>['en', 'ar']) {
      final FakeMayosApi fake = _fakePlayer('resource-refusal-$language');
      fake.chatRefusal = <String, dynamic>{
        'detail': 'The daily Lifter resource limit has been reached. '
            '3 requests remain. The allowance resets at 2026-10-18 00:00 UTC.',
        'message_code': 'ai_allowance.resource_cutoff.v1',
        'message_params': <String, dynamic>{
          'remaining_requests': 3,
          'reset_at': '2026-10-18T00:00:00+00:00',
        },
        'message_fallback': 'The daily Lifter resource limit has been reached. '
            '3 requests remain. The allowance resets at 2026-10-18 00:00 UTC.',
      };
      await _pumpChat(
        tester,
        fake,
        store: InMemoryChatCacheStore(),
        scopeKey: UniqueKey(),
        languageCode: language,
      );
      await _acceptDisclosure(tester);
      await tester.enterText(
        find.byKey(const Key('chat_composer')),
        'Help me train.',
      );
      await tester.tap(find.byKey(const Key('chat_send')));

      if (language == 'en') {
        await _pumpUntilFound(tester, find.textContaining('3 requests remain'));
        expect(find.textContaining('daily Lifter resource limit has been reached'), findsOneWidget);
      } else {
        await _pumpUntilFound(tester, find.textContaining('المتبقي من الطلبات'));
        expect(find.textContaining('وصلت إلى حد موارد المساعد اليومي'), findsOneWidget);
      }
      expect(find.textContaining('2026-10-18 00:00 UTC'), findsWidgets);
      expect(fake.chatHistory.map((row) => row['role']), <String>['user']);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('a completed turn refreshes the persistent allowance warning',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('allowance-after-turn');
    fake.lifterAiAllowance = _lifterAllowance(
      status: 'available',
      resourceUsed: 10,
    );
    fake.chatDoneAllowance = _lifterAllowance(
      status: 'warning',
      resourceUsed: 80,
      remaining: 1,
    );
    await _pumpChat(
      tester,
      fake,
      store: InMemoryChatCacheStore(),
    );
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'Help me train.');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_allowance_warning')));

    expect(find.textContaining('1 assistant request remains today'), findsOneWidget);
    expect(find.textContaining('2026-10-18 00:00 UTC'), findsWidgets);
  });

  testWidgets('refreshing after the UTC reset clears the old warning',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('allowance-reset-refresh');
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    fake.lifterAiAllowance = _lifterAllowance(
      status: 'warning',
      resourceUsed: 80,
      remaining: 1,
      resetAt: '2026-10-17T00:00:00+00:00',
    );
    await _pumpChat(tester, fake, store: store);
    expect(find.byKey(const Key('chat_allowance_warning')), findsOneWidget);

    fake.lifterAiAllowance = _lifterAllowance(
      status: 'available',
      resourceUsed: 0,
      remaining: 5,
      resetAt: '2026-10-18T00:00:00+00:00',
    );
    await tester.pumpWidget(const SizedBox());
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());

    expect(find.byKey(const Key('chat_allowance_warning')), findsNothing);
    expect(find.byKey(const Key('chat_allowance_cutoff')), findsNothing);
    expect(find.textContaining('5 assistant requests remain today'), findsOneWidget);
  });

  testWidgets('streamed tokens render progressively and done finalizes',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    await _pumpChat(tester, _fakePlayer('alice'),
        store: store, scopeKey: UniqueKey());
    await _acceptDisclosure(tester);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'Cue my bench?');
    await tester.tap(find.byKey(const Key('chat_send')));
    final ProviderContainer container =
        ProviderScope.containerOf(tester.element(find.byType(MayosApp)));
    expect(container.read(playerChatStreamingProvider), isTrue);

    // Subscription starts within the first frame; no chunk has arrived yet.
    await tester.pump(const Duration(milliseconds: 50));
    expect(find.text('MAYOS is replying…'), findsOneWidget);

    await tester.pump(const Duration(milliseconds: 120));
    expect(_chatMarkdown('Keep your '), findsOneWidget);
    expect(_renderedMarkdownText('Keep your'), findsOneWidget);

    await tester.pump(const Duration(milliseconds: 120));
    expect(_chatMarkdown('Keep your elbows tucked.'), findsOneWidget);
    expect(_renderedMarkdownText('Keep your elbows tucked.'), findsOneWidget);

    await tester.pump(const Duration(milliseconds: 120));
    expect(find.text('MAYOS is replying…'), findsNothing);
    expect(container.read(playerChatStreamingProvider), isFalse);
    expect(_chatMarkdown('Keep your elbows tucked.'), findsOneWidget);
    // The finished reply is cached for offline reading.
    final List<ChatMessage> cached = await store.readHistory('account-alice');
    expect(
        cached.any((ChatMessage m) => m.content == 'Keep your elbows tucked.'),
        isTrue);
  });

  testWidgets('movement restriction offer has explicit confirmation actions',
      (tester) async {
    const String offerId = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d';
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>[
        'Should I keep these out of your program? Knee flexion, Hip adduction. Reply yes or no.',
      ]
      ..chatActions = <Map<String, dynamic>>[
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'Yes, keep them out',
          'label_ar': 'نعم، استبعدها',
          'answer': 'yes $offerId',
          'offer_id': offerId,
          'offer_kind': 'movement_restriction',
          'style': 'primary',
        },
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'No',
          'label_ar': 'لا',
          'answer': 'no $offerId',
          'offer_id': offerId,
          'offer_kind': 'movement_restriction',
          'style': 'secondary',
        },
      ];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'I tore my ACL');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${offerId}_0')));
    expect(find.byKey(const Key('chat_action_${offerId}_1')), findsOneWidget);
    expect(find.text('Yes, keep them out'), findsOneWidget);
  });

  testWidgets('Player fact offer sends yes with its offer id (#899, #1013)',
      (tester) async {
    const String offerId = '0b5a6c1e-2f3d-4e5f-8a9b-0c1d2e3f4a5b';
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>[
        'Train before your shift.\n\nShould I remember this about you? “Works night shifts”. Reply yes or no.',
      ]
      ..chatActions = <Map<String, dynamic>>[
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'Yes, remember it',
          'label_ar': 'أيوه، افتكرها',
          'answer': 'yes $offerId',
          'offer_id': offerId,
          'offer_kind': 'player_fact',
          'style': 'primary',
        },
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'No',
          'label_ar': 'لأ',
          'answer': 'no $offerId',
          'offer_id': offerId,
          'offer_kind': 'player_fact',
          'style': 'secondary',
        },
      ];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'I work night shifts');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${offerId}_0')));
    expect(find.byKey(const Key('chat_action_${offerId}_1')), findsOneWidget);
    expect(find.text('Yes, remember it'), findsOneWidget);
    fake
      ..chatReplyChunks = <String>['Saved: “Works night shifts”. You can edit or delete it in Settings.']
      ..chatActions = <Map<String, dynamic>>[];
    await tester.tap(find.byKey(const Key('chat_action_${offerId}_0')));
    await _pumpUntilFound(tester, find.textContaining('You can edit or delete it in Settings.'));
    expect(
      fake.chatHistory.any((Map<String, dynamic> row) => row['content'] == 'yes $offerId'),
      isTrue,
    );
  });

  testWidgets('Program change offer answers with one tap and closes after it (#933, #1013)',
      (tester) async {
    const String offerId = '1c6b7d2f-3a4e-4f60-9b0c-1d2e3f4a5b6c';
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>[
        "Got it. I'll swap Kneeling Crunch for Plank in your program. Shall I do it?",
      ]
      ..chatActions = <Map<String, dynamic>>[
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'Yes, do it',
          'label_ar': 'آه، نفّذ',
          'answer': 'yes $offerId',
          'offer_id': offerId,
          'offer_kind': 'chat_change',
          'style': 'primary',
        },
        <String, dynamic>{
          'kind': 'reply',
          'label_en': 'No',
          'label_ar': 'لأ',
          'answer': 'no $offerId',
          'offer_id': offerId,
          'offer_kind': 'chat_change',
          'style': 'secondary',
        },
      ];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'any tips for my abs?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${offerId}_0')));
    expect(find.text('Yes, do it'), findsOneWidget);
    expect(find.byKey(const Key('chat_action_${offerId}_1')), findsOneWidget);

    fake
      ..chatReplyChunks = <String>['Swapped Kneeling Crunch for Plank on Leg Day.']
      ..chatActions = <Map<String, dynamic>>[];
    await tester.tap(find.byKey(const Key('chat_action_${offerId}_0')));
    await _pumpUntilFound(tester, find.textContaining('Swapped Kneeling Crunch for Plank'));

    expect(
      fake.chatHistory.any((Map<String, dynamic> row) => row['content'] == 'yes $offerId'),
      isTrue,
    );
    // The offer is no longer the latest message, so its buttons are off.
    final FilledButton yes =
        tester.widget<FilledButton>(find.byKey(const Key('chat_action_${offerId}_0')));
    expect(yes.onPressed, isNull);
  });

  testWidgets('chat text can be selected across Player and assistant messages (#935)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>['Rest 2-3 minutes between sets.'];
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'how long should I rest?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _chatMarkdown('Rest 2-3 minutes between sets.'));

    final Finder area = find.byKey(const Key('chat_selection_area'));
    expect(area, findsOneWidget);
    expect(find.descendant(of: area, matching: find.text('how long should I rest?')), findsOneWidget);
    expect(find.descendant(of: area, matching: _chatMarkdown('Rest 2-3 minutes between sets.')),
        findsOneWidget);
    // One selection area for the chat, so a paragraph is not its own selectable island.
    expect(tester.widget<MayosMarkdown>(_chatMarkdown('Rest 2-3 minutes between sets.')).selectable,
        isFalse);
  });

  testWidgets('refusal action opens a prefilled request form for confirmation',
      (tester) async {
    const String question = 'swap bench press for dumbbell press';
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final FakeMayosApi fake = _fakePlayer('alice')
      ..coachControlsProgram = true
      ..activeAssignmentId = 'assignment-1'
      ..programVersion = 1
      ..chatReplyChunks = <String>[
        'Your assigned coach controls your program. You can review and send a request to your coach.',
      ]
      ..chatRequestSuggestion = <String, dynamic>{
        'kind': 'exercise_substitution',
        'day_name': 'Full A',
        'exercise_id': 'bp',
        'replacement_exercise_id': 'dbp',
        'reason': question,
      };
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());
    await _acceptDisclosure(tester);

    await tester.enterText(find.byKey(const Key('chat_composer')), question);
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('chat_request_from_coach')));

    expect(fake.programRequests, isEmpty);
    expect(_chatMarkdown(
      'Your assigned coach controls your program. You can review and send a request to your coach.',
    ), findsOneWidget);
    expect(fake.chatHistory.last.containsKey('request_suggestion'), isFalse);

    await tester.tap(find.byKey(const Key('chat_request_from_coach')));
    await _pumpUntilFound(tester, find.text('Request a program change'));
    expect(
        tester
            .widget<TextField>(find.byKey(const Key('program_request_day_field')))
            .controller!
            .text,
        'Full A');
    expect(
        tester
            .widget<TextField>(
                find.byKey(const Key('program_request_exercise_field')))
            .controller!
            .text,
        'bp');
    expect(
        tester
            .widget<TextField>(
                find.byKey(const Key('program_request_replacement_field')))
            .controller!
            .text,
        'dbp');
    expect(
        tester
            .widget<TextField>(
                find.byKey(const Key('program_request_reason_field')))
            .controller!
            .text,
        question);
    expect(fake.programRequests, isEmpty);

    final Finder reasonField =
        find.byKey(const Key('program_request_reason_field'));
    await tester.enterText(reasonField, 'r' * 501);
    await tester.pump();
    expect(find.text('501 / 500 characters'), findsOneWidget);
    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await tester.pump();
    expect(
      find.text('The reason must be 500 characters or fewer.'),
      findsOneWidget,
    );
    expect(find.text('Request a program change'), findsOneWidget);
    expect(fake.programRequests, isEmpty);

    await tester.enterText(reasonField, question);
    await tester.pump();

    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await _pumpUntilFound(tester,
        find.text('Your program change request was sent to your coach.'));
    expect(fake.programRequests, hasLength(1));
    expect(fake.programRequests.single['day_name'], 'Full A');
    expect(fake.programRequests.single['exercise_id'], 'bp');
    expect(fake.programRequests.single['replacement_exercise_id'], 'dbp');
    expect(fake.programRequests.single['reason'], question);
    final List<ChatMessage> cached = await store.readHistory('account-alice');
    final ChatMessage cachedAssistant = cached
        .where((ChatMessage message) => message.role == 'assistant')
        .single;
    expect(cachedAssistant.requestSuggestion, isNotNull);
    expect(cachedAssistant.toJson().containsKey('request_suggestion'), isFalse);
  });

  testWidgets('refusal action uses Arabic copy', (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice')
      ..displayLanguage = 'ar'
      ..coachControlsProgram = true
      ..activeAssignmentId = 'assignment-1'
      ..programVersion = 1
      ..chatReplyChunks = <String>[
        'يتولى مدربك المعيّن التحكم في برنامجك التدريبي. يمكنك مراجعة طلب وإرساله إلى مدربك.',
      ]
      ..chatRequestSuggestion = <String, dynamic>{
        'kind': 'split_change',
        'desired_weekly_frequency': 3,
        'reason': 'change routine to 3 days من فضلك',
      };
    await _pumpChat(
      tester,
      fake,
      store: InMemoryChatCacheStore(),
      scopeKey: UniqueKey(),
      languageCode: 'ar',
    );
    await _acceptDisclosure(tester);
    await tester.enterText(
      find.byKey(const Key('chat_composer')),
      'change routine to 3 days من فضلك',
    );
    await tester.tap(find.byKey(const Key('chat_send')));

    await _pumpUntilFound(
        tester, find.byKey(const Key('chat_request_from_coach')));
    expect(tester.takeException(), isNull, reason: 'chat refusal layout');
    expect(find.text('طلب من المدرب'), findsOneWidget);
    expect(
      _chatMarkdown(
        'يتولى مدربك المعيّن التحكم في برنامجك التدريبي. يمكنك مراجعة طلب وإرساله إلى مدربك.',
      ),
      findsOneWidget,
    );
    await tester.tap(find.byKey(const Key('chat_request_from_coach')));
    await _pumpUntilFound(tester, find.text('طلب تغيير البرنامج التدريبي'));
    expect(tester.takeException(), isNull, reason: 'request dialog layout');
    expect(
      tester
          .widget<DropdownButtonFormField<int>>(
              find.byKey(const Key('program_request_frequency_field')))
          .initialValue,
      3,
    );
    expect(fake.programRequests, isEmpty);
    await tester.tap(find.byKey(const Key('program_request_submit_button')));
    await _pumpUntilFound(
      tester,
      find.text('أُرسل طلب تغيير البرنامج التدريبي إلى مدربك.'),
    );
    expect(tester.takeException(), isNull, reason: 'request submission layout');
    expect(fake.programRequests.single['kind'], 'split_change');
    expect(fake.programRequests.single['desired_weekly_frequency'], 3);
    expect(fake.programRequests.single['reason'], 'change routine to 3 days من فضلك');
  });

  testWidgets(
      'partial Markdown streams into the same selectable history render at 360 dp',
      (tester) async {
    for (final ThemeMode mode in <ThemeMode>[ThemeMode.light, ThemeMode.dark]) {
      final InMemoryChatCacheStore store = InMemoryChatCacheStore();
      final FakeMayosApi fake = _fakePlayer('alice')
        ..chatReplyChunks = <String>['**Strong', '** and *steady*.'];
      await _pumpChat(
        tester,
        fake,
        store: store,
        scopeKey: UniqueKey(),
        themeMode: mode,
        size: const Size(360, 640),
      );
      await _acceptDisclosure(tester);

      await tester.enterText(
          find.byKey(const Key('chat_composer')), '**How?**');
      await tester.tap(find.byKey(const Key('chat_send')));
      await tester.pump(const Duration(milliseconds: 50));
      await tester.pump(const Duration(milliseconds: 120));

      final MayosMarkdown partial = tester
          .widgetList<MayosMarkdown>(
            _chatMarkdown('**Strong'),
          )
          .first;
      final Key identityKey = partial.key!;
      expect(partial.source, '**Strong');
      expect(_renderedMarkdownText('Strong'), findsOneWidget);
      expect(find.text('**How?**'), findsOneWidget);
      expect(
        tester
            .widget<MarkdownBody>(
              find.descendant(
                of: find.byKey(identityKey),
                matching: find.byType(MarkdownBody),
              ),
            )
            .key,
        isNull,
      );

      await tester.pump(const Duration(milliseconds: 120));
      await tester.pump(const Duration(milliseconds: 120));
      const String reply = '**Strong** and *steady*.';
      expect(find.byKey(identityKey), findsOneWidget);
      expect(
          tester.widget<MayosMarkdown>(find.byKey(identityKey)).source, reply);
      expect(_renderedMarkdownText('Strong and steady.'), findsOneWidget);
      expect(tester.takeException(), isNull);

      // History reuses the same renderer after a stream finishes.
      fake.chatOffline = true;
      await tester.pumpWidget(const SizedBox());
      await _pumpChat(
        tester,
        fake,
        store: store,
        scopeKey: UniqueKey(),
        themeMode: mode,
        size: const Size(360, 640),
      );
      expect(_chatMarkdown(reply), findsOneWidget);
      expect(_renderedMarkdownText('Strong and steady.'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });

  testWidgets('error event shows an error state and never persists a partial',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final FakeMayosApi fake = _fakePlayer('alice')..chatSendError = true;
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());
    await _acceptDisclosure(tester);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'Cue my bench?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(
        tester, find.text('The assistant is temporarily unavailable.'));

    expect(find.byKey(const Key('chat_send_error')), findsOneWidget);
    expect(_chatMarkdown('Keep your elbows tucked.'), findsNothing);
    // Only the user message reached the server; no assistant reply persisted.
    expect(
        fake.chatHistory
            .where((Map<String, dynamic> m) => m['role'] == 'assistant'),
        isEmpty);
    // The failed turn's user message was reloaded from the server, shown once.
    expect(find.text('Cue my bench?'), findsOneWidget);

    // Retrying after recovery succeeds without duplicating the user message.
    fake.chatSendError = false;
    await tester.tap(find.byKey(const Key('chat_retry')));
    await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
    expect(find.byKey(const Key('chat_send_error')), findsNothing);
    expect(find.text('Cue my bench?'), findsOneWidget);
    expect(
        fake.chatHistory.where((Map<String, dynamic> m) => m['role'] == 'user'),
        hasLength(1));

    // Let dio's stream receive-timeout watchdog drain before teardown.
    await tester.pump(const Duration(seconds: 31));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Arabic mid-stream errors leave no assistant reply in chat state',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final FakeMayosApi fake = _fakePlayer('alice')..chatSendError = true;
    await _pumpChat(
      tester,
      fake,
      store: store,
      scopeKey: UniqueKey(),
      languageCode: 'ar',
    );
    await _acceptDisclosure(tester);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'كيف أحسن تمرين الضغط؟');
    await tester.tap(find.byKey(const Key('chat_send')));
    const String localizedError = 'تعذر على المساعد إكمال الرد. يُرجى إعادة المحاولة.';
    await _pumpUntilFound(tester, find.text(localizedError));

    expect(find.byKey(const Key('chat_send_error')), findsOneWidget);
    expect(_renderedMarkdownText('partial reply'), findsNothing);
    expect(
      fake.chatHistory.where((Map<String, dynamic> message) =>
          message['role'] == 'assistant'),
      isEmpty,
    );
    final List<ChatMessage> cached = await store.readHistory('account-alice');
    expect(cached.where((ChatMessage message) => message.role == 'assistant'),
        isEmpty);

    await tester.pump(const Duration(seconds: 31));
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets(
      'offline disables send with a message while cached history renders',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    await store.writeDisclosureAccepted('account-alice');
    store.seedHistory('account-alice', <ChatMessage>[
      const ChatMessage(id: 'm1', role: 'user', content: 'How was my squat?'),
      const ChatMessage(id: 'm2', role: 'assistant', content: 'Solid top set.'),
      const ChatMessage(
        id: 'm3',
        role: 'assistant',
        content:
            '📋 **Session Logged:** Full A (2026-09-26) | 12 Sets | Volume: 4,200.0 kg | Readiness: 4/5 | Saved to Ledger.',
        kind: 'debrief',
      ),
    ]);
    final FakeMayosApi fake = _fakePlayer('alice')..chatOffline = true;
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());

    expect(find.byKey(const Key('chat_offline_banner')), findsOneWidget);
    expect(find.text('How was my squat?'), findsOneWidget);
    expect(_renderedMarkdownText('Solid top set.'), findsOneWidget);
    // The commit pointer renders as a distinct debrief card, not a bubble.
    expect(find.byKey(const Key('chat_debrief')), findsOneWidget);
    expect(find.text('Session debrief'), findsOneWidget);
    expect(
      _chatMarkdown(
        '📋 **Session Logged:** Full A (2026-09-26) | 12 Sets | '
        'Volume: 4,200.0 kg | Readiness: 4/5 | Saved to Ledger.',
      ),
      findsOneWidget,
    );

    expect(_composer(tester).enabled, isFalse);
    expect(find.text('Chat needs a connection.'), findsOneWidget);
  });

  testWidgets('program_updated refreshes the cached program and prescription',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final InMemoryWorkoutCacheStore workoutCache = InMemoryWorkoutCacheStore();
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatProgramUpdated = true
      ..prescriptionDeload = <String, dynamic>{
        'state': 'applied',
        'reason': 'Acute readiness floor (1/5 logged).',
        'volume_multiplier': 0.5,
        'intensity_cap_rpe': 7.0,
      };
    await _pumpChat(tester, fake,
        store: store,
        workoutCache: workoutCache,
        activeWorkout: InMemoryActiveWorkoutStore(),
        drafts: InMemoryDraftStore(),
        baselineCache: InMemoryBaselineCacheStore(),
        scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    final int prescriptionRequestsBeforeChat = fake.adapter.requests
        .where((FakeRequest r) =>
            r.method == 'GET' && r.path == '/workouts/prescription')
        .length;

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'rebuild my routine to 3 days');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));

    // The program cache was refreshed from the authoritative active program.
    expect(await workoutCache.readProgram('account-alice'), isNotNull);
    expect(
        fake.adapter.requests.any((FakeRequest r) =>
            r.method == 'GET' && r.path == '/programs/active'),
        isTrue);
    expect(
      fake.adapter.requests.any((FakeRequest r) =>
          r.method == 'GET' && r.path == '/workouts/prescription'),
      isTrue,
    );
    expect(
      fake.adapter.requests
              .where((FakeRequest r) =>
                  r.method == 'GET' && r.path == '/workouts/prescription')
              .length -
          prescriptionRequestsBeforeChat,
      1,
    );
    expect(
      (await workoutCache.readPrescription('account-alice', 1))?.deload.state,
      DeloadState.applied,
    );

    // Start the workout offline from the cache ChatScreen just refreshed. The
    // logger must reflect that prescription on its Deload banner.
    fake.prescriptionOffline = true;
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byType(MayosApp)),
    );
    container.read(routerProvider).go('$logWorkoutPath/1');
    await _pumpUntilFound(
      tester,
      find.byKey(const ValueKey<String>('logger.progress')),
    );
    expect(
        find.byKey(const ValueKey<String>('logger.progress')), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('logger.deload')), findsOneWidget);
    expect(find.text('Deload applied'), findsOneWidget);
  });

  testWidgets('nutrition_updated tells the Nutrition tab to reload (#861)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('nutrition-rebuild')
      ..chatNutritionUpdated = true;
    await _pumpChat(tester, fake,
        store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    final ProviderContainer container = ProviderScope.containerOf(
      tester.element(find.byType(MayosApp)),
    );
    expect(container.read(playerNutritionRevisionProvider), 0);

    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'yes');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));

    expect(container.read(playerNutritionRevisionProvider), 1);
  });

  testWidgets('chat Program edit preview renders optional toggle and confirms',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('program-edit-card')
      ..chatProgramEditPreview = <String, dynamic>{
        'id': 'preview-1',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{'day_name': 'Leg A', 'week_order': 1, 'exercises': <Map<String, dynamic>>[
            <String, dynamic>{'name': 'Cable Curl', 'sets': 2, 'reps_min': 10,
              'reps_max': 15, 'rir': 1, 'rest_seconds': 90, 'optional': false,
              'set_groups': <Map<String, dynamic>>[
                <String, dynamic>{'sets': 2, 'reps_min': 8, 'reps_max': 12, 'rir': 2},
                <String, dynamic>{'sets': 2, 'reps_min': 12, 'reps_max': 15, 'rir': 3},
              ]},
            <String, dynamic>{'name': 'Wrist Curl', 'sets': 2, 'reps_min': 12,
              'reps_max': 20, 'rir': 1, 'rest_seconds': 60, 'optional': true},
          ]},
        ],
        'warnings': <dynamic>[],
        'optional': <Map<String, dynamic>>[
          <String, dynamic>{'exercise_id': 'wrist-1', 'name': 'Wrist Curl',
            'muscle': 'forearms', 'sets': 2},
        ],
      };
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final InMemoryWorkoutCacheStore workoutCache = InMemoryWorkoutCacheStore();
    await _pumpChat(tester, fake, store: store, workoutCache: workoutCache);
    await _acceptDisclosure(tester);
    await tester.enterText(find.byKey(const Key('chat_composer')), 'add biceps');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_program_edit_preview')));

    expect(find.textContaining('Cable Curl'), findsOneWidget);
    expect(find.textContaining('Week 1 · Leg A'), findsOneWidget);
    expect(find.textContaining('2 × 8-12 reps, 2 RIR; 2 × 12-15 reps, 3 RIR'), findsOneWidget);
    expect(find.byKey(const Key('chat_program_edit_optional_wrist-1')), findsOneWidget);
    await tester.tap(find.byKey(const Key('chat_program_edit_optional_wrist-1')));
    await tester.tap(find.byKey(const Key('chat_program_edit_confirm')));
    await tester.pumpAndSettle();

    final FakeRequest decision = fake.adapter.requests.lastWhere(
      (FakeRequest request) => request.path == '/chat/program-edit-previews/decision');
    expect(decision.body['confirm'], isTrue);
    expect(decision.body['include_optional'], <String>['wrist-1']);
    expect(fake.adapter.requests.any((FakeRequest request) =>
        request.method == 'GET' && request.path == '/programs/active'), isTrue);
    expect(await workoutCache.readProgram('account-program-edit-card'), isNotNull);
  });

  testWidgets('chat Program edit preview uses Arabic Confirm and Cancel labels',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('program-edit-ar')
      ..chatProgramEditPreview = <String, dynamic>{
        'id': 'preview-ar',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{'day_name': 'Leg A', 'exercises': <Map<String, dynamic>>[
            <String, dynamic>{'name': 'Cable Curl', 'sets': 2, 'reps_min': 10,
              'reps_max': 15, 'rir': 1, 'rest_seconds': 90, 'optional': false},
          ]},
        ],
        'warnings': <dynamic>[],
        'optional': <dynamic>[],
      };
    await _pumpChat(tester, fake,
        store: InMemoryChatCacheStore(), languageCode: 'ar');
    await _acceptDisclosure(tester);
    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'حط باي على أيام الرجل');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_program_edit_preview')));

    expect(find.text('تأكيد'), findsOneWidget);
    expect(find.text('إلغاء'), findsOneWidget);
    expect(find.textContaining('تكرار'), findsOneWidget);
  });

  testWidgets('reopened chat restores a pending Program edit card', (tester) async {
    final FakeMayosApi fake = _fakePlayer('program-edit-history')
      ..chatHistory.add(<String, dynamic>{
        'id': 'offer-history',
        'role': 'assistant',
        'content': 'Program edit preview. Confirm or cancel.',
        'program_edit_preview': <String, dynamic>{
          'id': 'preview-history',
          'days': <Map<String, dynamic>>[
            <String, dynamic>{'day_name': 'Leg A', 'week_order': 1,
              'exercises': <Map<String, dynamic>>[
                <String, dynamic>{'name': 'Cable Curl', 'sets': 2, 'reps_min': 10,
                  'reps_max': 15, 'rir': 1, 'rest_seconds': 90},
              ]},
          ],
          'optional': <dynamic>[],
          'warnings': <dynamic>[],
        },
      });
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    await _acceptDisclosure(tester);

    expect(find.byKey(const Key('chat_program_edit_preview')), findsOneWidget);
    expect(find.textContaining('Cable Curl'), findsOneWidget);
    expect(find.byKey(const Key('chat_program_edit_confirm')), findsOneWidget);
  });

  testWidgets('clearing history requires confirmation and clears the service',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    final FakeMayosApi fake = _fakePlayer('alice');
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());
    await _acceptDisclosure(tester);
    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'Cue my bench?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
    expect(fake.chatHistory, isNotEmpty);

    await tester.tap(find.byKey(const Key('chat_clear')));
    await _pumpUntilFound(tester, find.text('Clear chat history?'));
    await tester.tap(find.text('Clear'));
    await _pumpUntilFound(tester, find.byKey(const Key('assistant_welcome')));

    expect(fake.chatHistory, isEmpty);
    expect(await store.readHistory('account-alice'), isEmpty);
  });

  group('assistant welcome (#1350)', () {
    Finder example(String id) => find.byKey(Key('assistant_example_$id'));
    final Finder welcome = find.byKey(const Key('assistant_welcome'));

    Future<FakeMayosApi> openWelcome(
      WidgetTester tester, {
      void Function(FakeMayosApi fake)? setUp,
      String languageCode = 'en',
    }) async {
      final InMemoryChatCacheStore store = InMemoryChatCacheStore();
      await store.writeDisclosureAccepted('account-alice');
      final FakeMayosApi fake = _fakePlayer('alice')..preferredName = 'Omar';
      setUp?.call(fake);
      await _pumpChat(tester, fake,
          store: store, scopeKey: UniqueKey(), languageCode: languageCode);
      await _pumpUntilFound(tester, welcome);
      return fake;
    }

    testWidgets('greets by name and a tap fills the text box without sending',
        (tester) async {
      final FakeMayosApi fake = await openWelcome(tester);

      expect(find.text('Hi Omar'), findsOneWidget);
      expect(find.textContaining('Egyptian Arabic'), findsOneWidget);
      for (final String id in <String>[
        'todays_workout', 'gym_machine', 'log_food', 'swap_exercise', 'physique_photo',
      ]) {
        expect(example(id), findsOneWidget, reason: id);
      }
      expect(example('training_days'), findsNothing);

      await tester.ensureVisible(example('gym_machine'));
      await tester.tap(example('gym_machine'));
      await tester.pump();
      expect(_composer(tester).controller!.text,
          'How do I use the leg press, and what can I do instead?');
      expect(fake.lastChatMessageBody, isNull);
      expect(fake.chatHistory, isEmpty);
      expect(find.byType(SnackBar), findsNothing);
    });

    testWidgets('text already typed can be brought back', (tester) async {
      await openWelcome(tester);
      await tester.enterText(
          find.byKey(const Key('chat_composer')), 'my own words');
      await tester.pump();
      await tester.ensureVisible(example('log_food'));
      await tester.tap(example('log_food'));
      await tester.pumpAndSettle();
      expect(_composer(tester).controller!.text,
          'Log my lunch: 200 g chicken and rice');

      await tester.tap(find.text('Undo'));
      await tester.pumpAndSettle();
      expect(_composer(tester).controller!.text, 'my own words');
    });

    testWidgets('the physique example asks for a photo', (tester) async {
      await openWelcome(tester);
      expect(find.byKey(const Key('chat_add_your_photo')), findsNothing);
      await tester.ensureVisible(example('physique_photo'));
      await tester.tap(example('physique_photo'));
      await tester.pump();
      expect(find.text('Add your photo, then send.'), findsOneWidget);
    });

    testWidgets('no program and no photos show only what works',
        (tester) async {
      await openWelcome(tester, setUp: (FakeMayosApi fake) {
        fake
          ..preferredName = null
          ..noActiveProgram = true
          ..chatCapabilitiesBody = null;
      });
      expect(find.text('Hi there'), findsOneWidget);
      expect(example('training_days'), findsOneWidget);
      expect(example('todays_workout'), findsNothing);
      expect(example('swap_exercise'), findsNothing);
      expect(example('physique_photo'), findsNothing);
    });

    testWidgets('says how many messages are left', (tester) async {
      await openWelcome(tester, setUp: (FakeMayosApi fake) {
        fake.lifterAiAllowance =
            _lifterAllowance(status: 'available', resourceUsed: 10);
      });
      expect(find.textContaining('You have 2 messages left today.'),
          findsOneWidget);
      expect(find.byKey(const Key('chat_allowance_summary')), findsNothing);
    });

    testWidgets('the privacy notice still comes first', (tester) async {
      final FakeMayosApi fake = _fakePlayer('alice');
      await _pumpChat(tester, fake,
          store: InMemoryChatCacheStore(), scopeKey: UniqueKey());
      expect(find.byKey(const Key('chat_disclosure_accept')), findsOneWidget);
      expect(welcome, findsNothing);
      await _acceptDisclosure(tester);
      await _pumpUntilFound(tester, welcome);
      expect(welcome, findsOneWidget);
    });

    testWidgets('a started chat opens the examples from the top bar',
        (tester) async {
      await openWelcome(tester);
      final Finder button = find.byKey(const Key('chat_what_can_you_do'));
      expect(button, findsNothing);
      await tester.enterText(
          find.byKey(const Key('chat_composer')), 'Cue my bench?');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, _chatMarkdown('Keep your elbows tucked.'));
      expect(welcome, findsNothing);

      await tester.tap(button);
      await _pumpUntilFound(
          tester, find.byKey(const Key('assistant_examples_sheet')));
      await tester.tap(example('todays_workout'));
      await tester.pumpAndSettle();
      expect(_composer(tester).controller!.text,
          "What's my workout today, and why?");
      expect(find.byKey(const Key('assistant_examples_sheet')), findsNothing);
    });

    testWidgets('shows offline and in Arabic, right to left', (tester) async {
      await openWelcome(tester, languageCode: 'ar', setUp: (FakeMayosApi fake) {
        fake.chatOffline = true;
      });
      expect(find.text('أهلا يا Omar'), findsOneWidget);
      expect(find.textContaining('بالمصري'), findsOneWidget);
      expect(Directionality.of(tester.element(welcome)), TextDirection.rtl);
      expect(_composer(tester).enabled, isFalse);
      expect(tester.takeException(), isNull);
    });
  });

  test('logging out clears the account cached chat history', () async {
    final FakeMayosApi fake = _fakePlayer('alice');
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    await store.writeDisclosureAccepted('account-alice');
    store.seedHistory('account-alice', <ChatMessage>[
      const ChatMessage(id: 'm1', role: 'user', content: 'private'),
    ]);
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    await tokens.save(fake.issuedToken!);
    final AuthRepository repository = AuthRepository(
      api: ApiClient(
          tokens: tokens, baseUrl: 'http://test.local', adapter: fake.adapter),
      tokens: tokens,
      chatCache: store,
      eraser: AccountDataEraser(
        drafts: InMemoryDraftStore(),
        workoutCache: InMemoryWorkoutCacheStore(),
        chatCache: store,
        baselines: InMemoryBaselineCacheStore(),
        activeWorkout: InMemoryActiveWorkoutStore(),
        workoutStartNotice: InMemoryWorkoutStartNoticeStore(),
      ),
    );

    await repository.logout(accountId: 'account-alice');

    expect(await store.readHistory('account-alice'), isEmpty);
    // Disclosure acceptance is per account and stays.
    expect(await store.readDisclosureAccepted('account-alice'), isTrue);
  });

  testWidgets(
      'offline banner retry reloads history and clears the offline state',
      (tester) async {
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    await store.writeDisclosureAccepted('account-alice');
    final FakeMayosApi fake = _fakePlayer('alice')..chatOffline = true;
    await _pumpChat(tester, fake, store: store, scopeKey: UniqueKey());
    expect(find.byKey(const Key('chat_offline_banner')), findsOneWidget);

    fake.chatOffline = false;
    await tester.tap(find.byKey(const Key('chat_offline_retry')));
    await _pumpUntilFound(tester, find.byKey(const Key('assistant_welcome')));
    expect(find.byKey(const Key('chat_offline_banner')), findsNothing);
    expect(_composer(tester).enabled, isTrue);
  });

  for (final String language in <String>['en', 'ar']) {
    testWidgets(
        '#721 a completed 5xx retry replaces the offline chat state in $language',
        (tester) async {
      final InMemoryChatCacheStore store = InMemoryChatCacheStore();
      await store.writeDisclosureAccepted('account-alice');
      store.seedHistory('account-alice', <ChatMessage>[
        const ChatMessage(id: 'm1', role: 'user', content: 'How was my squat?'),
      ]);
      final FakeMayosApi fake = _fakePlayer('alice')..chatOffline = true;
      await _pumpChat(
        tester,
        fake,
        store: store,
        scopeKey: UniqueKey(),
        languageCode: language,
      );
      expect(find.byKey(const Key('chat_offline_banner')), findsOneWidget);

      fake
        ..chatOffline = false
        ..chatHistoryFailureStatus = 503;
      await tester.tap(find.byKey(const Key('chat_offline_retry')));
      final MayosCopy copy = MayosCopy(language);
      await _pumpUntilFound(tester, find.text(copy.serviceUnavailable));

      expect(find.byKey(const Key('chat_offline_banner')), findsNothing);
      expect(find.text(copy.serviceUnavailable), findsOneWidget);
      expect(find.text('Database not ready.'), findsNothing);
      expect(_composer(tester).enabled, isTrue);

      await tester.pumpWidget(const SizedBox());
    });
  }

  testWidgets(
      'saving the schedule offline shows the shared needs-connection message',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('alice');
    fake.failOffline('PUT', '/profile/schedule');
    await _pumpHome(tester, fake);

    await _openSettings(tester);

    await tester.tap(find.text('Training profile'));
    await _pumpUntilFound(tester, find.text('Training schedule'));
    await tester.drag(find.byType(Scrollable).first, const Offset(0, -900));
    await tester.pump();
    await tester.ensureVisible(find.text('Save schedule'));
    await tester.tap(find.text('Save schedule'));
    await _pumpUntilFound(tester, find.text(needsConnectionMessage));

    expect(find.text(needsConnectionMessage), findsOneWidget);
  });

  for (final ({String lang, bool confirm, String prompt, String outcome}) tc
      in <({String lang, bool confirm, String prompt, String outcome})>[
    (
      lang: 'en',
      confirm: true,
      prompt: 'make Squat 4 sets',
      outcome: 'I saved the Program edit as one new version.',
    ),
    (
      lang: 'en',
      confirm: false,
      prompt: 'make Squat 4 sets',
      outcome: 'Okay, I cancelled the Program edit.',
    ),
    (
      lang: 'ar',
      confirm: true,
      prompt: 'خلي Squat ٤ مجموعات',
      outcome: 'حفظت تعديل البرنامج في إصدار جديد واحد.',
    ),
    (
      lang: 'ar',
      confirm: false,
      prompt: 'خلي Squat ٤ مجموعات',
      outcome: 'تمام، ألغيت تعديل البرنامج.',
    ),
  ]) {
    testWidgets(
        'program edit ${tc.confirm ? 'confirm' : 'cancel'} shows chat_message once and stays once after reload (${tc.lang}, #1107)',
        (tester) async {
      final FakeMayosApi fake =
          _fakePlayer('program-edit-outcome-${tc.lang}-${tc.confirm}')
            ..chatProgramEditPreview = <String, dynamic>{
              'id': 'preview-${tc.lang}-${tc.confirm}',
              'days': <Map<String, dynamic>>[
                <String, dynamic>{
                  'day_name': 'Leg A',
                  'week_order': 1,
                  'exercises': <Map<String, dynamic>>[
                    <String, dynamic>{
                      'name': 'Squat',
                      'sets': 4,
                      'reps_min': 8,
                      'reps_max': 12,
                      'rir': 2,
                      'rest_seconds': 120,
                      'optional': false,
                    },
                  ],
                },
              ],
              'warnings': <dynamic>[],
              'optional': <dynamic>[],
            }
            ..chatProgramEditDecisionMessage = tc.outcome;
      final InMemoryChatCacheStore store = InMemoryChatCacheStore();
      await _pumpChat(tester, fake, store: store, languageCode: tc.lang);
      await _acceptDisclosure(tester);
      await tester.enterText(find.byKey(const Key('chat_composer')), tc.prompt);
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('chat_program_edit_preview')));
      // Clear preview so a reloaded history reflects the resolved server state.
      fake.chatProgramEditPreview = null;

      await tester.tap(find.byKey(Key(tc.confirm
          ? 'chat_program_edit_confirm'
          : 'chat_program_edit_cancel')));
      await _pumpUntilFound(tester, _chatMarkdown(tc.outcome));

      expect(_chatMarkdown(tc.outcome), findsOneWidget);
      expect(find.byKey(const Key('chat_program_edit_preview')), findsNothing);
      // No feedback bar for the local outcome line (no server message id yet).
      expect(find.byTooltip(tc.lang == 'ar' ? 'رد مفيد' : 'Helpful reply'),
          findsNothing);

      // Reopen chat to reload server history: outcome still appears once.
      await _pumpChat(
        tester,
        fake,
        store: store,
        languageCode: tc.lang,
        scopeKey: UniqueKey(),
      );
      await _pumpUntilFound(tester, _chatMarkdown(tc.outcome));
      expect(_chatMarkdown(tc.outcome), findsOneWidget);
    });
  }

  testWidgets(
      'program edit decision without chat_message adds no extra message (#1107)',
      (tester) async {
    final FakeMayosApi fake = _fakePlayer('program-edit-no-outcome')
      ..chatProgramEditPreview = <String, dynamic>{
        'id': 'preview-legacy',
        'days': <Map<String, dynamic>>[
          <String, dynamic>{
            'day_name': 'Leg A',
            'exercises': <Map<String, dynamic>>[
              <String, dynamic>{
                'name': 'Squat',
                'sets': 4,
                'reps_min': 8,
                'reps_max': 12,
                'rir': 2,
                'rest_seconds': 120,
                'optional': false,
              },
            ],
          },
        ],
        'warnings': <dynamic>[],
        'optional': <dynamic>[],
      }
      ..chatProgramEditDecisionMessage = null;
    final InMemoryChatCacheStore store = InMemoryChatCacheStore();
    await _pumpChat(tester, fake, store: store);
    await _acceptDisclosure(tester);
    await tester.enterText(
        find.byKey(const Key('chat_composer')), 'make Squat 4 sets');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(
        tester, find.byKey(const Key('chat_program_edit_preview')));

    await tester.tap(find.byKey(const Key('chat_program_edit_confirm')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('chat_program_edit_preview')), findsNothing);
    expect(_renderedMarkdownText('I saved the Program edit'), findsNothing);
  });

  group('facts saved from chat (#1341)', () {
    Map<String, dynamic> fact(String id, String text,
            {String state = 'saved', String? previous}) =>
        <String, dynamic>{
          'id': id,
          'text': text,
          'state': state,
          'previous_text': previous,
        };

    Future<FakeMayosApi> chatWith(
      WidgetTester tester,
      List<Map<String, dynamic>> facts, {
      String languageCode = 'en',
      InMemoryChatCacheStore? store,
    }) async {
      final FakeMayosApi fake = _fakePlayer('alice')
        ..chatConsent = true
        ..chatFactUpdates = facts;
      await _pumpChat(tester, fake,
          store: store ?? InMemoryChatCacheStore(), languageCode: languageCode);
      await tester.enterText(
          find.byKey(const Key('chat_composer')), 'I work night shifts');
      await tester.pump();
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(
          tester, find.byKey(ValueKey<String>('chat_fact_${facts.first['id']}')));
      return fake;
    }

    testWidgets('a saved fact shows under the reply and can be undone',
        (WidgetTester tester) async {
      final InMemoryChatCacheStore store = InMemoryChatCacheStore();
      final FakeMayosApi fake = await chatWith(
          tester, <Map<String, dynamic>>[fact('f1', 'You work night shifts')],
          store: store);
      expect(fake.lastChatMessageBody!['fact_updates'], isTrue);
      expect(find.text('Saved: You work night shifts'), findsOneWidget);

      await tester.tap(find.byKey(const Key('chat_fact_undo_f1')));
      await _pumpUntilFound(
          tester, find.text('Not saved: You work night shifts'));
      expect(fake.factDecisions, <String>['undo f1']);
      expect(find.byKey(const Key('chat_fact_undo_f1')), findsNothing);
      final List<ChatMessage> cached = await store.readHistory('account-alice');
      expect(cached.last.factUpdates.single.state, ChatFactState.undone);
    });

    testWidgets('each fact has its own Undo, and a changed one goes back',
        (WidgetTester tester) async {
      await chatWith(tester, <Map<String, dynamic>>[
        fact('f1', "You don't like tuna"),
        fact('f2', 'Your gym has a hack squat machine',
            previous: 'Your gym has no hack squat machine'),
      ]);
      expect(find.text('Updated: Your gym has a hack squat machine'),
          findsOneWidget);
      await tester.tap(find.byKey(const Key('chat_fact_undo_f2')));
      await _pumpUntilFound(tester,
          find.text('Changed back: Your gym has no hack squat machine'));
      expect(find.text("Saved: You don't like tuna"), findsOneWidget);
      expect(find.byKey(const Key('chat_fact_undo_f1')), findsOneWidget);
    });

    testWidgets('a failed Undo says the fact is still saved and can be tried again',
        (WidgetTester tester) async {
      final FakeMayosApi fake = await chatWith(
          tester, <Map<String, dynamic>>[fact('f1', 'You work night shifts')]);
      fake.factDecisionFailureStatus = 409;
      await tester.tap(find.byKey(const Key('chat_fact_undo_f1')));
      await _pumpUntilFound(tester,
          find.text("Couldn't undo. Still saved: You work night shifts"));
      fake.factDecisionFailureStatus = null;
      await tester.tap(find.byKey(const Key('chat_fact_undo_f1')));
      await _pumpUntilFound(
          tester, find.text('Not saved: You work night shifts'));
    });

    testWidgets('a fact that is already gone takes its line with it',
        (WidgetTester tester) async {
      final FakeMayosApi fake = await chatWith(
          tester, <Map<String, dynamic>>[fact('f1', 'You work night shifts')]);
      fake.factDecisionFailureStatus = 404;
      await tester.tap(find.byKey(const Key('chat_fact_undo_f1')));
      for (int i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      expect(find.textContaining('You work night shifts'), findsNothing);
    });

    for (final (String answer, String shown) in <(String, String)>[
      ('yes', 'Saved: You have a nut allergy'),
      ('no', 'Not saved: You have a nut allergy'),
    ]) {
      testWidgets('a health detail waits for an answer: $answer',
          (WidgetTester tester) async {
        final FakeMayosApi fake = await chatWith(tester,
            <Map<String, dynamic>>[fact('f1', 'You have a nut allergy', state: 'asked')]);
        expect(find.text('Should I remember this?'), findsOneWidget);
        expect(find.text('Health details are saved only if you say yes.'),
            findsOneWidget);
        await tester.ensureVisible(find.byKey(Key('chat_fact_${answer}_f1')));
        await tester.pump(const Duration(milliseconds: 300));
        await tester.tap(find.byKey(Key('chat_fact_${answer}_f1')));
        await _pumpUntilFound(tester, find.text(shown));
        expect(fake.factDecisions, <String>['$answer f1']);
      });
    }

    testWidgets('a food allergy says what yes does, then what it did',
        (WidgetTester tester) async {
      Map<String, dynamic> note(String en, String tone, {String? link}) =>
          <String, dynamic>{'en': en, 'ar': 'ar', 'tone': tone, 'link': link};
      final FakeMayosApi fake = await chatWith(tester, <Map<String, dynamic>>[
        fact('f1', 'You are allergic to peanuts', state: 'asked')
          ..['meals'] = note('If you say yes, I also change your meals.', 'info'),
      ]);
      fake.factMealNotes['yes'] = note('Your meals changed.', 'done', link: 'see');
      fake.factMealNotes['undo'] = note('Your meals are back.', 'info');
      expect(find.text('If you say yes, I also change your meals.'), findsOneWidget);
      expect(find.byKey(const Key('chat_fact_open_meals_f1')), findsNothing);

      await tester.ensureVisible(find.byKey(const Key('chat_fact_yes_f1')));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.tap(find.byKey(const Key('chat_fact_yes_f1')));
      await _pumpUntilFound(tester, find.text('Your meals changed.'));
      expect(find.text('Saved: You are allergic to peanuts'), findsOneWidget);
      expect(find.text('See meals'), findsOneWidget);

      await tester.ensureVisible(find.byKey(const Key('chat_fact_undo_f1')));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.tap(find.byKey(const Key('chat_fact_undo_f1')));
      await _pumpUntilFound(tester, find.text('Your meals are back.'));
      expect(find.text('See meals'), findsNothing);
      expect(fake.factDecisions, <String>['yes f1', 'undo f1']);
    });

    testWidgets('the lines are in Arabic and come back with the history',
        (WidgetTester tester) async {
      final FakeMayosApi fake = _fakePlayer('alice')
        ..chatConsent = true
        ..chatHistory.addAll(<Map<String, dynamic>>[
          <String, dynamic>{'id': 'm1', 'role': 'user', 'content': 'بشتغل بالليل'},
          <String, dynamic>{
            'id': 'm2',
            'role': 'assistant',
            'content': 'تمام',
            'fact_updates': <Map<String, dynamic>>[fact('f1', 'بتشتغل بالليل')],
          },
        ]);
      await _pumpChat(tester, fake,
          store: InMemoryChatCacheStore(), languageCode: 'ar');
      await _pumpUntilFound(tester, find.text('اتحفظ: بتشتغل بالليل'));
      expect(find.text('تراجع'), findsOneWidget);
    });
  });
}

/// Streams a fixed set of byte chunks through the real dio stream path, so a
/// multibyte character split across chunks exercises the streaming decoder.
class _ChunkedBytesAdapter implements HttpClientAdapter {
  _ChunkedBytesAdapter(this._chunks);

  final List<List<int>> _chunks;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    Stream<Uint8List> body() async* {
      for (final List<int> chunk in _chunks) {
        yield Uint8List.fromList(chunk);
      }
    }

    return ResponseBody(
      body(),
      200,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>['text/event-stream'],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
