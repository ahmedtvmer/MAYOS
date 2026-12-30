import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';

import 'api_client.dart';
import 'local_reminders.dart' show dailyReminderBackgroundAction;
import 'notification_taps.dart';
import 'push_receipts.dart';
import 'secure_store.dart';

/// The Android notification channel server pushes use; the server's FCM
/// message names the same id (`service/fcm_push.py`, #749).
const String mayosUpdatesChannelId = 'mayos_updates';

/// A kind-push message with buttons (#983): the server sends it as data, and
/// MAYOS shows it with its buttons. Each button's id is the app location it
/// opens; the app runs the action there (20 min, Tomorrow, Keep Strict).
Future<void> showDataPush(
  FlutterLocalNotificationsPlugin plugin,
  Map<String, dynamic> data, {
  String channelName = 'MAYOS',
}) async {
  final Object? title = data['title'];
  final Object? body = data['body'];
  final Object? tag = data['tag'];
  if (title is! String || body is! String) return;
  final List<AndroidNotificationAction> actions = <AndroidNotificationAction>[];
  final Object? rawActions = data['actions'];
  if (rawActions is String) {
    try {
      for (final Object? item in jsonDecode(rawActions) as List<Object?>) {
        if (item is Map && item['url'] is String && item['title'] is String) {
          final String url = item['url'] as String;
          if (!url.startsWith('/')) continue;
          actions.add(AndroidNotificationAction(url, item['title'] as String,
              showsUserInterface: true, cancelNotification: true));
        }
      }
    } on Object {
      // A malformed button list still shows the message.
    }
  }
  final int id = (tag is String ? tag : title).hashCode & 0x7fffffff;
  await plugin.show(
    id: id,
    title: title,
    body: body,
    notificationDetails: NotificationDetails(
      android: AndroidNotificationDetails(
        mayosUpdatesChannelId,
        channelName,
        importance: Importance.high,
        priority: Priority.high,
        visibility: NotificationVisibility.public,
        autoCancel: true,
        actions: actions.take(2).toList(),
      ),
    ),
    payload: pushTapPayload(data),
  );
  await _reportShown(plugin, data, (ActiveNotification shown) => shown.id == id);
}

Future<void> _reportShown(
  FlutterLocalNotificationsPlugin plugin,
  Map<String, dynamic> data,
  bool Function(ActiveNotification notification) isThisPush,
) =>
    reportPushShown(
      receiptToken: receiptTokenOf(data),
      activeNotifications: plugin.getActiveNotifications,
      isThisPush: isThisPush,
    );

/// FCM messages while MAYOS is closed: runs in a background isolate. MAYOS
/// shows data messages itself; Android shows the others, and MAYOS only
/// reports that they reached the notification shade (#1205).
@pragma('vm:entry-point')
Future<void> mayosBackgroundMessage(RemoteMessage message) async {
  try {
    final FlutterLocalNotificationsPlugin plugin = FlutterLocalNotificationsPlugin();
    if (message.notification != null) {
      final Object? tag = message.data['tag'];
      await _reportShown(plugin, message.data,
          (ActiveNotification shown) => tag is String && shown.tag == tag);
      return;
    }
    await plugin.initialize(settings: mayosNotificationSettings);
    await showDataPush(plugin, message.data);
  } on Object {
    // Best-effort: the Home card still has the same way forward.
  }
}

/// Firebase Cloud Messaging behind a seam, so tests use a fake (#749).
abstract class PushMessagingGateway {
  bool get isSupported;

  /// Whether the Player has allowed notifications; never prompts.
  Future<bool> hasPermission();

  /// Asks for notification permission (Android 13+). Only call from a tap.
  Future<bool> requestPermission();

  Future<String?> token();
  Stream<String> get tokenRefreshes;
  Future<void> deleteToken();

  /// App locations from tapped pushes, including the one that launched the app.
  Stream<String> get openedLocations;
}

class NoopPushMessagingGateway implements PushMessagingGateway {
  const NoopPushMessagingGateway();

  @override
  bool get isSupported => false;
  @override
  Future<bool> hasPermission() async => false;
  @override
  Future<bool> requestPermission() async => false;
  @override
  Future<String?> token() async => null;
  @override
  Stream<String> get tokenRefreshes => const Stream<String>.empty();
  @override
  Future<void> deleteToken() async {}
  @override
  Stream<String> get openedLocations => const Stream<String>.empty();
}

/// Android: Firebase Messaging for delivery, the local notifications plugin
/// for the channel and for pushes that arrive while MAYOS is open.
class FirebasePushMessagingGateway implements PushMessagingGateway {
  FirebasePushMessagingGateway({
    required String Function() channelName,
    required String Function() channelDescription,
  })  : _channelName = channelName,
        _channelDescription = channelDescription;

  final String Function() _channelName;
  final String Function() _channelDescription;
  final FlutterLocalNotificationsPlugin _local = FlutterLocalNotificationsPlugin();
  // Single-subscription, so the tap that launched the app is buffered until
  // the app listens.
  final StreamController<String> _opened = StreamController<String>();
  Future<FirebaseMessaging?>? _ready;

  Future<FirebaseMessaging?> _messaging() => _ready ??= () async {
        try {
          await Firebase.initializeApp();
          await _local.initialize(
            settings: mayosNotificationSettings,
            onDidReceiveNotificationResponse: onLocalNotificationTap,
            // Same background handler as the reminders, or a later init drops it.
            onDidReceiveBackgroundNotificationResponse: dailyReminderBackgroundAction,
          );
          // A kind-push shown while closed is a local notification; its tap or
          // action button arrives through launch details, not FCM's
          // getInitialMessage (#1196).
          deliverLaunchNotification(
            await _local.getNotificationAppLaunchDetails(),
          );
          await _local
              .resolvePlatformSpecificImplementation<
                  AndroidFlutterLocalNotificationsPlugin>()
              ?.createNotificationChannel(AndroidNotificationChannel(
                mayosUpdatesChannelId,
                _channelName(),
                description: _channelDescription(),
                importance: Importance.high,
              ));
          // Pushes with buttons arrive as data messages (#983); the app shows
          // them, also while it is closed.
          FirebaseMessaging.onBackgroundMessage(mayosBackgroundMessage);
          final FirebaseMessaging messaging = FirebaseMessaging.instance;
          FirebaseMessaging.onMessage.listen(_showWhileOpen);
          FirebaseMessaging.onMessageOpenedApp.listen(_openMessage);
          final RemoteMessage? launch = await messaging.getInitialMessage();
          if (launch != null) _openMessage(launch);
          return messaging;
        } on Object {
          // No Google Play services or Firebase config: push stays off.
          return null;
        }
      }();

  void _openMessage(RemoteMessage message) {
    final String? receiptToken = receiptTokenOf(message.data);
    if (receiptToken != null) unawaited(reportPushTapped(receiptToken));
    final Object? location = message.data['url'];
    if (location is String && location.isNotEmpty) _opened.add(location);
  }

  /// FCM shows nothing while the app is in the foreground; MAYOS shows the
  /// same lock-screen-safe copy itself.
  Future<void> _showWhileOpen(RemoteMessage message) async {
    final RemoteNotification? notification = message.notification;
    if (notification == null) {
      await showDataPush(_local, message.data, channelName: _channelName());
      return;
    }
    final Object? tag = message.data['tag'];
    final int id = (tag is String ? tag : notification.hashCode.toString()).hashCode & 0x7fffffff;
    await _local.show(
      id: id,
      title: notification.title,
      body: notification.body,
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails(
          mayosUpdatesChannelId,
          _channelName(),
          channelDescription: _channelDescription(),
          importance: Importance.high,
          priority: Priority.high,
          visibility: NotificationVisibility.public,
          autoCancel: true,
        ),
      ),
      payload: pushTapPayload(message.data),
    );
    await _reportShown(
        _local, message.data, (ActiveNotification shown) => shown.id == id);
  }

  @override
  bool get isSupported => true;

  @override
  Future<bool> hasPermission() async {
    final FirebaseMessaging? messaging = await _messaging();
    if (messaging == null) return false;
    final NotificationSettings settings = await messaging.getNotificationSettings();
    return settings.authorizationStatus == AuthorizationStatus.authorized;
  }

  @override
  Future<bool> requestPermission() async {
    final FirebaseMessaging? messaging = await _messaging();
    if (messaging == null) return false;
    final NotificationSettings settings = await messaging.requestPermission();
    return settings.authorizationStatus == AuthorizationStatus.authorized;
  }

  @override
  Future<String?> token() async => (await _messaging())?.getToken();

  @override
  Stream<String> get tokenRefreshes async* {
    final FirebaseMessaging? messaging = await _messaging();
    if (messaging != null) yield* messaging.onTokenRefresh;
  }

  @override
  Future<void> deleteToken() async => (await _messaging())?.deleteToken();

  @override
  Stream<String> get openedLocations {
    unawaited(_messaging());
    return _opened.stream;
  }
}

PushMessagingGateway platformPushMessagingGateway({
  required String Function() channelName,
  required String Function() channelDescription,
}) {
  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    return FirebasePushMessagingGateway(
      channelName: channelName,
      channelDescription: channelDescription,
    );
  }
  return const NoopPushMessagingGateway();
}

/// A random id for this installation, so each phone keeps its own token row.
abstract class PushDeviceIdStore {
  Future<String> deviceId();
}

class SecurePushDeviceIdStore implements PushDeviceIdStore {
  SecurePushDeviceIdStore({SecureStore? store}) : _store = store ?? SecureStore();

  static const String _key = 'mayos.push.android_device_id';
  final SecureStore _store;
  Future<String>? _id;

  @override
  Future<String> deviceId() => _id ??= () async {
        final String? saved = await _store.readString(_key);
        if (saved != null && RegExp(r'^android-[0-9a-f]{32}$').hasMatch(saved)) {
          return saved;
        }
        final Random random = Random.secure();
        final String id = 'android-${List<String>.generate(
          16,
          (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'),
        ).join()}';
        await _store.writeString(_key, id);
        return id;
      }();
}

/// Keeps this phone's FCM token registered for the signed-in account (#749).
///
/// Never asks for permission by itself: [sync] registers only when the Player
/// already allowed notifications; [enable] is for a Settings tap.
class AndroidPushRegistration {
  AndroidPushRegistration({
    required this.gateway,
    required ApiClient api,
    required PushDeviceIdStore deviceIds,
    required bool Function() signedIn,
  })  : _api = api,
        _deviceIds = deviceIds,
        _signedIn = signedIn;

  final PushMessagingGateway gateway;
  final ApiClient _api;
  final PushDeviceIdStore _deviceIds;
  final bool Function() _signedIn;
  StreamSubscription<String>? _refreshes;

  Future<String> deviceId() => _deviceIds.deviceId();

  /// Registers the current token when allowed and the server can send.
  Future<void> sync() async {
    if (!gateway.isSupported || !_signedIn()) return;
    try {
      if (!await gateway.hasPermission()) return;
      await _register();
      _listenForRefreshes();
    } on Object {
      // Best-effort: the next start or resume tries again.
    }
  }

  /// From a Settings tap: asks for permission, then registers.
  Future<bool> enable() async {
    if (!gateway.isSupported) return false;
    final bool granted = await gateway.requestPermission();
    if (!granted) return false;
    await sync();
    return true;
  }

  /// The push service forgot this phone (#1205): gets a new token and registers
  /// it. False when notifications aren't allowed; throws when it fails.
  Future<bool> renew() async {
    if (!gateway.isSupported || !await gateway.requestPermission()) return false;
    await gateway.deleteToken();
    await _register();
    _listenForRefreshes();
    return true;
  }

  void _listenForRefreshes() {
    _refreshes ??= gateway.tokenRefreshes.listen((String token) {
      if (_signedIn()) unawaited(_send(token).catchError((Object _) {}));
    });
  }

  /// Before sign-out: the server forgets this phone and the token is revoked,
  /// so the next account on this phone gets a fresh one.
  Future<void> detach() async {
    if (!gateway.isSupported) return;
    await _refreshes?.cancel();
    _refreshes = null;
    try {
      await _api.deletePushSubscription(await deviceId());
    } on Object {
      // Revoking the token below still stops delivery to this phone.
    }
    try {
      await gateway.deleteToken();
    } on Object {
      // An unavailable Firebase must never trap someone in their account.
    }
  }

  Future<void> _register() async {
    final Map<String, dynamic> status = await _api.pushStatus(await deviceId());
    if (status['fcm_enabled'] != true) return;
    final String? token = await gateway.token();
    if (token != null && token.isNotEmpty) await _send(token);
  }

  Future<void> _send(String token) async =>
      _api.registerFcmToken(await deviceId(), token);
}
