import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/auth/apple_auth_gateway.dart';
import 'package:mayos_mobile/src/features/player/auth/auth_controller.dart';
import 'package:mayos_mobile/src/providers.dart';

import 'support/auth_harness.dart';
import 'support/fake_mayos_api.dart';

/// Sign in with Apple on iOS (#919).
class _FakeApple implements AppleAuthGateway {
  _FakeApple({this.isAvailable = true});

  @override
  final bool isAvailable;
  AppleAuthOutcome next = const AppleAuthSuccess(
    identityToken: 'apple-id-token',
    authorizationCode: 'apple-code',
    rawNonce: 'raw-nonce-0123456789',
    givenName: 'Sara',
  );
  int calls = 0;

  @override
  Future<AppleAuthOutcome> authenticate() async {
    calls += 1;
    return next;
  }
}

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int i = 0; i < 60 && finder.evaluate().isEmpty; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
  for (int i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Future<ProviderContainer> _pumpLogin(WidgetTester tester, FakeMayosApi fake, _FakeApple apple) async {
  tester.view.physicalSize = const Size(393, 852);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(authApp(fake, InMemoryTokenStore(), extraOverrides: <Override>[
    appleAuthGatewayProvider.overrideWithValue(apple),
  ]));
  await _pumpUntilFound(tester, find.text('Log in'));
  return ProviderScope.containerOf(tester.element(find.byType(MayosApp)));
}

void main() {
  test('the nonce Apple checks is the hex SHA-256 of the raw nonce', () {
    expect(sha256OfNonce('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    expect(generateNonce().length, greaterThanOrEqualTo(43));
  });

  testWidgets('the Apple button appears only where Apple sign-in is available', (tester) async {
    await _pumpLogin(tester, FakeMayosApi(), _FakeApple(isAvailable: false));
    expect(find.byKey(const ValueKey<String>('apple_sign_in_button')), findsNothing);
    await _pumpLogin(tester, FakeMayosApi(), _FakeApple());
    expect(find.byKey(const ValueKey<String>('apple_sign_in_button')), findsOneWidget);
  });

  testWidgets('a first Apple sign-in picks a username and completes with its nonce', (tester) async {
    final FakeMayosApi fake = FakeMayosApi();
    final _FakeApple apple = _FakeApple();
    final ProviderContainer container = await _pumpLogin(tester, fake, apple);

    await tester.ensureVisible(find.byKey(const ValueKey<String>('apple_sign_in_button')));
    await tester.tap(find.byKey(const ValueKey<String>('apple_sign_in_button')));
    await _pumpUntilFound(tester, find.byKey(const Key('google_signup_username')));
    expect(fake.appleSignInBodies.single,
        <String, dynamic>{'id_token': 'apple-id-token', 'nonce': 'raw-nonce-0123456789', 'given_name': 'Sara'});

    await tester.enterText(find.byKey(const Key('google_signup_username')), 'sara_lifts');
    await _pumpUntilFound(tester, find.text('This username is free.'));
    // Sign-up needs the Privacy Policy accepted, as with Google (#880).
    final Finder privacy = find.byKey(const Key('google_signup_accept_privacy_policy'));
    await tester.ensureVisible(privacy);
    await tester.tap(privacy);
    await tester.pump();
    await tester.tap(find.byKey(const Key('google_signup_submit')));
    await _pumpUntilFound(tester, find.text('Home'));

    expect(fake.appleCompleteBodies.single['nonce'], 'raw-nonce-0123456789');
    expect(fake.appleCompleteBodies.single['username'], 'sara_lifts');
    expect(fake.appleCompleteBodies.single['accept_privacy_policy'], isTrue);
    expect(container.read(authControllerProvider).status, AuthStatus.authenticated);
  });

  testWidgets('a dismissed Apple sheet changes nothing', (tester) async {
    final FakeMayosApi fake = FakeMayosApi();
    final _FakeApple apple = _FakeApple()..next = const AppleAuthCanceled();
    await _pumpLogin(tester, fake, apple);
    await tester.ensureVisible(find.byKey(const ValueKey<String>('apple_sign_in_button')));
    await tester.tap(find.byKey(const ValueKey<String>('apple_sign_in_button')));
    await tester.pump(const Duration(milliseconds: 200));
    expect(apple.calls, 1);
    expect(fake.appleSignInBodies, isEmpty);
    expect(find.text('Log in'), findsWidgets);
  });
}
