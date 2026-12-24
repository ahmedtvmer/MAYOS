import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/app_mode.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/features/player/auth/auth_controller.dart';
import 'package:mayos_mobile/src/router.dart';

Account _account({required bool coach}) => Account(
      accountId: 'account-alice',
      traineeId: 'alice',
      capabilities: Capabilities(player: true, coach: coach),
    );

AuthState _authenticated({
  required bool coach,
  required bool onboarded,
  bool hasRecoveryEmail = true,
  bool? recoveryEmailVerified,
}) =>
    AuthState.authenticated(
      AccountSession(
        account: _account(coach: coach).copyWith(
          recoveryEmailVerified: recoveryEmailVerified ?? hasRecoveryEmail,
        ),
        onboarded: onboarded,
        hasRecoveryEmail: hasRecoveryEmail,
      ),
    );

AppModeState _mode(
  AppMode mode, {
  bool ready = true,
  String? accountId = 'account-alice',
}) =>
    AppModeState(mode: mode, ready: ready, accountId: accountId);

/// The deep link carried on a splash-hold location, as the router decodes it.
String _carried(String held) => Uri.parse(held).queryParameters['from']!;

/// One cold deep link through the startup hold: hold on splash while the
/// session (and mode) resolve, then release onto [requested].
String? _hold(String requested) =>
    redirectFor(const AuthState.loading(), requested, _mode(AppMode.player));

void main() {
  test('notification mode intent cannot grant the coach capability', () {
    const coachAlert = '/coach/alerts?push=coach';
    expect(notificationModeFor(coachAlert, _account(coach: false)), isNull);
    expect(notificationModeFor(coachAlert, _account(coach: true)), AppMode.coach);
    expect(notificationModeFor('/home?push=nutrition', _account(coach: true)), AppMode.player);
    expect(notificationModeFor('/settings?push=coach', _account(coach: true)), isNull);
    final held = _hold('/home?push=program')!;
    expect(_carried(held), '/home?push=program');
  });

  test('nudge query survives loading, unresolved mode, and signed-out states',
      () {
    for (final String route in <String>[
      '/home?nudge=tomorrow',
      '/home?nudge=short',
      '/home?nudge=choose',
    ]) {
      // Loading holds the nudge on splash.
      final String held = _hold(route)!;
      expect(_carried(held), route);

      // Signed-out from splash carries the nudge onto login.
      final String toLogin = redirectFor(
        const AuthState.unauthenticated(),
        splashPath,
        _mode(AppMode.player),
        from: _carried(held),
      )!;
      expect(toLogin, withCarry(loginPath, route));

      // Tapping a notification while already signed out carries it onto login.
      expect(
        redirectFor(
          const AuthState.unauthenticated(),
          route,
          _mode(AppMode.player),
        ),
        withCarry(loginPath, route),
      );

      // Authenticated while mode is not yet resolved holds the nudge on splash.
      final AuthState player = _authenticated(coach: false, onboarded: true);
      expect(
        redirectFor(
          player,
          route,
          _mode(AppMode.player, ready: false),
        ),
        splashHold(route),
      );

      // Once signed in and resolved, login/splash releases onto the nudge route.
      expect(
        redirectFor(player, loginPath, _mode(AppMode.player), from: route),
        route,
      );
      expect(
        redirectFor(player, splashPath, _mode(AppMode.player), from: route),
        route,
      );
    }
  });
  test('shared program waits neutrally while authentication loads', () {
    final String held =
        redirectFor(const AuthState.loading(), sharedProgramPath,
            _mode(AppMode.player))!;

    expect(held, startsWith('$splashPath?from='));
    expect(_carried(held), sharedProgramPath);
    expect(held, isNot(loginPath));
  });

  test('a cold deep link to an allowed page survives the startup hold', () {
    // The requested location is carried on the splash location, query intact.
    final String held = _hold(lifterPlanPath)!;
    expect(held, startsWith('$splashPath?from='));
    expect(_carried(held), lifterPlanPath);

    // Once the session and mode are resolved, splash releases onto it.
    final AuthState player = _authenticated(coach: false, onboarded: true);
    expect(
        redirectFor(player, splashPath, _mode(AppMode.player), from: lifterPlanPath),
        lifterPlanPath);

    // A deep link with its own query keeps that query.
    const String withQuery = '$exerciseDetailPath/12?tab=activity';
    final String heldQuery = _hold(withQuery)!;
    expect(_carried(heldQuery), withQuery);
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player),
          from: _carried(heldQuery)),
      withQuery,
    );
  });

  test('the rules still win over a carried deep link', () {
    // A player may not open the coach shell (#119/#127).
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), splashPath,
          _mode(AppMode.player),
          from: coachPath),
      homePath,
    );
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), splashPath,
          _mode(AppMode.player),
          from: '$coachPath#section'),
      homePath,
    );
    // An unverified account can use the carried app destination immediately.
    expect(
      redirectFor(
          _authenticated(
              coach: false, onboarded: true, hasRecoveryEmail: false),
          splashPath,
          _mode(AppMode.player),
          from: lifterPlanPath),
      lifterPlanPath,
    );
    // Onboarding still gates the deferred intake.
    expect(
      redirectFor(_authenticated(coach: false, onboarded: false), splashPath,
          _mode(AppMode.player),
          from: lifterPlanPath),
      onboardingPath,
    );
    // The mode hold keeps the carry instead of dropping it to plain splash.
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), splashPath,
          _mode(AppMode.player, ready: false),
          from: lifterPlanPath),
      isNull,
    );
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), lifterPlanPath,
          _mode(AppMode.player, ready: false)),
      splashPath,
    );
  });

  test('auth and account-tool pages are never carried as a target', () {
    // The hold itself is never a remembered target.
    expect(_hold(splashPath), isNull);
    expect(_hold(loginPath), splashPath);
    expect(_hold(registerPath), splashPath);
    expect(_hold(googleSignupPath), splashPath);
    expect(_hold(recoveryEmailPath), splashPath);
    expect(_hold(forgotPasswordPath), isNull);
    expect(_hold(resetPasswordPath), isNull);
    expect(splashHold(lifterPlanPath),
        '$splashPath?from=${Uri.encodeComponent(lifterPlanPath)}');

    // Nor do they survive when they arrive on the splash query.
    final AuthState player = _authenticated(coach: false, onboarded: true);
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player), from: splashPath),
      homePath,
    );
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player), from: loginPath),
      homePath,
    );
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player),
          from: googleSignupPath),
      homePath,
    );
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player),
          from: registerPath),
      homePath,
    );
    expect(
      redirectFor(player, splashPath, _mode(AppMode.player),
          from: recoveryEmailPath),
      homePath,
    );
  });

  test('splash-held deep links carry through login', () {
    expect(
      redirectFor(
          const AuthState.unauthenticated(), splashPath, _mode(AppMode.player),
          from: lifterPlanPath),
      withCarry(loginPath, lifterPlanPath),
    );
    // A plain current route can be a logout and must not become a carry.
    expect(
      redirectFor(
          const AuthState.unauthenticated(), lifterPlanPath, _mode(AppMode.player)),
      loginPath,
    );
    expect(
        redirectFor(
            const AuthState.unauthenticated(), loginPath, _mode(AppMode.player),
            from: lifterPlanPath),
        isNull);
    expect(
      redirectFor(
          const AuthState.unauthenticated(), splashPath, _mode(AppMode.player),
          from: 'https://example.com/plan'),
      loginPath,
    );
    expect(
      redirectFor(
          const AuthState.unauthenticated(), splashPath, _mode(AppMode.player),
          from: 'plan'),
      loginPath,
    );
    expect(
      redirectFor(
          const AuthState.unauthenticated(), splashPath, _mode(AppMode.player),
          from: '//example.com/plan'),
      loginPath,
    );
    expect(
        redirectFor(const AuthState.loading(), lifterPlanPath, _mode(AppMode.player)),
        splashHold(lifterPlanPath));
  });

  test('login opens app pages while the verification flow retains its return', () {
    final AuthState playerWithoutEmail = _authenticated(
      coach: false,
      onboarded: true,
      hasRecoveryEmail: false,
    );
    expect(
      redirectFor(playerWithoutEmail, loginPath, _mode(AppMode.player),
          from: lifterPlanPath),
      lifterPlanPath,
    );
    expect(
      redirectFor(playerWithoutEmail, recoveryEmailPath, _mode(AppMode.player),
          from: lifterPlanPath),
      isNull,
    );
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true),
          recoveryEmailPath, _mode(AppMode.player),
          from: lifterPlanPath),
      lifterPlanPath,
    );
    // The player cannot release a crafted carried coach path.
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true),
          recoveryEmailPath, _mode(AppMode.player),
          from: coachPath),
      homePath,
    );
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), splashPath,
          _mode(AppMode.player),
          from: '/no-such-page'),
      '/no-such-page',
    );
  });

  test('a coach\u2019s deep link resolves in their own mode', () {
    final AuthState coach = _authenticated(coach: true, onboarded: false);
    expect(
      redirectFor(coach, splashPath, _mode(AppMode.coach), from: coachPath),
      coachPath,
    );
    // In Player mode the intake wins over the requested page.
    expect(
      redirectFor(coach, splashPath, _mode(AppMode.player), from: lifterPlanPath),
      playerSetupPath,
    );
  });

  test('player chat is only reachable in Player mode', () {
    final AuthState coach = _authenticated(coach: true, onboarded: true);
    expect(
      redirectFor(coach, chatPath, _mode(AppMode.coach)),
      coachRosterPath,
    );
    expect(
      redirectFor(coach, '$chatPath/conversation-1?source=deep-link',
          _mode(AppMode.coach)),
      coachRosterPath,
    );
    expect(
      redirectFor(coach, playerNotificationsPath, _mode(AppMode.coach)),
      coachRosterPath,
    );
    expect(
      redirectFor(
          _authenticated(coach: true, onboarded: false), chatPath,
          _mode(AppMode.coach)),
      coachRosterPath,
    );

    final AuthState playerMode =
        _authenticated(coach: true, onboarded: true);
    expect(
      redirectFor(playerMode, chatPath, _mode(AppMode.player)),
      isNull,
    );
  });

  test('a cold coach-tab deep link survives sign-in and capability checks', () {
    const String target = '$coachRequestsPath/request-1?filter=pending';
    final String held = _hold(target)!;
    expect(_carried(held), target);

    final AuthState coach = _authenticated(coach: true, onboarded: true);
    expect(
      redirectFor(coach, splashPath, _mode(AppMode.coach),
          from: _carried(held)),
      target,
    );
    expect(
      redirectFor(_authenticated(coach: false, onboarded: true), splashPath,
          _mode(AppMode.player),
          from: _carried(held)),
      homePath,
    );
  });
}
