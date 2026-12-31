import 'dart:async';

import 'package:flutter/foundation.dart' show visibleForTesting;
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'push_receipts.dart';

/// Taps on notifications MAYOS shows itself: workout reminders (#840) and
/// pushes that arrive while the app is open or as data messages (#749, #983).
///
/// The plugin keeps one tap callback per process, so every place that
/// initializes it passes [onLocalNotificationTap]; the app routes the payload.
/// Taps that arrive before the app listens (such as a cold launch from a
/// notification) are buffered until the first listener subscribes (#1196).
final List<String> _pendingLocations = <String>[];
final List<NotificationResponse> _pendingActions = <NotificationResponse>[];
bool _launchNotificationDelivered = false;

final StreamController<String> _taps = StreamController<String>.broadcast(
  onListen: () {
    while (_pendingLocations.isNotEmpty) {
      _taps.add(_pendingLocations.removeAt(0));
    }
  },
);

/// Destinations (app locations) from tapped local notifications.
Stream<String> get localNotificationTaps => _taps.stream;

void _emitLocation(String location) {
  if (_taps.hasListener) {
    _taps.add(location);
  } else {
    _pendingLocations.add(location);
  }
}

/// Delivers the notification that launched the app from a closed state at most
/// once per process, whether local reminders or Android push checks first
/// (#1196).
void deliverLaunchNotification(NotificationAppLaunchDetails? launch) {
  if (_launchNotificationDelivered) return;
  final NotificationResponse? response = launch?.notificationResponse;
  if (launch?.didNotificationLaunchApp != true || response == null) return;
  _launchNotificationDelivered = true;
  onLocalNotificationTap(response);
}

/// Resets launch-delivery, buffer, and handler state between unit tests.
@visibleForTesting
void resetNotificationTapsForTest() {
  _pendingLocations.clear();
  _pendingActions.clear();
  _localActionHandler = null;
  _launchNotificationDelivered = false;
}

/// The plugin callback; the payload is the notification's app location.
///
/// Water and supplement reminders (#975) carry a JSON payload with their
/// buttons; those go to [localActionHandler] instead of the router.
void onLocalNotificationTap(NotificationResponse response) {
  final ReportablePush? push = ReportablePush.tryParse(response.payload);
  if (push != null) unawaited(reportPushTapped(push.receiptToken));
  // A kind-push button (#983) carries its own app location as its id.
  final String? button = response.actionId;
  if (button != null && button.startsWith('/')) {
    _emitLocation(button);
    return;
  }
  final String? payload = push == null ? response.payload : push.url;
  if (payload == null || payload.isEmpty) return;
  if (payload.startsWith('{')) {
    final void Function(NotificationResponse response)? handler =
        _localActionHandler;
    if (handler != null) {
      handler(response);
    } else {
      _pendingActions.add(response);
    }
    return;
  }
  _emitLocation(payload);
}

void Function(NotificationResponse response)? _localActionHandler;

/// Set by the reminder scheduler: handles taps on reminder buttons.
///
/// Any JSON reminder responses that arrived before the handler was attached
/// are delivered once when the handler is set (#1196).
void Function(NotificationResponse response)? get localActionHandler =>
    _localActionHandler;

set localActionHandler(void Function(NotificationResponse response)? handler) {
  _localActionHandler = handler;
  if (handler == null) return;
  while (_pendingActions.isNotEmpty) {
    handler(_pendingActions.removeAt(0));
  }
}

/// The settings every initializer uses, so the tap callback is never dropped.
const InitializationSettings mayosNotificationSettings = InitializationSettings(
  android: AndroidInitializationSettings('@mipmap/ic_launcher'),
);
