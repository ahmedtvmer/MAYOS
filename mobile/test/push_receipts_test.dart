import 'dart:convert';

import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/api_client.dart';
import 'package:mayos_mobile/src/core/notification_taps.dart';
import 'package:mayos_mobile/src/core/push_receipts.dart';
import 'package:mayos_mobile/src/core/token_store.dart';

import 'support/fake_api_adapter.dart';

/// The Android app reports shown and tapped pushes (#1205).
void main() {
  final List<(String, String)> reports = <(String, String)>[];

  setUp(() {
    reports.clear();
    resetNotificationTapsForTest();
    pushReceiptSender = (String token, String kind) async => reports.add((token, kind));
  });
  tearDown(() {
    resetNotificationTapsForTest();
    pushReceiptSender = postPushReceipt;
  });

  Future<void> shown(List<List<ActiveNotification>> looks, {String? token = 'tok-1'}) {
    int look = 0;
    return reportPushShown(
      receiptToken: token,
      activeNotifications: () async => looks[look++],
      isThisPush: (ActiveNotification n) => n.tag == 'event-1',
      looks: looks.length,
      between: Duration.zero,
    );
  }

  const ActiveNotification mine = ActiveNotification(id: 0, tag: 'event-1');
  const ActiveNotification other = ActiveNotification(id: 0, tag: 'event-2');

  group('shown', () {
    test('is reported once, when the notification appears', () async {
      await shown(<List<ActiveNotification>>[
        <ActiveNotification>[other],
        <ActiveNotification>[other, mine],
        <ActiveNotification>[mine],
      ]);
      expect(reports, <(String, String)>[('tok-1', 'shown')]);
    });

    test('is not reported for a notification the phone blocked', () async {
      await shown(<List<ActiveNotification>>[
        <ActiveNotification>[other],
        <ActiveNotification>[],
      ]);
      expect(reports, isEmpty);
    });

    test('an older server sends no token, so nothing is checked', () async {
      await shown(<List<ActiveNotification>>[], token: null);
      expect(reports, isEmpty);
    });

    test('a failed report or list never throws', () async {
      pushReceiptSender = (String _, String __) async => throw StateError('offline');
      await shown(<List<ActiveNotification>>[<ActiveNotification>[mine]]);
      await reportPushShown(
        receiptToken: 'tok-1',
        activeNotifications: () async => throw StateError('unavailable'),
        isThisPush: (_) => true,
      );
    });
  });

  group('tapped', () {
    NotificationResponse tap(String? payload, {String? button}) => NotificationResponse(
          notificationResponseType: button == null
              ? NotificationResponseType.selectedNotification
              : NotificationResponseType.selectedNotificationAction,
          actionId: button,
          payload: payload,
        );
    final String payload = pushTapPayload(<String, dynamic>{
      'url': '/home?push=player',
      'receipt_token': 'tok-1',
      'title': 'never kept',
    })!;

    test('reports the token and opens the same location', () async {
      final Future<String> opened = localNotificationTaps.first;
      onLocalNotificationTap(tap(payload));
      expect(await opened, '/home?push=player');
      expect(reports, <(String, String)>[('tok-1', 'tapped')]);
      expect(payload, isNot(contains('never kept')));
    });

    test('a button reports the tap and opens its own location', () async {
      final Future<String> opened = localNotificationTaps.first;
      onLocalNotificationTap(tap(payload, button: '/home?nudge=short'));
      expect(await opened, '/home?nudge=short');
      expect(reports, <(String, String)>[('tok-1', 'tapped')]);
    });

    test('a push without a token still opens and reports nothing', () async {
      final String? plain = pushTapPayload(<String, dynamic>{'url': '/home?push=player'});
      expect(plain, '/home?push=player');
      final Future<String> opened = localNotificationTaps.first;
      onLocalNotificationTap(tap(plain));
      expect(await opened, '/home?push=player');
      expect(reports, isEmpty);
    });

    test('water and supplement reminders keep their own handler', () {
      final List<NotificationResponse> handled = <NotificationResponse>[];
      localActionHandler = handled.add;
      onLocalNotificationTap(tap(jsonEncode(<String, String>{'kind': 'water'})));
      expect(handled, hasLength(1));
      expect(reports, isEmpty);
    });
  });

  test('registering this phone says that it reports', () async {
    final List<FakeRequest> requests = <FakeRequest>[];
    final InMemoryTokenStore tokens = InMemoryTokenStore();
    await tokens.save('player-token');
    final ApiClient api = ApiClient(
      tokens: tokens,
      baseUrl: 'http://test.local',
      adapter: FakeApiAdapter((FakeRequest request) {
        requests.add(request);
        return const FakeResponse(200, <String, dynamic>{'ok': true});
      }),
    );
    await api.registerFcmToken('android-1', 'token-1');
    expect(requests.single.headers[pushReceiptsHeader], '1');
    expect(requests.single.headers['Authorization'], 'Bearer player-token');
  });
}
