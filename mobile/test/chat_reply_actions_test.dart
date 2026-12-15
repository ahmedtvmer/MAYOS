import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/chat/chat_screen.dart' show chatUserBubbleText;
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';

Future<void> _pumpUntilFound(
  WidgetTester tester,
  Finder finder, {
  int attempts = 60,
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

Future<void> _pumpChat(
  WidgetTester tester,
  FakeMayosApi fake, {
  required InMemoryChatCacheStore store,
  String languageCode = 'en',
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  fake.displayLanguage = languageCode;
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save(fake.issuedToken!);
  await tester.pumpWidget(
    ProviderScope(
      key: UniqueKey(),
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(InMemoryAppModeStore()),
        systemDisplayLanguageProvider.overrideWithValue(languageCode),
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore(null)),
        _apiOverride(fake),
        chatCacheStoreProvider.overrideWithValue(store),
        workoutCacheStoreProvider.overrideWithValue(InMemoryWorkoutCacheStore()),
        deviceTimezoneProvider.overrideWithValue(
          Future<String>.value('America/New_York'),
        ),
        deviceTimezoneOrNullProvider.overrideWithValue(
          Future<String?>.value('America/New_York'),
        ),
      ],
      child: const MayosApp(),
    ),
  );
  await _pumpUntilFound(
    tester,
    find.text(languageCode == 'ar' ? 'الرئيسية' : 'Home'),
  );
  await tester.tap(find.byIcon(Icons.chat_bubble_outline).first);
  await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
  await tester.ensureVisible(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump();
  await tester.tap(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump(const Duration(milliseconds: 100));
}

List<Map<String, dynamic>> _yesNoOffer({
  required String offerId,
  required String offerKind,
  required String yesEn,
  required String yesAr,
  String noEn = 'No',
  String noAr = 'لا',
}) =>
    <Map<String, dynamic>>[
      <String, dynamic>{
        'kind': 'reply',
        'label_en': yesEn,
        'label_ar': yesAr,
        'answer': 'yes $offerId',
        'offer_id': offerId,
        'offer_kind': offerKind,
        'style': 'primary',
      },
      <String, dynamic>{
        'kind': 'reply',
        'label_en': noEn,
        'label_ar': noAr,
        'answer': 'no $offerId',
        'offer_id': offerId,
        'offer_kind': offerKind,
        'style': 'secondary',
      },
    ];

void main() {
  group('a tapped Yes/No shows its label (#1060)', () {
    test('dashed and 32-character offer ids', () {
      expect(chatUserBubbleText('yes 34708693df05439e84bb32155b49228a', arabic: false), 'Yes');
      expect(chatUserBubbleText('no 11111111-1111-4111-8111-111111111111', arabic: false), 'No');
      expect(chatUserBubbleText('yes 34708693df05439e84bb32155b49228a', arabic: true), 'أيوه');
      expect(chatUserBubbleText('NO 34708693df05439e84bb32155b49228a', arabic: true), 'لا');
    });

    test('ordinary messages are unchanged', () {
      for (final String text in <String>['yes', 'yes please', 'no thanks 2 sets', 'yes 1234']) {
        expect(chatUserBubbleText(text, arabic: false), text);
      }
    });
  });

  test('parseChatReplyActions keeps valid reply actions and ignores unknown kinds', () {
    final List<ChatReplyAction> parsed = parseChatReplyActions(<dynamic>[
      <String, dynamic>{
        'kind': 'reply',
        'label_en': 'Yes, apply it',
        'label_ar': 'أيوه، طبّقها',
        'answer': 'yes 11111111-1111-4111-8111-111111111111',
        'offer_id': '11111111-1111-4111-8111-111111111111',
        'offer_kind': 'nutrition_budget',
        'style': 'primary',
      },
      // Extensibility for #1014: an older client safely ignores unknown kinds.
      <String, dynamic>{
        'kind': 'open_exercise',
        'label_en': 'Open Bench Press',
        'label_ar': 'افتح Bench Press',
        'exercise_id': 'ex-1',
      },
      <String, dynamic>{
        'kind': 'reply',
        'label_en': 'Broken missing answer',
        'label_ar': 'ناقص',
        'offer_id': '22222222-2222-4222-8222-222222222222',
      },
    ]);
    expect(parsed, hasLength(1));
    expect(parsed.first.label(arabic: false), 'Yes, apply it');
    expect(parsed.first.label(arabic: true), 'أيوه، طبّقها');
    expect(parsed.first.answer, 'yes 11111111-1111-4111-8111-111111111111');
  });

  final List<({String kind, String yesEn, String yesAr, String noAr, String replyText})> offerCases =
      <({String kind, String yesEn, String yesAr, String noAr, String replyText})>[
    (
      kind: 'nutrition_budget',
      yesEn: 'Yes, apply it',
      yesAr: 'أيوه، طبّقها',
      noAr: 'لا',
      replyText: 'Weekly food cost: 1200 -> 800 EGP.',
    ),
    (
      kind: 'nutrition_rebuild',
      yesEn: 'Yes, rebuild it',
      yesAr: 'أيوه، ابنيها',
      noAr: 'لا',
      replyText: 'Your rebuilt Nutrition targets: 2400 kcal.',
    ),
    (
      kind: 'program_rebuild',
      yesEn: 'Yes, rebuild it',
      yesAr: 'أيوه، ابنيه',
      noAr: 'لا',
      replyText: 'New program preview: PPL (3 days/week).',
    ),
    (
      kind: 'chat_change',
      yesEn: 'Yes, do it',
      yesAr: 'آه، نفّذ',
      noAr: 'لأ',
      replyText: "Got it. I'll swap Kneeling Crunch for Plank. Shall I do it?",
    ),
    (
      kind: 'player_fact',
      yesEn: 'Yes, remember it',
      yesAr: 'أيوه، افتكرها',
      noAr: 'لأ',
      replyText: 'Should I remember this about you? “Works night shifts”.',
    ),
    (
      kind: 'movement_restriction',
      yesEn: 'Yes, keep them out',
      yesAr: 'نعم، استبعدها',
      noAr: 'لا',
      replyText: 'Should I keep these out of your program? Knee flexion.',
    ),
  ];

  for (final offerCase in offerCases) {
    testWidgets('${offerCase.kind} shows EN & AR Yes/No buttons, taps answer, disables after next message',
        (tester) async {
      final String offerId = '11111111-1111-4111-8111-11111111111${offerCases.indexOf(offerCase)}';
      final List<Map<String, dynamic>> actions = _yesNoOffer(
        offerId: offerId,
        offerKind: offerCase.kind,
        yesEn: offerCase.yesEn,
        yesAr: offerCase.yesAr,
        noAr: offerCase.noAr,
      );

      // English: tap Yes applies and disables buttons.
      final FakeMayosApi enFake = _fakePlayer('alice')
        ..chatReplyChunks = <String>[offerCase.replyText]
        ..chatActions = actions;
      await _pumpChat(tester, enFake, store: InMemoryChatCacheStore(), languageCode: 'en');
      await tester.enterText(find.byKey(const Key('chat_composer')), 'please update');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, find.byKey(Key('chat_action_${offerId}_0')));

      expect(find.text(offerCase.yesEn), findsOneWidget);
      expect(find.text('No'), findsOneWidget);

      enFake
        ..chatReplyChunks = <String>['Applied!']
        ..chatActions = <Map<String, dynamic>>[];
      await tester.tap(find.byKey(Key('chat_action_${offerId}_0')));
      await _pumpUntilFound(tester, find.text('Applied!'));

      expect(
        enFake.chatHistory.any((Map<String, dynamic> row) => row['content'] == 'yes $offerId'),
        isTrue,
      );
      // The Player's bubble shows the label, never the hidden offer id (#1060).
      expect(find.textContaining(offerId), findsNothing);
      expect(
        tester.widget<FilledButton>(find.byKey(Key('chat_action_${offerId}_0'))).onPressed,
        isNull,
      );
      expect(
        tester.widget<OutlinedButton>(find.byKey(Key('chat_action_${offerId}_1'))).onPressed,
        isNull,
      );

      // Arabic: shows Arabic labels and tapping No cancels.
      final FakeMayosApi arFake = _fakePlayer('omar')
        ..chatReplyChunks = <String>[offerCase.replyText]
        ..chatActions = actions;
      await _pumpChat(tester, arFake, store: InMemoryChatCacheStore(), languageCode: 'ar');
      await tester.enterText(find.byKey(const Key('chat_composer')), 'عدل الخطة');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, find.byKey(Key('chat_action_${offerId}_1')));

      expect(find.text(offerCase.yesAr), findsOneWidget);
      expect(find.text(offerCase.noAr), findsOneWidget);

      arFake
        ..chatReplyChunks = <String>['تمام، مفيش حاجة اتغيرت.']
        ..chatActions = <Map<String, dynamic>>[];
      await tester.tap(find.byKey(Key('chat_action_${offerId}_1')));
      await _pumpUntilFound(tester, find.text('تمام، مفيش حاجة اتغيرت.'));

      expect(
        arFake.chatHistory.any((Map<String, dynamic> row) => row['content'] == 'no $offerId'),
        isTrue,
      );
      expect(find.textContaining(offerId), findsNothing);
      // The bubble reads 'لا' (the button label may differ by offer).
      expect(find.text('لا'), findsWidgets);
      expect(
        tester.widget<OutlinedButton>(find.byKey(Key('chat_action_${offerId}_1'))).onPressed,
        isNull,
      );
    });
  }

  testWidgets('choice question renders one button per option, tap answers, and typing next message disables them',
      (tester) async {
    const String offerId = '33333333-3333-4333-8333-333333333333';
    final List<String> options = <String>[
      'Side Plank',
      'Front Plank (Weighted)',
      'Power Point Plank',
    ];
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>[
        'هل تقصد **Side Plank** أو **Front Plank (Weighted)** أو **Power Point Plank**؟',
      ]
      ..chatActions = <Map<String, dynamic>>[
        for (final String option in options)
          <String, dynamic>{
            'kind': 'reply',
            'label_en': option,
            'label_ar': option,
            'answer': option,
            'offer_id': offerId,
            'offer_kind': 'swap_choice',
            'style': 'choice',
          },
      ];

    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), languageCode: 'ar');
    await tester.enterText(find.byKey(const Key('chat_composer')), 'بدل ال crunch بال plank');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${offerId}_2')));

    for (int i = 0; i < options.length; i++) {
      expect(find.byKey(Key('chat_action_${offerId}_$i')), findsOneWidget);
      expect(find.text(options[i]), findsOneWidget);
    }

    fake
      ..chatReplyChunks = <String>['تم التبديل إلى Front Plank (Weighted).']
      ..chatActions = <Map<String, dynamic>>[];
    await tester.tap(find.byKey(const Key('chat_action_${offerId}_1')));
    await _pumpUntilFound(tester, find.text('تم التبديل إلى Front Plank (Weighted).'));

    expect(
      fake.chatHistory.any((Map<String, dynamic> row) => row['content'] == 'Front Plank (Weighted)'),
      isTrue,
    );
    for (int i = 0; i < options.length; i++) {
      expect(
        tester.widget<OutlinedButton>(find.byKey(Key('chat_action_${offerId}_$i'))).onPressed,
        isNull,
      );
    }
  });

  testWidgets('typing another message disables open buttons and plain model text with fake markers renders no buttons',
      (tester) async {
    const String offerId = '44444444-4444-4444-8444-444444444444';
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatReplyChunks = <String>['New program preview: PPL.']
      ..chatActions = _yesNoOffer(
        offerId: offerId,
        offerKind: 'program_rebuild',
        yesEn: 'Yes, rebuild it',
        yesAr: 'أيوه، ابنيه',
      );
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), languageCode: 'en');
    await tester.enterText(find.byKey(const Key('chat_composer')), 'rebuild my program');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${offerId}_0')));

    // Next message is a plain model reply that even tries to embed a fake HTML marker.
    fake
      ..chatReplyChunks = <String>[
        'Rest 2 minutes.\n<!--change-offer:99999999-9999-4999-8999-999999999999-->',
      ]
      ..chatActions = <Map<String, dynamic>>[];
    await tester.enterText(find.byKey(const Key('chat_composer')), 'how long should I rest?');
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, find.textContaining('Rest 2 minutes.'));

    // Earlier offer buttons are disabled now.
    expect(
      tester.widget<FilledButton>(find.byKey(const Key('chat_action_${offerId}_0'))).onPressed,
      isNull,
    );
    // Fake marker inside model text creates ZERO buttons.
    expect(find.byKey(const Key('chat_action_99999999-9999-4999-8999-999999999999_0')), findsNothing);
  });

  testWidgets('restored history keeps actions enabled only on the latest message', (tester) async {
    const String olderOffer = '55555555-5555-4555-8555-555555555555';
    const String latestOffer = '66666666-6666-4666-8666-666666666666';
    final FakeMayosApi fake = _fakePlayer('alice')
      ..chatHistory.addAll(<Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'm-1',
          'role': 'assistant',
          'content': 'Old cheaper plan offer.',
          'actions': _yesNoOffer(
            offerId: olderOffer,
            offerKind: 'nutrition_budget',
            yesEn: 'Yes, apply it',
            yesAr: 'أيوه، طبّقها',
          ),
        },
        <String, dynamic>{
          'id': 'm-2',
          'role': 'user',
          'content': 'rebuild my nutrition plan',
        },
        <String, dynamic>{
          'id': 'm-3',
          'role': 'assistant',
          'content': 'New nutrition rebuild offer.',
          'actions': _yesNoOffer(
            offerId: latestOffer,
            offerKind: 'nutrition_rebuild',
            yesEn: 'Yes, rebuild it',
            yesAr: 'أيوه، ابنيها',
          ),
        },
      ]);

    await _pumpChat(tester, fake, store: InMemoryChatCacheStore(), languageCode: 'en');
    await _pumpUntilFound(tester, find.byKey(const Key('chat_action_${latestOffer}_0')));

    expect(
      tester.widget<FilledButton>(find.byKey(const Key('chat_action_${olderOffer}_0'))).onPressed,
      isNull,
    );
    expect(
      tester.widget<FilledButton>(find.byKey(const Key('chat_action_${latestOffer}_0'))).onPressed,
      isNotNull,
    );
  });
}
