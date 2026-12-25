import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:image/image.dart' as img;
import 'package:image_picker/image_picker.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/chat_models.dart';
import 'package:mayos_mobile/src/core/chat_storage.dart';
import 'package:mayos_mobile/src/core/display_language/catalog.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/device_timezone.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/chat/chat_photo.dart';
import 'package:mayos_mobile/src/features/player/chat/chat_photo_proposal_card.dart';
import 'package:mayos_mobile/src/features/player/workout/workout_share_card.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_api_adapter.dart';
import 'support/fake_mayos_api.dart';

/// Pumps finite frames until [finder] matches, then a few more so transitions
/// settle without relying on `pumpAndSettle` (indeterminate spinners never settle).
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

/// A picker that always hands back one small JPEG, whatever source is chosen.
Override _pickerOverride() => workoutImagePickerProvider.overrideWithValue(
      (ImageSource source) async =>
          XFile.fromData(_testJpeg(), mimeType: 'image/jpeg'),
    );

/// Prepares photos synchronously inside the fake-time zone. The worker is
/// pure Dart and the test photos are tiny, so this is deterministic without
/// `tester.runAsync`; the real isolate path stays covered by the plain test
/// for `prepareChatPhoto`.
Override _preparerOverride() => chatPhotoPreparerProvider.overrideWithValue(
      (Uint8List bytes, {required int maxPhotoBytes}) async =>
          prepareChatPhotoNow(bytes, maxPhotoBytes: maxPhotoBytes),
    );

FakeMayosApi _fakePlayer(String username) {
  final FakeMayosApi fake = FakeMayosApi();
  fake.issuedToken = 'token-$username';
  fake.currentUsername = username;
  fake.tokenValid = true;
  fake.profileExists = true;
  fake.recoveryEmail = '$username@example.com';
  return fake;
}

Uint8List _testJpeg({
  int width = 64,
  int height = 64,
  int quality = 80,
  bool exif = false,
}) {
  final img.Image image = img.Image(width: width, height: height);
  image.clear(img.ColorRgb8(30, 90, 160));
  if (exif) {
    image.exif.imageIfd['MAKE'] = 'MAYOS';
    image.exif.imageIfd['Model'] = 'Test Camera';
    image.exif.imageIfd['DateTime'] = '2026:12:03 10:00:00';
    image.exif.gpsIfd[2] = img.IfdValueRational(30, 1);
  }
  return img.JpegEncoder(quality: quality).encode(image);
}

Future<void> _pumpChat(
  WidgetTester tester,
  FakeMayosApi fake, {
  required InMemoryChatCacheStore store,
  Key? scopeKey,
  List<Override>? extraOverrides,
  String languageCode = 'en',
}) async {
  fake.displayLanguage = languageCode;
  await _pumpHome(
    tester,
    fake,
    chatCache: store,
    scopeKey: scopeKey,
    extraOverrides: extraOverrides,
  );
  await tester.tap(find.byIcon(Icons.chat_bubble_outline).first);
  await _pumpUntilFound(tester, find.byKey(const Key('chat_composer')));
}

/// Pumps the app to the player home screen.
Future<void> _pumpHome(
  WidgetTester tester,
  FakeMayosApi fake, {
  InMemoryChatCacheStore? chatCache,
  Key? scopeKey,
  List<Override>? extraOverrides,
  String languageCode = 'en',
}) async {
  tester.view.physicalSize = const Size(1080, 2400);
  tester.view.devicePixelRatio = 2.0;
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
        themeModeStoreProvider.overrideWithValue(InMemoryThemeModeStore(null)),
        _apiOverride(fake),
        chatCacheStoreProvider.overrideWithValue(
          chatCache ?? InMemoryChatCacheStore(),
        ),
        workoutCacheStoreProvider.overrideWithValue(
          InMemoryWorkoutCacheStore(),
        ),
        deviceTimezoneProvider.overrideWithValue(
          Future<String>.value('America/New_York'),
        ),
        deviceTimezoneOrNullProvider.overrideWithValue(
          Future<String?>.value('America/New_York'),
        ),
        if (extraOverrides != null) ...extraOverrides,
      ],
      child: const MayosApp(),
    ),
  );
  await _pumpUntilFound(
    tester,
    find.text(languageCode == 'ar' ? 'الرئيسية' : 'Home'),
  );
}

Future<void> _acceptDisclosure(WidgetTester tester) async {
  await tester.ensureVisible(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump();
  await tester.tap(find.byKey(const Key('chat_disclosure_accept')));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 100));
}

Future<void> _pickPhoto(WidgetTester tester) async {
  await tester.tap(find.byKey(const Key('chat_photos_button')));
  await _pumpUntilFound(
    tester,
    find.byKey(const Key('chat_photo_source_camera')),
  );
  await tester.tap(find.byKey(const Key('chat_photo_source_camera')));
  await _pumpUntilFound(tester, find.byKey(const Key('chat_pending_photos')));
}

/// Assistant replies render through Markdown; match their rich text.
Finder _reply(String text) => find.textContaining(text, findRichText: true);

/// Placeholder chips carry per-photo keys (`chat_photo_chip_0`, `_1`, ...).
final Finder _photoChips = find.byWidgetPredicate(
  (Widget widget) =>
      widget.key is ValueKey<String> &&
      (widget.key! as ValueKey<String>).value.startsWith('chat_photo_chip_'),
);

void main() {
  test('chat photo copy is bilingual', () {
    const MayosCopy english = MayosCopy('en');
    const MayosCopy arabic = MayosCopy('ar');
    expect(english.chatAddPhotos, 'Add photos');
    expect(arabic.chatAddPhotos, isNotEmpty);
    expect(english.chatPhotoCamera, 'Camera');
    expect(english.chatPhotoGallery, 'Gallery');
    expect(english.chatRemovePhoto, 'Remove photo');
    expect(english.chatPhoto, 'Photo');
    expect(arabic.chatPhoto, 'صورة');
    expect(english.chatPhotoUnsupported, isNotEmpty);
    expect(arabic.chatPhotoUnsupported, isNotEmpty);
    expect(english.chatPhotoTooLarge, isNotEmpty);
    expect(arabic.chatPhotoTooLarge, isNotEmpty);
  });

  test('resize caps the longest side at 1280 and emits a JPEG', () async {
    final Uint8List input = _testJpeg(width: 3000, height: 2000, quality: 50);
    final ChatPhotoPreparationResult result = prepareChatPhotoNow(
      input,
      maxPhotoBytes: 10 << 20,
    );
    expect(result.status, ChatPhotoPreparationStatus.ready);
    final ChatPhoto photo = result.photo!;
    // JPEG magic bytes: SOI followed by APP0/JFIF.
    expect(photo.mediaType, 'image/jpeg');
    expect(photo.bytes[0], 0xFF);
    expect(photo.bytes[1], 0xD8);
    final img.Image decoded = img.decodeImage(photo.bytes)!;
    expect(math.max(decoded.width, decoded.height), 1280);
    expect(decoded.width <= 1280, isTrue);
    expect(decoded.height <= 1280, isTrue);
  });

  test('preparing a photo strips its EXIF and location metadata', () async {
    final Uint8List input = _testJpeg(exif: true);
    // The fixture really carries EXIF, so the assertion below is meaningful.
    final img.Image inputDecoded = img.decodeImage(input)!;
    expect(inputDecoded.exif.isEmpty, isFalse);

    final ChatPhotoPreparationResult result = prepareChatPhotoNow(
      input,
      maxPhotoBytes: 10 << 20,
    );
    expect(result.status, ChatPhotoPreparationStatus.ready);
    final img.Image output = img.decodeImage(result.photo!.bytes)!;
    expect(output.exif.isEmpty, isTrue);
  });

  test('photos that cannot be decoded or never fit are refused', () async {
    final ChatPhotoPreparationResult undecodable = prepareChatPhotoNow(
      Uint8List.fromList(<int>[1, 2, 3]),
      maxPhotoBytes: 10 << 20,
    );
    expect(undecodable.status, ChatPhotoPreparationStatus.undecodable);

    final ChatPhotoPreparationResult tooLarge = prepareChatPhotoNow(
      _testJpeg(quality: 100),
      maxPhotoBytes: 8,
    );
    expect(tooLarge.status, ChatPhotoPreparationStatus.tooLarge);
  });

  test('prepareChatPhoto still prepares through its compute isolate', () async {
    final ChatPhotoPreparationResult result = await prepareChatPhoto(
      _testJpeg(),
      maxPhotoBytes: 10 << 20,
    );
    expect(result.status, ChatPhotoPreparationStatus.ready);
    expect(img.decodeImage(result.photo!.bytes), isNotNull);
  });

  testWidgets(
    'no photo button when capabilities are off, failing, or malformed',
    (tester) async {
      final List<void Function(FakeMayosApi fake)> cases =
          <void Function(FakeMayosApi fake)>[
        // The service has no capabilities route (404).
        (FakeMayosApi fake) => fake.chatCapabilitiesBody = null,
        // The service errors.
        (FakeMayosApi fake) => fake.chatCapabilitiesFails = true,
        // The service answers a malformed body.
        (FakeMayosApi fake) =>
            fake.chatCapabilitiesBody = <String, dynamic>{'unexpected': true},
      ];
      for (int i = 0; i < cases.length; i++) {
        final FakeMayosApi fake = _fakePlayer('caps-off-$i');
        cases[i](fake);
        await _pumpChat(
          tester,
          fake,
          store: InMemoryChatCacheStore(),
          scopeKey: UniqueKey(),
          extraOverrides: <Override>[],
        );
        await _acceptDisclosure(tester);
        await tester.pump(const Duration(milliseconds: 300));
        expect(
          find.byKey(const Key('chat_photos_button')),
          findsNothing,
          reason: 'capabilities case $i',
        );
        await tester.pumpWidget(const SizedBox());
      }
    },
  );

  testWidgets(
    'photo button appears, stages a thumbnail, removes it, and disables at the limit',
    (tester) async {
      final FakeMayosApi fake = _fakePlayer('caps-on')
        ..chatCapabilitiesBody = <String, dynamic>{
          'photos': true,
          'max_photos': 1,
          'max_photo_bytes': 500000,
        };
      await _pumpChat(
        tester,
        fake,
        store: InMemoryChatCacheStore(),
        extraOverrides: <Override>[_pickerOverride(), _preparerOverride()],
      );
      await _acceptDisclosure(tester);

      final Finder button = find.byKey(const Key('chat_photos_button'));
      expect(tester.widget<IconButton>(button).onPressed, isNotNull);

      await _pickPhoto(tester);
      expect(find.byKey(const Key('chat_pending_photo_0')), findsOneWidget);
      // One photo is the limit (max_photos = 1): the button disables.
      expect(tester.widget<IconButton>(button).onPressed, isNull);

      await tester.tap(find.byKey(const Key('chat_pending_photo_remove_0')));
      await tester.pump();
      expect(find.byKey(const Key('chat_pending_photos')), findsNothing);
      expect(tester.widget<IconButton>(button).onPressed, isNotNull);
    },
  );

  testWidgets(
    'a photo-only send posts images with base64 JPEG and empty content',
    (tester) async {
      final FakeMayosApi fake = _fakePlayer('photo-send');
      await _pumpChat(
        tester,
        fake,
        store: InMemoryChatCacheStore(),
        extraOverrides: <Override>[_pickerOverride(), _preparerOverride()],
      );
      await _acceptDisclosure(tester);

      await _pickPhoto(tester);
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, _reply('Keep your'));

      final FakeRequest request = fake.adapter.requests.lastWhere(
        (FakeRequest request) => request.path == '/chat/messages',
      );
      expect(request.body['content'], '');
      final List<dynamic> images = request.body['images'] as List<dynamic>;
      expect(images, hasLength(1));
      expect(images.single['media_type'], 'image/jpeg');
      expect(
        img.decodeImage(base64Decode(images.single['data'] as String)),
        isNotNull,
      );

      // The staged thumbnails cleared once the send started, and the user
      // bubble shows the photo it sent.
      expect(find.byKey(const Key('chat_pending_photos')), findsNothing);
      expect(_photoChips, findsNothing);
      expect(find.byType(Image), findsWidgets);
    },
  );

  testWidgets('a text-only send has no images key', (tester) async {
    final FakeMayosApi fake = _fakePlayer('text-send');
    await _pumpChat(
      tester,
      fake,
      store: InMemoryChatCacheStore(),
      extraOverrides: <Override>[_pickerOverride()],
    );
    await _acceptDisclosure(tester);

    await tester.enterText(
      find.byKey(const Key('chat_composer')),
      'Cue my bench?',
    );
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(tester, _reply('Keep your'));

    final FakeRequest request = fake.adapter.requests.lastWhere(
      (FakeRequest request) => request.path == '/chat/messages',
    );
    expect(request.body['content'], 'Cue my bench?');
    expect(request.body.containsKey('images'), isFalse);
  });

  testWidgets('a failed send keeps the photos for retry', (tester) async {
    final FakeMayosApi fake = _fakePlayer('photo-retry')..chatSendError = true;
    await _pumpChat(
      tester,
      fake,
      store: InMemoryChatCacheStore(),
      extraOverrides: <Override>[_pickerOverride(), _preparerOverride()],
    );
    await _acceptDisclosure(tester);

    await _pickPhoto(tester);
    await tester.tap(find.byKey(const Key('chat_send')));
    await _pumpUntilFound(
      tester,
      find.text('The assistant is temporarily unavailable.'),
    );
    expect(find.byKey(const Key('chat_send_error')), findsOneWidget);

    fake.chatSendError = false;
    await tester.tap(find.byKey(const Key('chat_retry')));
    await _pumpUntilFound(tester, _reply('Keep your'));
    expect(find.byKey(const Key('chat_send_error')), findsNothing);

    final List<FakeRequest> sends = fake.adapter.requests
        .where((FakeRequest request) => request.path == '/chat/messages')
        .toList();
    expect(sends, hasLength(2));
    for (final FakeRequest send in sends) {
      expect(send.body['content'], '');
      final List<dynamic> images = send.body['images'] as List<dynamic>;
      expect(images, hasLength(1));
      expect(
        img.decodeImage(base64Decode(images.single['data'] as String)),
        isNotNull,
      );
    }

    // Let dio's stream receive-timeout watchdog drain before teardown.
    await tester.pump(const Duration(seconds: 31));
  });

  testWidgets('history photo_count renders placeholder chips', (tester) async {
    final FakeMayosApi fake = _fakePlayer('photo-history');
    fake.chatHistory.addAll(<Map<String, dynamic>>[
      <String, dynamic>{
        'id': 'u1',
        'role': 'user',
        'content': 'How is this meal?',
        'created_at': '2026-12-01T10:00:00Z',
        'photo_count': 2,
      },
      <String, dynamic>{
        'id': 'a1',
        'role': 'assistant',
        'content': 'Keep your elbows tucked.',
        'created_at': '2026-12-01T10:01:00Z',
      },
    ]);
    await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
    expect(_photoChips, findsNWidgets(2));
    expect(find.text('Photo'), findsNWidgets(2));
  });

  group('photo proposal cards (#901 §3)', () {
    Future<void> sendForCards(WidgetTester tester, FakeMayosApi fake) async {
      await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
      await _acceptDisclosure(tester);
      await tester.enterText(find.byKey(const Key('chat_composer')), 'log this');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, find.byKey(const Key('photo_proposal_save')));
    }

    Future<void> tapVisible(WidgetTester tester, Key key) async {
      await tester.ensureVisible(find.byKey(key));
      await tester.pump();
      await tester.tap(find.byKey(key));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
    }

    test('unknown kinds and malformed proposals are dropped', () {
      expect(
        parseChatPhotoProposals(<dynamic>[
          <String, dynamic>{'id': 'a', 'kind': 'food', 'items': <dynamic>[]},
          <String, dynamic>{'id': 'b', 'kind': 'selfie'},
          <String, dynamic>{'kind': 'cardio'},
          'nonsense',
        ]).map((Map<String, dynamic> p) => p['id']),
        <String>['a'],
      );
      expect(parseChatPhotoProposals(null), isEmpty);
    });

    testWidgets('a food card saves only the edited, confirmed values',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-food')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-food',
            'kind': 'food',
            'items': <dynamic>[
              <String, dynamic>{
                'name': 'Koshari', 'grams': 350, 'energy_kcal': 560,
                'protein_g': 17, 'carbohydrate_g': 98, 'fat_g': 11,
              },
            ],
          },
        ];
      await sendForCards(tester, fake);
      expect(find.byKey(const Key('chat_photo_proposal_p-food')), findsOneWidget);
      expect(fake.chatFoodItemRequests, isEmpty);

      await tester.enterText(
          find.byKey(const Key('photo_proposal_food_0_energy_kcal')), '600');
      await tapVisible(tester, const Key('photo_proposal_meal_lunch'));
      await tapVisible(tester, const Key('photo_proposal_save'));
      await _pumpUntilFound(tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.chatFoodItemRequests, hasLength(1));
      final Map<String, dynamic> body = fake.chatFoodItemRequests.single;
      expect(body['meal_label'], 'lunch');
      expect(body['items'], <dynamic>[
        <String, dynamic>{
          'name': 'Koshari', 'energy_kcal': 600.0, 'protein_g': 17.0,
          'carbohydrate_g': 98.0, 'fat_g': 11.0,
        },
      ]);
      expect(find.byKey(const Key('photo_proposal_save')), findsNothing);
    });

    Map<String, dynamic> eggsCard() => <String, dynamic>{
          'id': 'p-eggs',
          'kind': 'food',
          'items': <dynamic>[
            <String, dynamic>{
              'name': 'Boiled egg', 'grams': 100, 'energy_kcal': 143,
              'protein_g': 12.4, 'carbohydrate_g': 1, 'fat_g': 10,
            },
          ],
        };

    testWidgets('a typed short yes saves an unedited food card (#1053)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-typed-yes')
        ..chatPhotoProposals = <Map<String, dynamic>>[eggsCard()];
      await sendForCards(tester, fake);
      fake.chatPhotoProposals = <Map<String, dynamic>>[];

      await tester.enterText(find.byKey(const Key('chat_composer')), 'تمام سجله');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.chatFoodItemRequests, hasLength(1));
      expect((fake.chatFoodItemRequests.single['items'] as List<dynamic>).single['name'],
          'Boiled egg');
    });

    testWidgets('a typed yes does not save an edited food card (#1053)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-typed-yes-edited')
        ..chatPhotoProposals = <Map<String, dynamic>>[eggsCard()];
      await sendForCards(tester, fake);
      fake.chatPhotoProposals = <Map<String, dynamic>>[];
      await tester.enterText(
          find.byKey(const Key('photo_proposal_food_0_energy_kcal')), '200');

      await tester.enterText(find.byKey(const Key('chat_composer')), 'i confirm');
      await tester.tap(find.byKey(const Key('chat_send')));
      await tester.pump(const Duration(milliseconds: 500));

      expect(fake.chatFoodItemRequests, isEmpty);
      expect(find.byKey(const Key('photo_proposal_save')), findsOneWidget);
    });

    test('short confirmations are recognised; questions are not (#1053)', () {
      for (final String text in <String>['yes', 'i confirm', 'تمام سجله', 'ايوه', 'log it', 'save it', 'tamam']) {
        expect(isFoodCardConfirmation(text), isTrue, reason: text);
      }
      for (final String text in <String>['it', 'yes but make it 3 eggs', 'هو الفول بكام؟', 'i', '']) {
        expect(isFoodCardConfirmation(text), isFalse, reason: text);
      }
    });

    testWidgets('declining a card saves nothing', (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-decline')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-body',
            'kind': 'body_composition',
            'test_date': '2026-11-30',
            'weight_kg': 82.4,
          },
        ];
      await sendForCards(tester, fake);

      await tapVisible(tester, const Key('photo_proposal_decline'));

      expect(find.byKey(const Key('photo_proposal_declined')), findsOneWidget);
      expect(fake.bodyCompositionTests, isEmpty);
      expect(fake.chatFoodItemRequests, isEmpty);
    });

    testWidgets('a body composition card saves the edited test', (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-body')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-body',
            'kind': 'body_composition',
            'test_date': '2026-11-30',
            'weight_kg': 82.4,
            'skeletal_muscle_kg': 37.1,
            'body_fat_pct': 18.4,
            'bmr_kcal': 1822,
          },
        ];
      await sendForCards(tester, fake);

      await tester.enterText(
          find.byKey(const Key('photo_proposal_weight_kg')), '82.9');
      await tapVisible(tester, const Key('photo_proposal_save'));
      await _pumpUntilFound(tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.bodyCompositionTests, hasLength(1));
      final Map<String, dynamic> test = fake.bodyCompositionTests.single;
      expect(test['test_date'], '2026-11-30');
      expect(test['weight_kg'], 82.9);
      expect(test['skeletal_muscle_kg'], 37.1);
      expect(test['bmr_kcal'], 1822);
      expect(test.containsKey('body_fat_kg'), isTrue);
      expect(test['body_fat_kg'], isNull);
    });

    testWidgets('sets need a workout in progress before they can be added',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-sets')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-sets',
            'kind': 'sets',
            'exercises': <dynamic>[
              <String, dynamic>{
                'read_name': 'Bench Press', 'exercise_id': 'bp',
                'exercise_name': 'Barbell Bench Press',
                'sets': <dynamic>[<String, dynamic>{'weight_kg': 80, 'reps': 8}],
              },
            ],
          },
        ];
      await sendForCards(tester, fake);

      expect(find.byKey(const Key('photo_proposal_no_workout')), findsOneWidget);
      expect(
        tester.widget<FilledButton>(find.byKey(const Key('photo_proposal_save'))).onPressed,
        isNull,
      );
      expect(find.text('Barbell Bench Press'), findsOneWidget);
    });

    testWidgets('cards are transient: a restored history has none', (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-history');
      fake.chatHistory.add(<String, dynamic>{
        'id': 'a1', 'role': 'assistant', 'content': 'Here is what I read.',
        'created_at': '2026-12-01T10:01:00Z',
        'photo_proposals': <dynamic>[
          <String, dynamic>{'id': 'x', 'kind': 'cardio', 'minutes': 20},
        ],
      });
      await _pumpChat(tester, fake, store: InMemoryChatCacheStore());
      expect(find.byKey(const Key('chat_photo_proposal_x')), findsNothing);
    });

    testWidgets(
        'a library food card shows its usual portion, rescales on grams edit, and saves only on confirm (#1010)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-food-library')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-koshari',
            'kind': 'food',
            'items': <dynamic>[
              <String, dynamic>{
                'name': 'Koshari',
                'grams': 350,
                'portion_label': 'plate',
                'energy_kcal': 539,
                'protein_g': 17.15,
                'carbohydrate_g': 97.3,
                'fat_g': 9.1,
                'source': 'library',
                'food_id': 'mayos:koshari',
                'nutrients_per_100g': <String, dynamic>{
                  'energy_kcal': 154,
                  'protein_g': 4.9,
                  'carbohydrate_g': 27.8,
                  'fat_g': 2.6,
                },
              },
            ],
          },
        ];
      await sendForCards(tester, fake);

      final String? sourceCaption = tester
          .widget<Text>(find.byKey(const Key('photo_proposal_food_0_source')))
          .data;
      expect(sourceCaption, contains('MAYOS Food library'));
      expect(sourceCaption, contains('Usual portion: plate'));
      expect(fake.chatFoodItemRequests, isEmpty);

      await tester.enterText(
          find.byKey(const Key('photo_proposal_food_0_grams')), '200');
      await tester.pump();

      await tapVisible(tester, const Key('photo_proposal_meal_dinner'));
      await tapVisible(tester, const Key('photo_proposal_save'));
      await _pumpUntilFound(tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.chatFoodItemRequests, hasLength(1));
      final Map<String, dynamic> body = fake.chatFoodItemRequests.single;
      expect(body['meal_label'], 'dinner');
      expect(body['items'], <dynamic>[
        <String, dynamic>{
          'name': 'Koshari',
          'energy_kcal': 308.0,
          'protein_g': 9.8,
          'carbohydrate_g': 55.6,
          'fat_g': 5.2,
        },
      ]);
    });

    testWidgets(
        'an estimate food card is labelled as an estimate and saves nothing on decline (#1010)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-food-estimate')
        ..chatPhotoProposals = <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'p-est',
            'kind': 'food',
            'items': <dynamic>[
              <String, dynamic>{
                'name': 'Dragon fruit smoothie',
                'grams': 250,
                'energy_kcal': 210,
                'protein_g': 4,
                'carbohydrate_g': 45,
                'fat_g': 2,
                'source': 'estimate',
              },
            ],
          },
        ];
      await sendForCards(tester, fake);

      final String? sourceCaption = tester
          .widget<Text>(find.byKey(const Key('photo_proposal_food_0_source')))
          .data;
      expect(sourceCaption, 'Estimate');
      expect(fake.chatFoodItemRequests, isEmpty);

      await tapVisible(tester, const Key('photo_proposal_decline'));
      expect(find.byKey(const Key('photo_proposal_declined')), findsOneWidget);
      expect(fake.chatFoodItemRequests, isEmpty);
    });

    for (final ({String lang, String name, String outcome}) tc
        in <({String lang, String name, String outcome})>[
      (
        lang: 'en',
        name: 'Boiled egg',
        outcome: "Saved ✓ Boiled egg is in today's Food log (≈ 143 kcal).",
      ),
      (
        lang: 'ar',
        name: 'بيض مسلوق',
        outcome: 'اتسجّل ✓ بيض مسلوق في سجل أكل النهارده (≈ 143 kcal).',
      ),
    ]) {
      testWidgets(
          'tapping Save on a food card sends card_tap true and shows chat_message once (${tc.lang}, #1107)',
          (tester) async {
        final FakeMayosApi fake = _fakePlayer('card-food-tap-${tc.lang}')
          ..chatPhotoProposals = <Map<String, dynamic>>[
            <String, dynamic>{
              'id': 'p-food-tap',
              'kind': 'food',
              'items': <dynamic>[
                <String, dynamic>{
                  'name': tc.name,
                  'grams': 100,
                  'energy_kcal': 143,
                  'protein_g': 12.6,
                  'source': 'library',
                },
              ],
            },
          ]
          ..chatFoodItemsMessage = tc.outcome;
        final InMemoryChatCacheStore store = InMemoryChatCacheStore();
        await _pumpChat(tester, fake, store: store, languageCode: tc.lang);
        await _acceptDisclosure(tester);
        await tester.enterText(
            find.byKey(const Key('chat_composer')), 'log this');
        await tester.tap(find.byKey(const Key('chat_send')));
        await _pumpUntilFound(
            tester, find.byKey(const Key('photo_proposal_save')));
        fake.chatPhotoProposals = <Map<String, dynamic>>[];

        await tapVisible(tester, const Key('photo_proposal_save'));
        await _pumpUntilFound(
            tester, find.textContaining(tc.outcome, findRichText: true));

        expect(fake.chatFoodItemRequests, hasLength(1));
        expect(fake.chatFoodItemRequests.single['card_tap'], isTrue);
        expect(find.textContaining(tc.outcome, findRichText: true),
            findsOneWidget);

        // Reloading history does not duplicate the outcome line.
        await _pumpChat(
          tester,
          fake,
          store: store,
          languageCode: tc.lang,
          scopeKey: UniqueKey(),
        );
        await _pumpUntilFound(
            tester, find.textContaining(tc.outcome, findRichText: true));
        expect(find.textContaining(tc.outcome, findRichText: true),
            findsOneWidget);
      });
    }

    testWidgets(
        'typed yes saving a food card omits card_tap and adds no local card message (#1107)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-food-typed-no-flag')
        ..chatPhotoProposals = <Map<String, dynamic>>[eggsCard()]
        ..chatFoodItemsMessage =
            "Saved ✓ Boiled egg is in today's Food log (≈ 143 kcal).";
      await sendForCards(tester, fake);
      fake.chatPhotoProposals = <Map<String, dynamic>>[];

      await tester.enterText(find.byKey(const Key('chat_composer')), 'yes');
      await tester.tap(find.byKey(const Key('chat_send')));
      await _pumpUntilFound(
          tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.chatFoodItemRequests, hasLength(1));
      expect(fake.chatFoodItemRequests.single.containsKey('card_tap'), isFalse);
      expect(
        find.textContaining(
          "Saved ✓ Boiled egg is in today's Food log (≈ 143 kcal).",
          findRichText: true,
        ),
        findsNothing,
      );
    });

    for (final ({String lang, String outcome}) tc
        in <({String lang, String outcome})>[
      (
        lang: 'en',
        outcome: 'Saved ✓ your body composition test is in Progress.',
      ),
      (
        lang: 'ar',
        outcome: 'اتسجّل ✓ نتيجة قياس الجسم بتاعتك بقت في التقدّم.',
      ),
    ]) {
      testWidgets(
          'tapping Save on a body composition card sends card_tap true and shows chat_message once (${tc.lang}, #1107)',
          (tester) async {
        final FakeMayosApi fake = _fakePlayer('card-body-tap-${tc.lang}')
          ..chatPhotoProposals = <Map<String, dynamic>>[
            <String, dynamic>{
              'id': 'p-body-tap',
              'kind': 'body_composition',
              'test_date': '2026-11-30',
              'weight_kg': 82.4,
            },
          ]
          ..bodyCompositionChatMessage = tc.outcome;
        final InMemoryChatCacheStore store = InMemoryChatCacheStore();
        await _pumpChat(tester, fake, store: store, languageCode: tc.lang);
        await _acceptDisclosure(tester);
        await tester.enterText(
            find.byKey(const Key('chat_composer')), 'inbody');
        await tester.tap(find.byKey(const Key('chat_send')));
        await _pumpUntilFound(
            tester, find.byKey(const Key('photo_proposal_save')));
        fake.chatPhotoProposals = <Map<String, dynamic>>[];

        await tapVisible(tester, const Key('photo_proposal_save'));
        await _pumpUntilFound(
            tester, find.textContaining(tc.outcome, findRichText: true));

        expect(fake.bodyCompositionRequests, hasLength(1));
        expect(fake.bodyCompositionRequests.single['card_tap'], isTrue);
        expect(find.textContaining(tc.outcome, findRichText: true),
            findsOneWidget);

        await _pumpChat(
          tester,
          fake,
          store: store,
          languageCode: tc.lang,
          scopeKey: UniqueKey(),
        );
        await _pumpUntilFound(
            tester, find.textContaining(tc.outcome, findRichText: true));
        expect(find.textContaining(tc.outcome, findRichText: true),
            findsOneWidget);
      });
    }

    testWidgets(
        'food and body composition responses without chat_message add no extra message (#1107)',
        (tester) async {
      final FakeMayosApi fake = _fakePlayer('card-no-chat-message')
        ..chatPhotoProposals = <Map<String, dynamic>>[eggsCard()]
        ..chatFoodItemsMessage = null;
      await sendForCards(tester, fake);
      fake.chatPhotoProposals = <Map<String, dynamic>>[];

      await tapVisible(tester, const Key('photo_proposal_save'));
      await _pumpUntilFound(
          tester, find.byKey(const Key('photo_proposal_saved')));

      expect(fake.chatFoodItemRequests.single['card_tap'], isTrue);
      expect(find.textContaining('Saved ✓', findRichText: true), findsNothing);
    });
  });
}
