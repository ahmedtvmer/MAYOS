import 'dart:async';

import 'package:flutter_local_notifications/flutter_local_notifications.dart';

/// Taps on notifications MAYOS shows itself: workout reminders (#840) and
/// pushes that arrive while the app is open (#749).
///
/// The plugin keeps one tap callback per process, so every place that
/// initializes it passes [onLocalNotificationTap]; the app routes the payload.
final StreamController<String> _taps = StreamController<String>.broadcast();

/// Destinations (app locations) from tapped local notifications.
Stream<String> get localNotificationTaps => _taps.stream;

/// The plugin callback; the payload is the notification's app location.
///
/// Water and supplement reminders (#975) carry a JSON payload with their
/// buttons; those go to [localActionHandler] instead of the router.
void onLocalNotificationTap(NotificationResponse response) {
  // A kind-push button (#983) carries its own app location as its id.
  final String? button = response.actionId;
  if (button != null && button.startsWith('/')) {
    _taps.add(button);
    return;
  }
  final String? payload = response.payload;
  if (payload == null || payload.isEmpty) return;
  if (payload.startsWith('{')) {
    localActionHandler?.call(response);
    return;
  }
  _taps.add(payload);
}

/// Set by the reminder scheduler: handles taps on reminder buttons.
void Function(NotificationResponse response)? localActionHandler;

/// The settings every initializer uses, so the tap callback is never dropped.
const InitializationSettings mayosNotificationSettings = InitializationSettings(
  android: AndroidInitializationSettings('@mipmap/ic_launcher'),
);
