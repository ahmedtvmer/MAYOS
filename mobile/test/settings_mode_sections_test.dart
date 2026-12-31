import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/display_language/catalog.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/shared/mode_switch.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/fake_mayos_api.dart';
import 'support/fake_api_adapter.dart';
import 'package:mayos_mobile/src/features/settings/assistant_talk_screen.dart';
import 'package:mayos_mobile/src/features/settings/push_settings_card.dart';

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int i = 0; i < 40; i++) {
    if (finder.evaluate().isNotEmpty) {
      for (int j = 0; j < 4; j++) {
        await tester.pump(const Duration(milliseconds: 100));
      }
      return;
    }
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> _openSettings(
  WidgetTester tester, {
  String displayLanguage = 'en',
}) async {
  if (find.byIcon(Icons.settings_outlined).evaluate().isNotEmpty) {
    await tester.tap(find.byIcon(Icons.settings_outlined));
  } else {
    await tester.tap(find.byType(ModeAvatarButton));
    final Finder settingsLabel =
        find.text(displayLanguage == 'ar' ? 'الإعدادات' : 'Settings');
    await _pumpUntilFound(tester, settingsLabel);
    await tester.tap(settingsLabel);
  }
  await _pumpUntilFound(
    tester,
    find.text(displayLanguage == 'ar' ? 'المظهر' : 'Appearance'),
  );
}

/// Scrolls the merged "How the assistant talks to you" page (#1023).
Future<void> _scrollTalkPage(WidgetTester tester, Finder target) async {
  await _pumpUntilFound(tester, find.byKey(AssistantTalkScreen.surfaceKey));
  for (int i = 0; i < 20 && target.evaluate().isEmpty; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
  await tester.scrollUntilVisible(
    target,
    250,
    scrollable: find
        .descendant(
          of: find.byKey(AssistantTalkScreen.surfaceKey),
          matching: find.byType(Scrollable),
        )
        .first,
  );
}

Future<void> _expectVisible(
  WidgetTester tester,
  String label,
) async {
  final Finder text = find.text(label);
  if (text.evaluate().isEmpty) {
    await tester.scrollUntilVisible(
      text,
      250,
      scrollable: find.byType(Scrollable).first,
    );
  }
  if (text.evaluate().isNotEmpty) {
    await tester.ensureVisible(text.first);
    await tester.pump();
  }
  expect(text, findsWidgets);
}

Future<void> _pumpApp(
  WidgetTester tester, {
  required AppMode mode,
  required Size size,
  bool coachCapability = true,
  bool playerCapability = true,
  String displayLanguage = 'en',
  FakeMayosApi? fakeApi,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

  final FakeMayosApi fake = fakeApi ?? FakeMayosApi();
  fake
    ..issuedToken = 'token-alice'
    ..currentUsername = 'alice'
    ..tokenValid = true
    ..coach = coachCapability
    ..playerCapability = playerCapability
    ..profileExists = true
    ..displayLanguage = displayLanguage
    ..recoveryEmail = 'alice@example.com';
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('token-alice');
  await tester.pumpWidget(
    ProviderScope(
      overrides: <Override>[
        tokenStoreProvider.overrideWithValue(tokens),
        appModeStoreProvider.overrideWithValue(
          InMemoryAppModeStore(<String, AppMode>{'account-alice': mode}),
        ),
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
    tester,
    mode == AppMode.coach
        ? find.byKey(const Key('mode_avatar_button'))
        : find.byIcon(Icons.settings_outlined),
  );
  await _openSettings(tester, displayLanguage: displayLanguage);
}

void main() {
  for (final AppMode mode in <AppMode>[AppMode.player, AppMode.coach]) {
    for (final String language in <String>['en', 'ar']) {
      testWidgets('Settings has no product analytics section in $mode/$language',
          (WidgetTester tester) async {
        final FakeMayosApi fake = FakeMayosApi()..analyticsAllowed = false;
        await _pumpApp(tester,
            mode: mode,
            size: const Size(390, 844),
            displayLanguage: language,
            fakeApi: fake);
        final Finder scrollable = find.byType(Scrollable).first;
        for (int step = 0; step < 20; step++) {
          expect(find.byKey(const Key('analytics_preference_switch')), findsNothing);
          expect(find.text('Product analytics'), findsNothing);
          expect(find.text('تحليلات المنتج'), findsNothing);
          expect(find.text('Allow product analytics'), findsNothing);
          expect(find.text('السماح بتحليلات المنتج'), findsNothing);
          await tester.drag(scrollable, const Offset(0, -300));
          await tester.pump(const Duration(milliseconds: 100));
        }
        expect(fake.analyticsAllowed, isFalse);
        expect(fake.adapter.requests.where((FakeRequest request) =>
            request.path == '/auth/analytics-preference'), isEmpty);
      });
    }
  }

  testWidgets('Settings shows linked Google email and product opt-in in English',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..googleEmail = 'lifter@gmail.com';
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'Connected Google account');
    await _expectVisible(tester, 'lifter@gmail.com');
    await _expectVisible(tester, 'Product emails');
    final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
    await tester.ensureVisible(toggle);
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(fake.productEmailsOptedIn, isTrue);
    await _expectVisible(tester, 'lifter@gmail.com');

  });

  testWidgets('Settings reconciles consent from server and shows save errors',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..productEmailsResponseOverride = false;
    await _pumpApp(tester,
        mode: AppMode.player, size: const Size(390, 844), fakeApi: fake);
    await _expectVisible(tester, 'Product emails');
    final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
    await tester.ensureVisible(toggle);
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);

    fake.productEmailsSaveFails = true;
    await tester.tap(toggle);
    await tester.pumpAndSettle();
    expect(find.text('Could not save your product email preference. Try again.'), findsOneWidget);
  });

  testWidgets('Settings disables consent toggle while saving',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi();
    final Completer<void> requestStarted = Completer<void>();
    final Completer<void> allowResponse = Completer<void>();
    fake.adapter.beforeRespond = (FakeRequest request) async {
      if (request.path == '/auth/product-email-consent') {
        requestStarted.complete();
        await allowResponse.future;
      }
    };
    await _pumpApp(tester,
        mode: AppMode.player, size: const Size(390, 844), fakeApi: fake);
    await _expectVisible(tester, 'Product emails');
    final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
    await tester.ensureVisible(toggle);
    await tester.tap(toggle);
    for (int i = 0; i < 10 && !requestStarted.isCompleted; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(requestStarted.isCompleted, isTrue);
    expect(tester.widget<SwitchListTile>(toggle).onChanged, isNull);
    allowResponse.complete();
    await tester.pumpAndSettle();
    expect(fake.adapter.requests.where((FakeRequest request) =>
        request.path == '/auth/product-email-consent').length, 1);
  });

  testWidgets('Settings shows linked Google email and product opt-in in Arabic',
      (WidgetTester tester) async {
    final FakeMayosApi arabic = FakeMayosApi()
      ..googleEmail = 'lifter@gmail.com'
      ..displayLanguage = 'ar';
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      displayLanguage: 'ar',
      fakeApi: arabic,
    );
    await _expectVisible(tester, 'حساب Google المتصل');
    await _expectVisible(tester, 'lifter@gmail.com');
    await _expectVisible(tester, 'رسائل المنتجات');
    final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
    await tester.ensureVisible(toggle);
    expect(tester.widget<SwitchListTile>(toggle).value, isFalse);
  });

  testWidgets('Assistant preference Settings edit and delete saved items',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..assistantPreferenceWriteFailuresRemaining = 1
      ..assistantPreferences.add(<String, dynamic>{
        'id': 'pref-one',
        'text': 'I train in the mornings',
        'created_at': '2026-10-17T10:00:00+00:00',
        'updated_at': '2026-10-17T10:00:00+00:00',
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'How the assistant talks to you');
    await tester.tap(find.text('How the assistant talks to you').first);
    await _scrollTalkPage(tester, find.text('I train in the mornings'));
    await tester.ensureVisible(find.byTooltip('Edit preference'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Edit preference'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)),
        'I train before breakfast');
    await tester.tap(find.text('Save preference'));
    await _pumpUntilFound(
      tester,
      find.text(MayosCopy('en').serviceUnavailable),
    );
    expect(find.text('I train before breakfast'), findsOneWidget);
    expect(fake.assistantPreferences.single['text'], 'I train in the mornings');
    await tester.tap(find.text('Save preference'));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('I train before breakfast'));
    expect(
        fake.assistantPreferences.single['text'], 'I train before breakfast');
    fake.assistantPreferenceWriteFailuresRemaining = 1;
    await tester.ensureVisible(find.byTooltip('Delete preference'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Delete preference'));
    await _pumpUntilFound(
      tester,
      find.text(MayosCopy('en').serviceUnavailable),
    );
    expect(fake.assistantPreferences, hasLength(1));
    await tester.ensureVisible(find.byTooltip('Delete preference'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Delete preference'));
    await _pumpUntilFound(tester, find.text('No saved preferences.'));
    expect(fake.assistantPreferences, isEmpty);
  });

  testWidgets('Player facts Settings list, edit and delete confirmed facts (#899)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..playerFacts.add(<String, dynamic>{
        'id': 'fact-one',
        'text': 'Works night shifts',
        'created_at': '2026-11-28T10:00:00+00:00',
        'updated_at': '2026-11-28T10:00:00+00:00',
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'What I know about you');
    await tester.tap(find.text('What I know about you').first);
    await _pumpUntilFound(tester, find.text('Works night shifts'));
    // Facts only: the tone card lives on the assistant page (#1023).
    expect(find.byKey(const Key('player-tone-change')), findsNothing);
    await tester.tap(find.byTooltip('Edit fact'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'Works day shifts');
    await tester.tap(find.text('Save fact'));
    await tester.pumpAndSettle();
    await _pumpUntilFound(tester, find.text('Works day shifts'));
    expect(fake.playerFacts.single['text'], 'Works day shifts');
    await tester.tap(find.byTooltip('Delete fact'));
    await _pumpUntilFound(tester, find.text('No saved facts.'));
    expect(fake.playerFacts, isEmpty);
  });

  testWidgets('Save facts from chat can be turned off, and hides when not offered (#1341)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice';
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'What I know about you');
    await tester.tap(find.text('What I know about you').first);
    await _pumpUntilFound(tester, find.byKey(const Key('auto_save_facts')));
    expect(
        find.text(
            'You can undo each one in the chat. Health details are saved only if you say yes.'),
        findsOneWidget);
    await tester.tap(find.byKey(const Key('auto_save_facts')));
    await _pumpUntilFound(
        tester, find.text('The assistant asks before it saves anything.'));
    expect(fake.factAutoSave, isFalse);

    fake.factAutoSaveAvailable = false;
    await tester.tap(find.byKey(const Key('auto_save_facts')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('auto_save_facts')), findsNothing);
  });

  testWidgets('Learned tone shows in Settings and can be changed and cleared (#899)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..playerTone = <String, dynamic>{'dialect': 'egyptian', 'register': 'street'};
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'How the assistant talks to you');
    await tester.tap(find.text('How the assistant talks to you').first);
    await _scrollTalkPage(
        tester, find.text('Egyptian Arabic · Street-casual (يسطا، يا باشا)'));
    await tester.ensureVisible(find.byKey(const Key('player-tone-change')));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const Key('player-tone-change')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('player-tone-register')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Formal').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('player-tone-save')));
    await _pumpUntilFound(tester, find.text('Egyptian Arabic · Formal'));
    expect(fake.playerTone, <String, dynamic>{'dialect': 'egyptian', 'register': 'formal'});

    await tester.ensureVisible(find.byKey(const Key('player-tone-clear')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('player-tone-clear')));
    await _pumpUntilFound(tester, find.text('Not learned yet.'));
    expect(fake.playerTone, <String, dynamic>{'dialect': null, 'register': null});
  });

  testWidgets('Assistant preference write completion after disposal is safe',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..assistantPreferences.add(<String, dynamic>{
        'id': 'pref-delayed',
        'text': 'I train in the mornings',
        'created_at': '2026-10-17T10:00:00+00:00',
        'updated_at': '2026-10-17T10:00:00+00:00',
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'How the assistant talks to you');
    await tester.tap(find.text('How the assistant talks to you').first);
    await _scrollTalkPage(tester, find.text('I train in the mornings'));
    await tester.ensureVisible(find.byTooltip('Edit preference'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Edit preference'));
    await tester.pumpAndSettle();
    await tester.enterText(
        find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)),
        'I train before breakfast');

    final Completer<void> completeRequest = Completer<void>();
    fake.adapter.beforeRespond = (request) async {
      if (request.method != 'PUT') return;
      await completeRequest.future;
    };
    await tester.tap(find.text('Save preference'));
    await tester.pump();
    for (int attempt = 0;
        attempt < 20 &&
            !fake.adapter.requests.any((request) => request.method == 'PUT');
        attempt++) {
      await tester.pump(const Duration(milliseconds: 25));
    }
    expect(
      fake.adapter.requests.any((request) => request.method == 'PUT'),
      isTrue,
    );
    await tester.binding.handlePopRoute(); // dismiss the open edit dialog
    await tester.pump();
    await tester.tap(find.byIcon(Icons.arrow_back)); // dispose its screen
    await tester.pump();
    completeRequest.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('Arabic Assistant preference Settings displays saved items',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..assistantPreferences.add(<String, dynamic>{
        'id': 'pref-ar',
        'text': 'بتمرن الصبح',
        'created_at': '2026-10-17T10:00:00+00:00',
        'updated_at': '2026-10-17T10:00:00+00:00',
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      displayLanguage: 'ar',
      fakeApi: fake,
    );
    await _expectVisible(tester, 'طريقة كلام المساعد معاك');
    await tester.tap(find.text('طريقة كلام المساعد معاك').first);
    await _scrollTalkPage(tester, find.text('بتمرن الصبح'));
    expect(find.byTooltip('تعديل التفضيل'), findsOneWidget);
    expect(find.byTooltip('حذف التفضيل'), findsOneWidget);
    fake.assistantPreferenceWriteFailuresRemaining = 1;
    await tester.tap(find.byTooltip('حذف التفضيل'));
    await _pumpUntilFound(
      tester,
      find.text(MayosCopy('ar').serviceUnavailable),
    );
    expect(fake.assistantPreferences, hasLength(1));
    await tester.tap(find.byTooltip('حذف التفضيل'));
    await _pumpUntilFound(tester, find.text('لا توجد تفضيلات محفوظة.'));
    expect(fake.assistantPreferences, isEmpty);
  });

  for (final (String layout, Size size) in <(String, Size)>[
    ('Android phone', const Size(390, 844)),
    ('web desktop', const Size(1440, 900)),
  ]) {
    testWidgets('Settings sections in Coach mode on $layout',
        (WidgetTester tester) async {
      await _pumpApp(tester, mode: AppMode.coach, size: size);

      for (final String label in <String>[
        'Training profile',
        'Lifter plan',
        'My coach',
        'Personalization',
        'How the assistant talks to you',
        'Assistant',
      ]) {
        expect(find.text(label), findsNothing);
      }
      for (final String label in <String>[
        'Coach profile',
        'Coach plan',
        'Notifications',
      ]) {
        await _expectVisible(tester, label);
      }
      expect(find.byKey(const Key('player_notifications_entry')), findsNothing);
      await _expectVisible(tester, 'Expiry and attention alerts');
      expect(
          find.byKey(const Key('coach_notifications_entry')), findsOneWidget);
      await _expectVisible(tester, 'Account');
      await _expectVisible(tester, 'Password');
    });

    testWidgets('Settings sections in Player mode on $layout',
        (WidgetTester tester) async {
      await _pumpApp(tester, mode: AppMode.player, size: size);

      expect(find.text('Coach profile'), findsNothing);
      expect(find.text('Coach plan'), findsNothing);
      for (final String label in <String>[
        'Training profile',
        'Lifter plan',
        'My coach',
        'Personalization',
        'How the assistant talks to you',
        'Assistant',
        'Notifications',
        'Account',
      ]) {
        await _expectVisible(tester, label);
      }
      await _expectVisible(tester, 'Password');
    });
  }

  for (final (String layout, Size size) in <(String, Size)>[
    ('Android phone', const Size(390, 844)),
    ('web desktop', const Size(1440, 900)),
  ]) {
    for (final (AppMode mode, String label) in <(AppMode, String)>[
      (AppMode.player, 'Player'),
      (AppMode.coach, 'Coach'),
    ]) {
      testWidgets('Account controls are available in $label mode on $layout',
          (WidgetTester tester) async {
        await _pumpApp(tester, mode: mode, size: size);

        for (final String control in <String>[
          'Username',
          'alice',
          'Recovery email',
          'Linked sign-in',
          'Password',
          'Google',
          'Delete account',
          'Display language',
        ]) {
          await _expectVisible(tester, control);
        }
      });
    }
  }

  testWidgets('a non-coach account sees Player Settings including My coach',
      (WidgetTester tester) async {
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      coachCapability: false,
    );

    for (final String label in <String>[
      'Training profile',
      'Lifter plan',
      'My coach',
      'Personalization',
      'How the assistant talks to you',
      'Assistant',
    ]) {
      await _expectVisible(tester, label);
    }
    await _expectVisible(tester, 'Password');
    expect(find.text('Coach profile'), findsNothing);
    expect(find.text('Coach plan'), findsNothing);
    // #333: Player-mode Settings shows the Notifications entry (only Coach
    // mode hides it), so the tile is present and reachable here.
    final Finder notificationsEntry =
        find.byKey(const Key('player_notifications_entry'));
    await tester.scrollUntilVisible(
      notificationsEntry,
      250,
      scrollable: find.byType(Scrollable).first,
    );
    expect(notificationsEntry, findsOneWidget);
  });

  testWidgets('Player Settings opens the Player notifications surface',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..playerNotices.add(<String, dynamic>{
        'notice_id': 'notice-1',
        'assignment_id': 'assignment-1',
        'kind': 'program_published',
        'message': 'Your coach published a new Training program.',
        'created_at': '2026-10-10T12:00:00Z',
        'read_at': null,
      })
      ..playerNotices.add(<String, dynamic>{
        'notice_id': 'notice-2',
        'assignment_id': 'assignment-1',
        'kind': 'program_request',
        'message': 'Your coach responded to your Program request.',
        'created_at': '2026-10-09T12:00:00Z',
        'read_at': null,
      })
      ..checkIns.add(<String, dynamic>{
        'check_in_id': 'check-in-1',
        'assignment_id': 'assignment-1',
        'checked_in_on': '2026-10-10',
        'channel': 'in_app',
        'created_at': '2026-10-10T12:00:00Z',
        'coach_username': 'coach-alice',
        'assignment_status': 'active',
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );

    await _expectVisible(tester, 'Reminders, Coach updates and Check-ins');
    expect(find.byKey(const Key('player_notifications_entry')), findsOneWidget);
    final Finder entry = find.byKey(const Key('player_notifications_entry'));
    await tester.tap(entry);
    await _pumpUntilFound(
      tester,
      find.text('Your coach published a new Training program.'),
    );

    expect(
      tester
          .widget<Text>(find.byKey(const Key('notice_caption_notice-1')))
          .textSpan!
          .toPlainText(),
      'Training program update · \u20662026-10-10\u2069',
    );
    expect(
      tester
          .widget<Text>(find.byKey(const Key('notice_caption_notice-2')))
          .textSpan!
          .toPlainText(),
      'Program request update · \u20662026-10-09\u2069',
    );
    expect(find.text('2026-10-10 · In app'), findsOneWidget);
    expect(find.text('My coach'), findsNothing);

    final Finder markAllRead = find.text('Mark all read');
    await tester.ensureVisible(markAllRead);
    await tester.tap(markAllRead);
    expect(
        find.byKey(const Key('player_notifications_surface')), findsOneWidget);
    expect(
      find.text('Your coach published a new Training program.'),
      findsOneWidget,
    );
    await tester.pumpAndSettle();
    expect(fake.markPlayerNoticesReadRequests, 1);
    expect(markAllRead, findsNothing);
  });

  testWidgets('Player notifications use Arabic glossary copy',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..playerNotices.add(<String, dynamic>{
        'notice_id': 'arabic-notice',
        'assignment_id': 'assignment-1',
        'kind': 'program_published',
        'message': 'Coach published an update.',
        'created_at': '2026-10-10T12:00:00Z',
        'read_at': null,
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      displayLanguage: 'ar',
      fakeApi: fake,
    );

    await _expectVisible(tester, 'التذكيرات وتحديثات المدرب وسجلات التواصل');
    final Finder entry = find.byKey(const Key('player_notifications_entry'));
    await tester.ensureVisible(entry);
    await tester.tap(entry);
    await _pumpUntilFound(tester, find.text('سجلات التواصل'));

    expect(find.text('الإشعارات'), findsWidgets);
    expect(find.text('لا توجد سجلات تواصل بعد.'), findsOneWidget);
    final Text noticeCaption = tester.widget<Text>(
      find.byKey(const Key('notice_caption_arabic-notice')),
    );
    expect(noticeCaption.textDirection, isNull);
    expect(
      noticeCaption.textSpan!.toPlainText(),
      'تحديث البرنامج التدريبي · \u20662026-10-10\u2069',
    );
  });

  testWidgets('My coach remains available without a Player profile capability',
      (WidgetTester tester) async {
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      coachCapability: false,
      playerCapability: false,
    );

    await _expectVisible(tester, 'My coach');
    await _expectVisible(tester, 'Password');
    expect(find.text('Coach profile'), findsNothing);
    expect(find.text('Coach plan'), findsNothing);
  });

  testWidgets('new Settings section labels use the Arabic glossary',
      (WidgetTester tester) async {
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      displayLanguage: 'ar',
    );

    for (final String label in <String>[
      'الملف التدريبي',
      'خطة اللاعب',
      'مدربي',
      'التخصيص',
      'طريقة كلام المساعد معاك',
      'المساعد',
      'الحساب',
    ]) {
      await _expectVisible(tester, label);
    }
    await _expectVisible(tester, 'كلمة المرور');
    expect(find.text('ملف المدرب'), findsNothing);
    expect(find.text('خطة المدرب'), findsNothing);
  });

  testWidgets('Coach Settings sections use the Arabic glossary',
      (WidgetTester tester) async {
    await _pumpApp(
      tester,
      mode: AppMode.coach,
      size: const Size(390, 844),
      displayLanguage: 'ar',
    );

    for (final String label in <String>[
      'ملف المدرب',
      'خطة المدرب',
      'الإشعارات',
      'الحساب',
      'اسم المستخدم',
    ]) {
      await _expectVisible(tester, label);
    }
    await _expectVisible(tester, 'كلمة المرور');
    expect(find.text('الملف التدريبي'), findsNothing);
    expect(find.text('خطة اللاعب'), findsNothing);
    expect(find.text('مدربي'), findsNothing);
  });

  testWidgets('Coach profile entry opens the existing coach profile screen',
      (WidgetTester tester) async {
    await _pumpApp(
      tester,
      mode: AppMode.coach,
      size: const Size(390, 844),
    );

    await tester.tap(find.text('Coach profile'));
    await _pumpUntilFound(tester, find.text('Coach Alice'));
    expect(find.text('Training profile'), findsNothing);
  });

  for (final (AppMode mode, String entry, String plan, String hiddenPlan)
      in <(AppMode, String, String, String)>[
    (AppMode.coach, 'Coach plan', 'Coach Free', 'Lifter Free'),
    (AppMode.player, 'Lifter plan', 'Lifter Free', 'Coach Free'),
  ]) {
    testWidgets('$entry entry shows only its plan',
        (WidgetTester tester) async {
      await _pumpApp(
        tester,
        mode: mode,
        size: const Size(390, 844),
      );
      await tester.tap(find.text(entry));
      await _pumpUntilFound(tester, find.text(plan));
      expect(find.text(hiddenPlan), findsNothing);
    });
  }

  testWidgets(
      'Notifications: folded settings, program changes apart, lists of 3 (#1023)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi();
    for (int i = 1; i <= 4; i++) {
      fake.playerNotices.add(<String, dynamic>{
        'notice_id': 'notice-$i',
        'assignment_id': 'assignment-1',
        'kind': 'coach_notice',
        'message': 'Coach note $i',
        'created_at': '2026-10-1${i}T12:00:00Z',
        'read_at': null,
      });
      fake.checkIns.add(<String, dynamic>{
        'check_in_id': 'check-in-$i',
        'assignment_id': 'assignment-1',
        'checked_in_on': '2026-10-1$i',
        'channel': 'in_app',
        'created_at': '2026-10-1${i}T12:00:00Z',
        'coach_username': 'coach-alice',
        'assignment_status': 'active',
      });
    }
    fake.playerNotices.add(<String, dynamic>{
      'notice_id': 'notice-change',
      'assignment_id': 'assignment-1',
      'kind': 'program_published',
      'message': 'Your coach published program version 2.',
      'created_at': '2026-10-15T12:00:00Z',
      'read_at': null,
      'summary_dismissed_at': null,
      'program_change_summary': <String, dynamic>{
        'version': 2,
        'unchanged': false,
        'changes': <Map<String, dynamic>>[
          <String, dynamic>{
            'type': 'exercise_replaced',
            'day': 'Lower 1',
            'before': 'Back Squat',
            'after': 'Safety Bar Squat',
          },
        ],
      },
    });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    // The reminder settings left the Settings page for Notifications.
    expect(find.byKey(const Key('android_reminder_settings')), findsNothing);
    final Finder entry = find.byKey(const Key('player_notifications_entry'));
    await tester.scrollUntilVisible(entry, 250,
        scrollable: find.byType(Scrollable).first);
    await tester.tap(entry);
    await _pumpUntilFound(tester, find.text('Coach note 4'));

    expect(find.text('Reminders and notifications'), findsOneWidget);
    expect(find.text('Workout reminders, voice and Sleep hours'), findsOneWidget);
    await tester.tap(find.byKey(const Key('notification_settings_change')));
    await tester.pump();
    expect(find.byType(PushSettingsCard), findsOneWidget);
    expect(find.text('Done'), findsOneWidget);

    // Notices: newest 3, then Show all (4).
    expect(find.text('Coach note 4'), findsOneWidget);
    expect(find.text('Coach note 2'), findsOneWidget);
    expect(find.text('Coach note 1'), findsNothing);
    final Finder showAll = find.byKey(const Key('notices_show_all'));
    await tester.scrollUntilVisible(showAll, 200,
        scrollable: find
            .descendant(
              of: find.byKey(const Key('player_notifications_surface')),
              matching: find.byType(Scrollable),
            )
            .first);
    expect(find.text('Show all (4)'), findsWidgets);
    await tester.ensureVisible(showAll);
    await tester.pumpAndSettle();
    await tester.tap(showAll);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('player_notifications_surface')), findsOneWidget);
    expect(find.text('Coach note 1', skipOffstage: false), findsOneWidget);

    // The program change sits in its own list, not among notices.
    final Finder changes = find.byKey(const Key('program_changes_card'));
    await tester.scrollUntilVisible(changes, 200,
        scrollable: find
            .descendant(
              of: find.byKey(const Key('player_notifications_surface')),
              matching: find.byType(Scrollable),
            )
            .first);
    expect(
      find.descendant(of: changes, matching: find.text('Program changes')),
      findsWidgets,
    );

    // Check-ins: newest 3, then Show all (4).
    final Finder checkInsAll = find.byKey(const Key('check_ins_show_all'));
    await tester.scrollUntilVisible(checkInsAll, 200,
        scrollable: find
            .descendant(
              of: find.byKey(const Key('player_notifications_surface')),
              matching: find.byType(Scrollable),
            )
            .first);
    expect(checkInsAll, findsOneWidget);
  });

  testWidgets('Physique photo notes show under facts and can be deleted (#1025)',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..physiqueNotes.add(<String, dynamic>{
        'id': 'note-one',
        'created_at': '2026-12-01T10:00:00+00:00',
        'body_parts': 'arms',
        'good': 'fuller biceps',
        'next_focus': 'side delts',
        'rating': '7/10',
        'body_fat_range': null,
      });
    await _pumpApp(
      tester,
      mode: AppMode.player,
      size: const Size(390, 844),
      fakeApi: fake,
    );
    await _expectVisible(tester, 'What I know about you');
    await tester.tap(find.text('What I know about you').first);
    await _pumpUntilFound(tester, find.text('Physique photo notes'));
    expect(find.textContaining('fuller biceps'), findsOneWidget);
    expect(find.textContaining('Next focus: side delts'), findsOneWidget);
    await tester.tap(find.byKey(const Key('physique_note_delete_note-one')));
    await _pumpUntilFound(tester, find.text('No notes yet.'));
    expect(fake.physiqueNotes, isEmpty);
  });
}
