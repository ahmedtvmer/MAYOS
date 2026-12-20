import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/recovery_email_reminder_store.dart';
import 'package:mayos_mobile/src/core/secure_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/auth/auth_controller.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/auth_harness.dart';
import 'support/fake_mayos_api.dart';

class _FailingRecoveryEmailReminderStore implements RecoveryEmailReminderStore {
  int reads = 0;
  int writes = 0;

  @override
  Future<DateTime?> lastShownAt(String accountId) async {
    reads++;
    throw StateError('storage read failed');
  }

  @override
  Future<void> markShown(String accountId, DateTime shownAt) async {
    writes++;
    throw StateError('storage write failed');
  }

  @override
  Future<void> deleteForAccount(String accountId) async {
    throw StateError('storage delete failed');
  }
}

class _MapSecureStore extends SecureStore {
  final Map<String, String> data = <String, String>{};

  @override
  Future<String?> readString(String key) async => data[key];

  @override
  Future<void> writeString(String key, String value) async {
    data[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    data.remove(key);
  }
}

Future<void> _pumpSignedIn(
  WidgetTester tester,
  FakeMayosApi fake, {
  String username = 'alice',
  InMemoryAppModeStore? modeStore,
  RecoveryEmailReminderStore? reminderStore,
  DateTime Function()? clock,
}) async {
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  fake
    ..issuedToken = 'token-$username'
    ..currentUsername = username
    ..tokenValid = true;
  await tokens.save('token-$username');
  await tester.pumpWidget(
    KeyedSubtree(
      key: UniqueKey(),
      child: authApp(
        fake,
        tokens,
        modeStore: modeStore,
        recoveryEmailReminderStore: reminderStore,
        extraOverrides: <Override>[
          if (clock != null) clockProvider.overrideWithValue(clock),
        ],
      ),
    ),
  );
}

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int attempt = 0; attempt < 60; attempt++) {
    if (finder.evaluate().isNotEmpty) {
      await tester.pump(const Duration(milliseconds: 100));
      return;
    }
    await tester.pump(const Duration(milliseconds: 100));
  }
  final ProviderContainer container = ProviderScope.containerOf(
    tester.element(find.byType(MayosApp)),
    listen: false,
  );
  final GoRouter router = container.read(routerProvider);
  final AuthState auth = container.read(authControllerProvider);
  fail(
      'Timed out waiting for $finder at ${router.routeInformationProvider.value.uri}; '
      'auth=${auth.status}, verified=${auth.session?.account.recoveryEmailVerified}, '
      'hasEmail=${auth.session?.hasRecoveryEmail}, '
      'overlay=${router.routerDelegate.navigatorKey.currentState?.overlay != null}');
}

GoRouter _router(WidgetTester tester) {
  final ProviderContainer container = ProviderScope.containerOf(
    tester.element(find.byType(MayosApp)),
    listen: false,
  );
  return container.read(routerProvider);
}

void main() {
  testWidgets(
      'account without a recovery email sees Add-email copy, can open recovery email, or dismiss',
      (WidgetTester tester) async {
    final InMemoryRecoveryEmailReminderStore store =
        InMemoryRecoveryEmailReminderStore();
    final DateTime now = DateTime.utc(2026, 12, 1, 9, 0);
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: store,
      clock: () => now,
    );

    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(_router(tester).routeInformationProvider.value.uri.path, homePath);
    expect(
      find.text(
        "Without a recovery email you can't reset your password if you forget it.",
      ),
      findsOneWidget,
    );
    expect(find.text('Add email'), findsOneWidget);
    expect(find.text('Later'), findsOneWidget);
    expect(find.text('Verify your recovery email'), findsNothing);
    expect(store.values['account-alice'], now);

    await tester.tap(find.text('Add email'));
    await _pumpUntilFound(tester, find.text('Recovery email'));
    expect(
      _router(tester).routeInformationProvider.value.uri.path,
      recoveryEmailPath,
    );
  });

  testWidgets(
      'account without a recovery email can dismiss the reminder and stay dismissed during this run',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;
    await _pumpSignedIn(tester, fake);

    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    await tester.tap(find.text('Later'));
    await tester.pump();
    _router(tester).go('/no-such-page');
    await _pumpUntilFound(tester, find.text('Page not found'));
    expect(find.text('Add a recovery email'), findsNothing);
  });

  testWidgets(
      'account with an unverified recovery email keeps the Verify copy and button',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = 'alice@example.com'
      ..recoveryEmailVerified = false;
    await _pumpSignedIn(tester, fake);

    await _pumpUntilFound(tester, find.text('Verify your recovery email'));
    expect(_router(tester).routeInformationProvider.value.uri.path, homePath);
    expect(
      find.text(
        'Your recovery email is not verified. Password recovery needs a verified email address.',
      ),
      findsOneWidget,
    );
    expect(find.text('Later'), findsOneWidget);
    expect(find.text('Verify now'), findsOneWidget);
    expect(find.text('Add a recovery email'), findsNothing);

    await tester.tap(find.text('Verify now'));
    await _pumpUntilFound(
      tester,
      find.byKey(const Key('recovery_verification_code')),
    );
    expect(
      _router(tester).routeInformationProvider.value.uri.path,
      recoveryEmailPath,
    );
  });

  testWidgets(
      'Coach account without a recovery email lands in Coach mode with Arabic Add-email reminder',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..coach = true
      ..displayLanguage = 'ar'
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;
    await _pumpSignedIn(tester, fake);

    await _pumpUntilFound(tester, find.text('ضيف بريد إلكتروني للاسترداد'));
    expect(
      _router(tester).routeInformationProvider.value.uri.path,
      coachRosterPath,
    );
    expect(
      find.text(
        'من غير بريد إلكتروني للاسترداد مش هتقدر ترجّع كلمة المرور لو نسيتها.',
      ),
      findsOneWidget,
    );
    expect(find.text('لاحقًا'), findsOneWidget);
    expect(find.text('ضيف البريد'), findsOneWidget);
  });

  testWidgets('verified account never sees the launch reminder',
      (WidgetTester tester) async {
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = 'alice@example.com'
      ..recoveryEmailVerified = true;
    await _pumpSignedIn(tester, fake);

    await _pumpUntilFound(tester, find.text('Home'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Verify your recovery email'), findsNothing);
    expect(find.text('Add a recovery email'), findsNothing);
  });

  testWidgets(
      'relaunch before 7 days suppresses the reminder, and after 7 full days shows it again',
      (WidgetTester tester) async {
    final InMemoryRecoveryEmailReminderStore store =
        InMemoryRecoveryEmailReminderStore();
    DateTime now = DateTime.utc(2026, 12, 1, 9, 0);
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;

    // First launch shows the reminder and records the timestamp.
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: store,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(store.values['account-alice'], now);

    // Relaunch 6 days, 23 hours, 59 minutes later (new ProviderScope, same store):
    // still inside the 7-day cooldown, even if the user now has an unverified email.
    now = now.add(const Duration(days: 6, hours: 23, minutes: 59));
    fake.recoveryEmail = 'alice@example.com';
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: store,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Home'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Add a recovery email'), findsNothing);
    expect(find.text('Verify your recovery email'), findsNothing);

    // Relaunch at exactly 7 full days: reminder shows again and updates the timestamp.
    now = DateTime.utc(2026, 12, 8, 9, 0);
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: store,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Verify your recovery email'));
    expect(store.values['account-alice'], now);
  });

  testWidgets(
      'stored timestamp in the future or unreadable value is treated as not reminded',
      (WidgetTester tester) async {
    final DateTime now = DateTime.utc(2026, 12, 10, 12, 0);
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;

    // 1. Stored timestamp in the future (clock jumped backwards).
    final InMemoryRecoveryEmailReminderStore futureStore =
        InMemoryRecoveryEmailReminderStore();
    futureStore.values['account-alice'] = now.add(const Duration(hours: 2));
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: futureStore,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(futureStore.values['account-alice'], now);

    // 2. Unreadable stored value in SecureRecoveryEmailReminderStore.
    final _MapSecureStore rawStore = _MapSecureStore();
    rawStore.data['mayos.recovery_email_reminder.shown_at.account-alice'] =
        'not-a-valid-date';
    final SecureRecoveryEmailReminderStore secureStore =
        SecureRecoveryEmailReminderStore(rawStore);
    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: secureStore,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(
      await secureStore.lastShownAt('account-alice'),
      now,
    );
  });

  testWidgets('a second account on the same device has its own 7-day timer',
      (WidgetTester tester) async {
    final InMemoryRecoveryEmailReminderStore store =
        InMemoryRecoveryEmailReminderStore();
    final DateTime now = DateTime.utc(2026, 12, 1, 9, 0);
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;

    // Alice is reminded at t=0.
    await _pumpSignedIn(
      tester,
      fake,
      username: 'alice',
      reminderStore: store,
      clock: () => now,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(store.values['account-alice'], now);

    // Bob launches on the same device 1 hour later and still sees his own reminder.
    final DateTime bobTime = now.add(const Duration(hours: 1));
    await _pumpSignedIn(
      tester,
      fake,
      username: 'bob',
      reminderStore: store,
      clock: () => bobTime,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(store.values['account-alice'], now);
    expect(store.values['account-bob'], bobTime);
  });

  testWidgets(
      'a failing store shows the reminder once per run and does not crash',
      (WidgetTester tester) async {
    final _FailingRecoveryEmailReminderStore failingStore =
        _FailingRecoveryEmailReminderStore();
    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;

    await _pumpSignedIn(
      tester,
      fake,
      reminderStore: failingStore,
    );
    await _pumpUntilFound(tester, find.text('Add a recovery email'));
    expect(failingStore.reads, 1);
    expect(failingStore.writes, 1);

    await tester.tap(find.text('Later'));
    await tester.pump();
    _router(tester).go('/no-such-page');
    await _pumpUntilFound(tester, find.text('Page not found'));
    expect(find.text('Add a recovery email'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  test('erasing an account removes its stored reminder timestamp only',
      () async {
    TestWidgetsFlutterBinding.ensureInitialized();
    final InMemoryRecoveryEmailReminderStore store =
        InMemoryRecoveryEmailReminderStore();
    final DateTime aliceTime = DateTime.utc(2026, 12, 1, 9, 0);
    final DateTime bobTime = DateTime.utc(2026, 12, 2, 9, 0);
    store.values['account-alice'] = aliceTime;
    store.values['account-bob'] = bobTime;

    final FakeMayosApi fake = FakeMayosApi()
      ..profileExists = true
      ..recoveryEmail = null
      ..recoveryEmailVerified = false;
    fake.passwords['alice'] = 'correct-horse-1';
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    fake
      ..issuedToken = 'token-alice'
      ..currentUsername = 'alice'
      ..tokenValid = true;
    await tokens.save('token-alice');

    final ProviderContainer container = authContainerFor(
      fake,
      tokens,
      recoveryEmailReminderStore: store,
    );
    addTearDown(container.dispose);

    await container.read(authControllerProvider.notifier).initialize();
    await container
        .read(authControllerProvider.notifier)
        .deleteAccount('correct-horse-1');

    expect(await store.lastShownAt('account-alice'), isNull);
    expect(await store.lastShownAt('account-bob'), bobTime);
  });
}
