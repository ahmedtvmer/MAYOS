import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/android_push.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/display_language/controller.dart';
import 'package:mayos_mobile/src/core/display_language/store.dart';
import 'package:mayos_mobile/src/core/local_reminders.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/features/settings/push_settings_card.dart';
import 'package:mayos_mobile/src/features/settings/test_notification_section.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/fake_api_adapter.dart';

/// Android FCM registration and the Settings switches (#749).
class _FakeGateway implements PushMessagingGateway {
  _FakeGateway({this.allowed = false, this.grant = true, this.currentToken = 'token-1'});

  bool allowed;
  final bool grant;
  String? currentToken;
  int permissionRequests = 0;
  int deletedTokens = 0;
  final StreamController<String> refreshes = StreamController<String>.broadcast();
  final StreamController<String> opened = StreamController<String>.broadcast();

  @override
  bool get isSupported => true;
  @override
  Future<bool> hasPermission() async => allowed;
  @override
  Future<bool> requestPermission() async {
    permissionRequests += 1;
    allowed = grant;
    return grant;
  }

  @override
  Future<String?> token() async => currentToken;
  @override
  Stream<String> get tokenRefreshes => refreshes.stream;
  @override
  Future<void> deleteToken() async => deletedTokens += 1;
  @override
  Stream<String> get openedLocations => opened.stream;
}

class _FixedDeviceIds implements PushDeviceIdStore {
  @override
  Future<String> deviceId() async => 'android-0123';
}

class _NoScheduler implements LocalReminderScheduler {
  @override
  bool get isSupported => true;
  @override
  Future<bool> requestPermission() async => true;
  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {}
  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {}
  @override
  set onAction(void Function(DailyReminderAction action)? handler) {}
}

typedef _Server = ({ApiClient api, List<FakeRequest> requests, Map<String, dynamic> prefs});

Future<_Server> _server({bool fcmEnabled = true}) async {
  final List<FakeRequest> requests = <FakeRequest>[];
  final Map<String, dynamic> prefs = <String, dynamic>{
    'workout_reminders': false, 'alerts': true, 'coach_updates': true,
    'reminder_time': '18:00', 'quiet_start': '22:00', 'quiet_end': '08:00',
    'timezone': 'Africa/Cairo',
  };
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save('player-token');
  final ApiClient api = ApiClient(
    tokens: tokens,
    baseUrl: 'http://test.local',
    adapter: FakeApiAdapter((FakeRequest request) {
      requests.add(request);
      if (request.path == '/push' && request.method == 'GET') {
        return FakeResponse(200, <String, dynamic>{
          'enabled': false, 'fcm_enabled': fcmEnabled, 'subscribed': false,
          'public_key': null, 'preferences': prefs,
        });
      }
      if (request.path == '/push/preferences') {
        prefs
          ..clear()
          ..addAll(request.body);
        return FakeResponse(200, prefs);
      }
      if (request.path == '/push/fcm-tokens' ||
          request.path.startsWith('/push/subscriptions/')) {
        return const FakeResponse(200, <String, dynamic>{'ok': true});
      }
      if (request.path == '/push/test') {
        return const FakeResponse(200, <String, dynamic>{
          'event_id': 'event-1', 'state': 'device_gone', 'tapped': false,
          'can_report': false, 'wait_seconds': 20,
        });
      }
      if (request.path == '/push/local-reminders') {
        return const FakeResponse(200, <String, dynamic>{'timezone': 'UTC', 'reminders': <Object>[]});
      }
      return const FakeResponse(404, <String, dynamic>{'detail': 'Not found'});
    }),
  );
  return (api: api, requests: requests, prefs: prefs);
}

List<FakeRequest> _tokenPuts(List<FakeRequest> requests) =>
    requests.where((FakeRequest r) => r.path == '/push/fcm-tokens').toList();

AndroidPushRegistration _registration(_FakeGateway gateway, ApiClient api, {bool signedIn = true}) =>
    AndroidPushRegistration(
      gateway: gateway,
      api: api,
      deviceIds: _FixedDeviceIds(),
      signedIn: () => signedIn,
    );

void main() {
  group('AndroidPushRegistration', () {
    test('never registers or asks without the Player allowing notifications', () async {
      final _Server server = await _server();
      final _FakeGateway gateway = _FakeGateway();
      await _registration(gateway, server.api).sync();
      expect(_tokenPuts(server.requests), isEmpty);
      expect(gateway.permissionRequests, 0);
    });

    test('registers this phone once notifications are allowed', () async {
      final _Server server = await _server();
      final _FakeGateway gateway = _FakeGateway(allowed: true);
      await _registration(gateway, server.api).sync();
      final FakeRequest put = _tokenPuts(server.requests).single;
      expect(put.body, <String, dynamic>{'device_id': 'android-0123', 'token': 'token-1'});
    });

    test('a server without FCM keys gets no token', () async {
      final _Server server = await _server(fcmEnabled: false);
      await _registration(_FakeGateway(allowed: true), server.api).sync();
      expect(_tokenPuts(server.requests), isEmpty);
    });

    test('a refreshed token replaces the old one for the same device', () async {
      final _Server server = await _server();
      final _FakeGateway gateway = _FakeGateway(allowed: true);
      await _registration(gateway, server.api).sync();
      gateway.refreshes.add('token-2');
      await pumpEventQueue();
      expect(_tokenPuts(server.requests).map((FakeRequest r) => r.body['token']),
          <String>['token-1', 'token-2']);
    });

    test('a signed-out phone registers nothing', () async {
      final _Server server = await _server();
      await _registration(_FakeGateway(allowed: true), server.api, signedIn: false).sync();
      expect(server.requests, isEmpty);
    });

    test('enable asks once, then registers only when allowed', () async {
      final _Server refused = await _server();
      final _FakeGateway denying = _FakeGateway(grant: false);
      expect(await _registration(denying, refused.api).enable(), isFalse);
      expect(denying.permissionRequests, 1);
      expect(_tokenPuts(refused.requests), isEmpty);

      final _Server allowed = await _server();
      expect(await _registration(_FakeGateway(), allowed.api).enable(), isTrue);
      expect(_tokenPuts(allowed.requests), hasLength(1));
    });

    test('renew replaces a token the push service forgot (#1205)', () async {
      final _Server server = await _server();
      final _FakeGateway gateway = _FakeGateway(allowed: true);
      expect(await _registration(gateway, server.api).renew(), isTrue);
      expect(gateway.deletedTokens, 1);
      expect(_tokenPuts(server.requests), hasLength(1));

      final _Server refused = await _server();
      final _FakeGateway denying = _FakeGateway(grant: false);
      expect(await _registration(denying, refused.api).renew(), isFalse);
      expect(denying.deletedTokens, 0);
      expect(refused.requests, isEmpty);
    });

    test('sign-out forgets this phone on the server and revokes the token', () async {
      final _Server server = await _server();
      final _FakeGateway gateway = _FakeGateway(allowed: true);
      await _registration(gateway, server.api).detach();
      expect(server.requests.single.method, 'DELETE');
      expect(server.requests.single.path, '/push/subscriptions/android-0123');
      expect(gateway.deletedTokens, 1);
    });
  });

  test('only known notification destinations may be opened from a tap', () {
    expect(isNotificationDestination('/home?push=player'), isTrue);
    expect(isNotificationDestination('/coach/alerts?push=coach'), isTrue);
    expect(isNotificationDestination('/settings'), isFalse);
    expect(isNotificationDestination('https://example.com/home?push=player'), isFalse);
  });

  group('Android Settings alerts and Coach updates', () {
    Future<(_Server, _FakeGateway)> pumpSettings(WidgetTester tester,
        {bool allowed = false, bool grant = true, bool fcmEnabled = true}) async {
      final _Server server = await _server(fcmEnabled: fcmEnabled);
      final _FakeGateway gateway = _FakeGateway(allowed: allowed, grant: grant);
      await tester.pumpWidget(ProviderScope(
        overrides: <Override>[
          displayLanguageProvider.overrideWith((ref) =>
              DisplayLanguageController(InMemoryDisplayLanguageStore(), systemLanguage: 'en')),
          apiClientProvider.overrideWithValue(server.api),
          localReminderSchedulerProvider.overrideWithValue(_NoScheduler()),
          localReminderSyncProvider.overrideWithValue(LocalReminderSync(
            scheduler: _NoScheduler(),
            fetchPlan: server.api.localReminders,
          )),
          pushMessagingGatewayProvider.overrideWithValue(gateway),
          androidPushRegistrationProvider.overrideWithValue(_registration(gateway, server.api)),
        ],
        child: const MaterialApp(home: Scaffold(body: SingleChildScrollView(child: PushSettingsCard()))),
      ));
      await tester.pumpAndSettle();
      return (server, gateway);
    }

    bool switchValue(WidgetTester tester, String key) =>
        tester.widget<SwitchListTile>(find.byKey(Key(key))).value;

    testWidgets('switches show off until notifications are allowed, and never ask on open',
        (WidgetTester tester) async {
      final (_Server _, _FakeGateway gateway) = await pumpSettings(tester);
      // Coach alerts show only for Coaches; a lifter sees progress updates.
      expect(find.byKey(const Key('android_alerts_switch')), findsNothing);
      expect(switchValue(tester, 'android_progress_updates_switch'), isFalse);
      expect(switchValue(tester, 'android_coach_updates_switch'), isFalse);
      expect(gateway.permissionRequests, 0);
    });

    testWidgets('turning progress updates on asks, registers the phone and saves the choice',
        (WidgetTester tester) async {
      final (_Server server, _FakeGateway gateway) = await pumpSettings(tester);
      await tester.ensureVisible(find.byKey(const Key('android_progress_updates_switch')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('android_progress_updates_switch')));
      await tester.pumpAndSettle();
      expect(gateway.permissionRequests, 1);
      expect(_tokenPuts(server.requests), hasLength(1));
      expect(server.prefs['progress_updates'], isTrue);
      expect(switchValue(tester, 'android_progress_updates_switch'), isTrue);
    });

    testWidgets('a refused permission saves nothing and explains how to allow it',
        (WidgetTester tester) async {
      final (_Server server, _FakeGateway _) = await pumpSettings(tester, grant: false);
      await tester.ensureVisible(find.byKey(const Key('android_coach_updates_switch')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('android_coach_updates_switch')));
      await tester.pumpAndSettle();
      expect(server.requests.where((FakeRequest r) => r.path == '/push/preferences'), isEmpty);
      expect(_tokenPuts(server.requests), isEmpty);
      expect(find.textContaining('Notifications are blocked.'), findsOneWidget);
    });

    testWidgets('the test notification uses this phone\'s own id and can turn it on again (#1205)',
        (WidgetTester tester) async {
      final (_Server server, _FakeGateway gateway) = await pumpSettings(tester, allowed: true);
      await tester.ensureVisible(find.byKey(TestNotificationSection.sendKey));
      await tester.tap(find.byKey(TestNotificationSection.sendKey));
      await tester.pumpAndSettle();
      final FakeRequest sent =
          server.requests.singleWhere((FakeRequest r) => r.path == '/push/test');
      expect(sent.body, <String, dynamic>{'device_id': 'android-0123'});

      await tester.ensureVisible(find.byKey(TestNotificationSection.turnOnKey));
      await tester.tap(find.byKey(TestNotificationSection.turnOnKey));
      await tester.pumpAndSettle();
      expect(gateway.deletedTokens, 1);
      expect(_tokenPuts(server.requests), hasLength(1));
      expect(find.text('Send me a test notification'), findsOneWidget);
    });

    testWidgets('no test button while this phone can\'t get pushes (#1205)',
        (WidgetTester tester) async {
      await pumpSettings(tester);
      expect(find.byKey(TestNotificationSection.sendKey), findsNothing);
    });

    testWidgets('no test button while the server can\'t send to phones (#1205)',
        (WidgetTester tester) async {
      await pumpSettings(tester, allowed: true, fcmEnabled: false);
      expect(find.byKey(TestNotificationSection.sendKey), findsNothing);
    });

    testWidgets('turning Coach updates off saves without asking', (WidgetTester tester) async {
      final (_Server server, _FakeGateway gateway) = await pumpSettings(tester, allowed: true);
      expect(switchValue(tester, 'android_coach_updates_switch'), isTrue);
      await tester.ensureVisible(find.byKey(const Key('android_coach_updates_switch')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('android_coach_updates_switch')));
      await tester.pumpAndSettle();
      expect(gateway.permissionRequests, 0);
      expect(server.prefs['coach_updates'], isFalse);
    });
  });
}
