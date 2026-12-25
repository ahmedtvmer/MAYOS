import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/browser_key_value_store.dart';
import '../../../core/push_device.dart';
import '../../../core/secure_store.dart';
import '../../../providers.dart';

/// Per-account device record for the Home notifications prompt (#1199).
class NotificationsCardRecord {
  const NotificationsCardRecord({
    this.notNowCount = 0,
    this.lastNotNowAt,
    this.done = false,
  });

  final int notNowCount;
  final DateTime? lastNotNowAt;

  /// True once notifications were turned on on this device or turned off in
  /// Settings; never asks again.
  final bool done;

  static const int maxAsks = 3;
  static const Duration snoozeDuration = Duration(days: 14);

  bool canAsk(DateTime now) {
    if (done || notNowCount >= maxAsks) return false;
    final DateTime? last = lastNotNowAt;
    if (last == null) return true;
    final Duration elapsed = now.toUtc().difference(last.toUtc());
    return !elapsed.isNegative && elapsed >= snoozeDuration;
  }
}

/// Web Push browser boundary, behind a seam so widget tests can exercise the
/// web notification flows on a native host (#1199).
abstract interface class WebPushDeviceBridge {
  bool get isWeb;

  Map<String, dynamic> deviceState();

  /// Must start the browser permission prompt synchronously before any await.
  Future<Map<String, dynamic>?> enable(String publicKey);
}

class PlatformWebPushDeviceBridge implements WebPushDeviceBridge {
  const PlatformWebPushDeviceBridge();

  @override
  bool get isWeb => kIsWeb;

  @override
  Map<String, dynamic> deviceState() => pushDeviceState();

  @override
  Future<Map<String, dynamic>?> enable(String publicKey) =>
      enablePushDevice(publicKey);
}

final Provider<WebPushDeviceBridge> webPushDeviceBridgeProvider =
    Provider<WebPushDeviceBridge>((ref) => const PlatformWebPushDeviceBridge());

const MethodChannel _notificationSettingsChannel =
    MethodChannel('com.mayos/notification_settings');

Future<bool> _openAndroidNotificationSettings() async {
  try {
    return await _notificationSettingsChannel
            .invokeMethod<bool>('openAppNotificationSettings') ??
        false;
  } on Object {
    return false;
  }
}

/// Opens the Android app's system notification settings (#1199).
final Provider<Future<bool> Function()> openAppNotificationSettingsProvider =
    Provider<Future<bool> Function()>((ref) => _openAndroidNotificationSettings);

/// True while Home's Needs attention card is visible (#1199).
final StateProvider<bool> needsAttentionVisibleProvider =
    StateProvider<bool>((ref) {
  ref.watch(authControllerProvider.select((s) => s.session?.account.accountId));
  return false;
});

/// True while Home's Training paused card is visible (#1199).
final StateProvider<bool> trainingPausedVisibleProvider =
    StateProvider<bool>((ref) {
  ref.watch(authControllerProvider.select((s) => s.session?.account.accountId));
  return false;
});

/// True while the recovery-email reminder dialog is open (#1199).
final StateProvider<bool> recoveryEmailDialogActiveProvider =
    StateProvider<bool>((ref) {
  ref.watch(authControllerProvider.select((s) => s.session?.account.accountId));
  return false;
});

/// Formats a local calendar day as `yyyy-mm-dd`.
String localCalendarDay(DateTime date) {
  final String year = date.year.toString().padLeft(4, '0');
  final String month = date.month.toString().padLeft(2, '0');
  final String day = date.day.toString().padLeft(2, '0');
  return '$year-$month-$day';
}

/// Device-local, account-separated persistence for the shared Home question
/// card (#1199). Reads legacy `'1'` dismissal keys as one prior "Not now".
class HomeQuestionStore {
  HomeQuestionStore({
    required this.isWeb,
    required BrowserKeyValueStore browser,
    SecureStore? secure,
  })  : _browser = browser,
        _secure = secure ?? SecureStore();

  final bool isWeb;
  final BrowserKeyValueStore _browser;
  final SecureStore _secure;

  static String notificationsKey(String accountId) =>
      'mayos.home_question.notifications.$accountId';

  static String legacyWebDismissedKey(String accountId) =>
      'mayos.push.dismissed.$accountId';

  static String legacyAndroidDismissedKey(String accountId) =>
      'mayos.reminder_prompt.dismissed.$accountId';

  static String notificationsShownDayKey(String accountId) =>
      'mayos.home_question.notifications_shown_day.$accountId';

  static String productEmailShownDayKey(String accountId) =>
      'mayos.home_question.product_email_shown_day.$accountId';

  static String productEmailDoneKey(String accountId) =>
      'mayos.home_question.product_email.$accountId';

  Future<String?> _read(String key) async {
    if (isWeb) return _browser.getItem(key);
    return _secure.readString(key);
  }

  Future<void> _write(String key, String value) async {
    if (isWeb) {
      _browser.setItem(key, value);
      return;
    }
    await _secure.writeString(key, value);
  }

  Future<NotificationsCardRecord> readNotifications(String accountId) async {
    final String? raw = await _read(notificationsKey(accountId));
    if (raw != null && raw.isNotEmpty) {
      try {
        final Object? decoded = jsonDecode(raw);
        if (decoded is Map) {
          final Object? count = decoded['count'];
          final Object? last = decoded['last_not_now_at'];
          return NotificationsCardRecord(
            notNowCount: count is num ? count.toInt() : 0,
            lastNotNowAt: last is String ? DateTime.tryParse(last) : null,
            done: decoded['done'] == true,
          );
        }
      } on FormatException {
        // Corrupt value falls through to legacy check / default.
      }
    }
    final String legacyKey = isWeb
        ? legacyWebDismissedKey(accountId)
        : legacyAndroidDismissedKey(accountId);
    final String? legacy = await _read(legacyKey);
    if (legacy == '1') {
      // An old '1' value counts as one earlier "Not now" and may be asked again now.
      return const NotificationsCardRecord(notNowCount: 1);
    }
    return const NotificationsCardRecord();
  }

  Future<NotificationsCardRecord> recordNotificationsNotNow(
    String accountId,
    DateTime now,
  ) async {
    final NotificationsCardRecord current = await readNotifications(accountId);
    final NotificationsCardRecord next = NotificationsCardRecord(
      notNowCount: current.notNowCount + 1,
      lastNotNowAt: now.toUtc(),
      done: current.done,
    );
    await _write(
      notificationsKey(accountId),
      jsonEncode(<String, Object?>{
        'count': next.notNowCount,
        'last_not_now_at': next.lastNotNowAt?.toIso8601String(),
        'done': next.done,
      }),
    );
    return next;
  }

  Future<void> markNotificationsDone(String accountId) async {
    final NotificationsCardRecord current = await readNotifications(accountId);
    await _write(
      notificationsKey(accountId),
      jsonEncode(<String, Object?>{
        'count': current.notNowCount,
        'last_not_now_at': current.lastNotNowAt?.toIso8601String(),
        'done': true,
      }),
    );
  }

  Future<void> recordNotificationsShownDay(
    String accountId,
    DateTime now,
  ) async {
    await _write(notificationsShownDayKey(accountId), localCalendarDay(now));
  }

  Future<bool> wasNotificationsShownToday(
    String accountId,
    DateTime now,
  ) async {
    final String? day = await _read(notificationsShownDayKey(accountId));
    return day == localCalendarDay(now);
  }

  Future<void> recordProductEmailShownDay(
    String accountId,
    DateTime now,
  ) async {
    await _write(productEmailShownDayKey(accountId), localCalendarDay(now));
  }

  Future<bool> wasProductEmailShownToday(
    String accountId,
    DateTime now,
  ) async {
    final String? day = await _read(productEmailShownDayKey(accountId));
    return day == localCalendarDay(now);
  }

  Future<bool> isProductEmailDone(String accountId) async {
    return await _read(productEmailDoneKey(accountId)) == '1';
  }

  Future<void> markProductEmailDone(String accountId) async {
    await _write(productEmailDoneKey(accountId), '1');
  }
}

final Provider<HomeQuestionStore> homeQuestionStoreProvider =
    Provider<HomeQuestionStore>((ref) {
  return HomeQuestionStore(
    isWeb: ref.watch(webPushDeviceBridgeProvider).isWeb,
    browser: ref.watch(browserKeyValueStoreProvider),
  );
});

/// Runs a best-effort device-storage write without waiting and swallows both
/// synchronous and asynchronous storage errors.
void runHomeQuestionStoreWrite(Future<void> Function() write) {
  unawaited(() async {
    try {
      await write();
    } on Object {
      // Best-effort device persistence must never surface unhandled errors.
    }
  }());
}
