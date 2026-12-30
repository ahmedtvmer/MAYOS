import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show visibleForTesting;
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'config.dart';

/// Tells the server that a push was shown or tapped on this phone (#1205).
///
/// A report carries only the push's one-delivery token: no text, no account.

/// Sent when this phone registers for pushes: this build reports them.
const String pushReceiptsHeader = 'X-MAYOS-Push-Receipts';

const String _tokenKey = 'receipt_token';

typedef PushReceiptSender = Future<void> Function(String token, String kind);

/// Replaced in tests; also runs in the background isolate, without sign-in.
@visibleForTesting
PushReceiptSender pushReceiptSender = postPushReceipt;

Future<void> postPushReceipt(String token, String kind) async {
  const Duration limit = Duration(seconds: 10);
  final Dio dio = Dio(BaseOptions(
    baseUrl: apiBaseUrl,
    connectTimeout: limit,
    sendTimeout: limit,
    receiveTimeout: limit,
  ));
  try {
    await dio.post<dynamic>('/push/receipts',
        data: <String, String>{'token': token, 'kind': kind});
  } finally {
    dio.close();
  }
}

/// The receipt token in an FCM message's data, or null from an older server.
String? receiptTokenOf(Map<String, dynamic> data) {
  final Object? token = data[_tokenKey];
  return token is String && token.isNotEmpty ? token : null;
}

/// The payload of a push MAYOS shows itself: its app location, with the
/// receipt token when there is one.
String? pushTapPayload(Map<String, dynamic> data) {
  final Object? url = data['url'];
  final String? location = url is String ? url : null;
  final String? token = receiptTokenOf(data);
  if (token == null) return location;
  return jsonEncode(<String, String?>{_tokenKey: token, 'url': location});
}

/// A tapped push that can be reported, read back from [pushTapPayload].
class ReportablePush {
  const ReportablePush._(this.receiptToken, this.url);

  final String receiptToken;
  final String? url;

  /// Null for a plain location and for the reminders' own JSON payloads.
  static ReportablePush? tryParse(String? payload) {
    if (payload == null || !payload.startsWith('{')) return null;
    try {
      final Object? json = jsonDecode(payload);
      if (json is! Map<String, dynamic>) return null;
      final String? token = receiptTokenOf(json);
      if (token == null) return null;
      final Object? url = json['url'];
      return ReportablePush._(token, url is String ? url : null);
    } on FormatException {
      return null;
    }
  }
}

Future<void> reportPushTapped(String token) => _report(token, 'tapped');

/// Reports "shown" once the notification is really in the shade.
///
/// Android draws a system push a moment after MAYOS hears about it, so this
/// looks a few times. A blocked notification never appears and is never
/// reported.
Future<void> reportPushShown({
  required String? receiptToken,
  required Future<List<ActiveNotification>> Function() activeNotifications,
  required bool Function(ActiveNotification notification) isThisPush,
  int looks = 8,
  Duration between = const Duration(milliseconds: 500),
}) async {
  if (receiptToken == null) return;
  try {
    for (int look = 0; look < looks; look++) {
      if (look > 0) await Future<void>.delayed(between);
      if ((await activeNotifications()).any(isThisPush)) {
        await _report(receiptToken, 'shown');
        return;
      }
    }
  } on Object {
    // The list can't be read: the push stays "not shown".
  }
}

Future<void> _report(String token, String kind) async {
  try {
    await pushReceiptSender(token, kind);
  } on Object {
    // Best-effort: a lost report never affects the notification.
  }
}
