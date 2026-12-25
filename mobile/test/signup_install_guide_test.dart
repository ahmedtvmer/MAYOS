import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/signup_install_guide.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/player/auth/signup_install_guide_view.dart';

import 'support/auth_harness.dart';
import 'support/fake_mayos_api.dart';

/// #1029: on an iPhone or iPad browser the sign-up page shows the install
/// guide instead of its form; everywhere else the form is unchanged.

const String _safari = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 '
    'Safari/604.1';
/// Safari froze the OS number at 18: iOS 26 and 27 differ only in Version/.
const String _safari26 = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.5 Mobile/15E148 '
    'Safari/604.1';
const String _safari27 = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.1 Mobile/15E148 '
    'Safari/604.1';
const String _chromeIos = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 '
    'Mobile/15E148 Safari/604.1';
const String _edgeIpad = 'Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 EdgiOS/131.0 '
    'Mobile/15E148 Safari/605.1.15';
const String _instagramIos = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram '
    '357.0.0.25.101 (iPhone15,2; iOS 18_1; en_US)';
const String _gmailIos = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Gmail/6.0';
const String _macSafari = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15';
const String _chromeAndroid = 'Mozilla/5.0 (Linux; Android 14; SM-A346E) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile '
    'Safari/537.36';
const String _instagramAndroid = 'Mozilla/5.0 (Linux; Android 14; SM-A346E) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile '
    'Safari/537.36 Instagram 357.0.0.25.101 Android';

Future<void> _pumpUntilFound(WidgetTester tester, Finder finder) async {
  for (int i = 0; i < 60; i++) {
    if (finder.evaluate().isNotEmpty) {
      await tester.pump(const Duration(milliseconds: 200));
      return;
    }
    await tester.pump(const Duration(milliseconds: 50));
  }
}

Future<void> _openSignUp(
  WidgetTester tester, {
  required SignupInstallGuide? guide,
  String language = 'en',
}) async {
  tester.view.physicalSize = const Size(393, 852);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(authApp(
    FakeMayosApi(),
    InMemoryTokenStore(),
    extraOverrides: <Override>[
      signupInstallGuideProvider.overrideWith((ref) => guide),
      signupInstallLinkProvider
          .overrideWith((ref) => 'https://mayos.online/app/register'),
      displayLanguageProvider.overrideWith((ref) => DisplayLanguageController(
          InMemoryDisplayLanguageStore(),
          systemLanguage: language)),
    ],
  ));
  final String createAccount =
      language == 'ar' ? 'إنشاء حساب' : 'Create an account';
  await _pumpUntilFound(tester, find.text(createAccount));
  await tester.tap(find.text(createAccount));
  await tester.pumpAndSettle();
}

void main() {
  group('signupInstallGuideFor', () {
    test('iPhone and iPad browsers get the guide for their Share button', () {
      expect(signupInstallGuideFor(isWeb: true, userAgent: _safari27),
          SignupInstallGuide.safari);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _safari26),
          SignupInstallGuide.safariMore);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _safari),
          SignupInstallGuide.safariBar);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _chromeIos),
          SignupInstallGuide.topBar);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _edgeIpad),
          SignupInstallGuide.topBar);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _instagramIos),
          SignupInstallGuide.inAppBrowser);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _gmailIos),
          SignupInstallGuide.inAppBrowser);
      expect(
        signupInstallGuideFor(
            isWeb: true, userAgent: _macSafari, iPadDesktop: true),
        SignupInstallGuide.safari,
      );
    });

    test('home screen, Android, desktop and native keep the sign-up form', () {
      expect(
        signupInstallGuideFor(
            isWeb: true, userAgent: _safari, isStandalone: true),
        isNull,
      );
      expect(signupInstallGuideFor(isWeb: true, userAgent: _chromeAndroid),
          isNull);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _instagramAndroid),
          isNull);
      expect(signupInstallGuideFor(isWeb: true, userAgent: _macSafari), isNull);
      expect(signupInstallGuideFor(isWeb: false, userAgent: _safari), isNull);
    });
  });

  testWidgets('without a guide the sign-up form shows as before',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: null);
    expect(find.byKey(const Key('register_username')), findsOneWidget);
    expect(find.byKey(const Key('register_submit')), findsOneWidget);
    expect(find.textContaining('Add to Home Screen'), findsNothing);
  });

  testWidgets('Safari on iOS 27 shows the ☰ steps instead of the form',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: SignupInstallGuide.safari);
    expect(find.byKey(const Key('signup_install_guide_safari')), findsOneWidget);
    expect(find.text('Install MAYOS first, then create your account'),
        findsOneWidget);
    expect(find.text('1 · Tap ☰ inside the address bar at the bottom'),
        findsOneWidget);
    expect(find.text('2 · Tap Share'), findsOneWidget);
    expect(find.text('3 · Tap View More'), findsOneWidget);
    expect(find.text('4 · Choose Add to Home Screen, then tap Add'),
        findsOneWidget);
    expect(
        find.text('5 · Open MAYOS from your home screen and create your account'),
        findsOneWidget);
    expect(find.byKey(const Key('register_username')), findsNothing);
    expect(find.byKey(const Key('register_submit')), findsNothing);
    expect(find.byKey(const Key('register_google')), findsNothing);
  });

  testWidgets('Safari on iOS 26 opens the menu with ⋯',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: SignupInstallGuide.safariMore);
    expect(find.text('1 · Tap ⋯ next to the address bar at the bottom'),
        findsOneWidget);
    expect(find.text('2 · Tap Share'), findsOneWidget);
    expect(find.text('3 · Tap View More'), findsOneWidget);
    expect(find.text('4 · Choose Add to Home Screen, then tap Add'),
        findsOneWidget);
    expect(find.textContaining('☰'), findsNothing);
    expect(find.byKey(const Key('register_username')), findsNothing);
  });

  testWidgets('Safari on iOS 18 and older has no menu or View More step',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: SignupInstallGuide.safariBar);
    expect(find.text('1 · Tap Share in the bottom bar'), findsOneWidget);
    expect(find.text('2 · Choose Add to Home Screen, then tap Add'),
        findsOneWidget);
    expect(find.textContaining('View More'), findsNothing);
    expect(find.byKey(const Key('register_username')), findsNothing);
  });

  testWidgets('Chrome on iPhone shows the top-bar Share step',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: SignupInstallGuide.topBar);
    expect(find.byKey(const Key('signup_install_guide_topBar')), findsOneWidget);
    expect(find.text('1 · Tap Share next to the address at the top'),
        findsOneWidget);
    expect(find.text('2 · Tap View More'), findsOneWidget);
    expect(find.text('1 · Tap ☰ inside the address bar at the bottom'),
        findsNothing);
    expect(find.byKey(const Key('register_username')), findsNothing);
  });

  testWidgets('an in-app browser is sent to Safari and can copy the link',
      (WidgetTester tester) async {
    final List<String?> copied = <String?>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (MethodCall call) async {
        if (call.method == 'Clipboard.setData') {
          copied.add((call.arguments as Map<Object?, Object?>)['text'] as String?);
        }
        return null;
      },
    );
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));

    await _openSignUp(tester, guide: SignupInstallGuide.inAppBrowser);
    expect(find.text('Open MAYOS in Safari to install it'), findsOneWidget);
    expect(find.text('2 · Choose Open in external browser'), findsOneWidget);
    expect(find.byKey(const Key('register_username')), findsNothing);

    await tester.tap(find.byKey(const Key('signup_install_copy_link')));
    await tester.pumpAndSettle();
    expect(copied, <String?>['https://mayos.online/app/register']);
    expect(find.text('Link copied'), findsOneWidget);
  });

  testWidgets('an existing account still reaches the login page',
      (WidgetTester tester) async {
    await _openSignUp(tester, guide: SignupInstallGuide.safari);
    await tester.tap(find.byKey(const Key('signup_install_login')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('login_username')), findsOneWidget);
  });

  testWidgets('the guide is in Arabic for an Arabic display language',
      (WidgetTester tester) async {
    await _openSignUp(tester,
        guide: SignupInstallGuide.safari, language: 'ar');
    expect(find.text('ثبّت ميوس أولًا، ثم أنشئ حسابك'), findsOneWidget);
    expect(find.text('١ · اضغط ☰ داخل شريط العنوان في الأسفل'), findsOneWidget);
    expect(find.text('٢ · اضغط «مشاركة» (Share)'), findsOneWidget);
    expect(find.text('٣ · اضغط «عرض المزيد» (View More)'), findsOneWidget);
    expect(
        find.text(
            '٤ · اختر «إضافة إلى الشاشة الرئيسية» (Add to Home Screen)، ثم «إضافة» (Add)'),
        findsOneWidget);
  });
}
