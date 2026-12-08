import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest_all.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import 'notification_taps.dart';

/// One workout reminder the server planned for this device (#840).
@immutable
class PlannedReminder {
  const PlannedReminder({
    required this.date,
    required this.at,
    required this.title,
    required this.body,
    required this.url,
  });

  factory PlannedReminder.fromJson(Map<String, dynamic> json) =>
      PlannedReminder(
        date: json['date'] as String,
        at: DateTime.parse(json['at'] as String),
        title: json['title'] as String,
        body: json['body'] as String,
        url: json['url'] as String,
      );

  /// The Player-local training day, `yyyy-mm-dd`.
  final String date;

  /// When the reminder fires, as an absolute instant.
  final DateTime at;
  final String title;
  final String body;
  final String url;
}

/// A water or supplement reminder (#975), with its action button.
@immutable
class DailyReminder {
  const DailyReminder({
    required this.kind,
    required this.key,
    required this.at,
    required this.title,
    required this.body,
    required this.actionLabel,
    required this.laterLabel,
    required this.sleepAt,
    required this.date,
    this.supplementId,
    this.dose,
    this.doses = const <Map<String, dynamic>>[],
    this.water = false,
  });

  factory DailyReminder.fromJson(Map<String, dynamic> json) => DailyReminder(
        kind: json['kind'] as String,
        key: json['key'] as String,
        at: DateTime.parse(json['at'] as String),
        title: json['title'] as String,
        body: json['body'] as String,
        actionLabel: json['action_label'] as String,
        laterLabel: json['later_label'] as String,
        sleepAt: DateTime.parse(json['sleep_at'] as String),
        date: json['date'] as String,
        supplementId: json['supplement_id'] as String?,
        dose: (json['dose'] as num?)?.toInt(),
        doses: <Map<String, dynamic>>[
          for (final Object? item in (json['doses'] as List<Object?>? ?? const <Object?>[]))
            if (item is Map) Map<String, dynamic>.from(item),
        ],
        water: json['water'] == true,
      );

  /// water or supplement.
  final String kind;
  final String key;
  final DateTime at;
  final String title;
  final String body;
  final String actionLabel;
  final String laterLabel;

  /// When Sleep hours start: "Later" never moves the reminder past this.
  final DateTime sleepAt;
  final String date;
  final String? supplementId;
  final int? dose;

  /// A grouped reminder (#983): every supplement dose due together, and
  /// whether a glass of water joined them. "All taken" / "Done" logs them all.
  final List<Map<String, dynamic>> doses;
  final bool water;

  /// The button's action for this reminder's kind.
  String get action => actionForKind(kind);

  /// What the action handler needs, kept in the notification payload.
  String toPayload() => jsonEncode(<String, dynamic>{
        'kind': kind,
        'date': date,
        'title': title,
        'body': body,
        'action_label': actionLabel,
        'later_label': laterLabel,
        'sleep_at': sleepAt.toUtc().toIso8601String(),
        if (supplementId != null) 'supplement_id': supplementId,
        if (dose != null) 'dose': dose,
        if (kind == 'group') 'doses': doses,
        if (kind == 'group') 'water': water,
      });
}

/// The button's action for a water, supplement or grouped reminder.
String actionForKind(Object? kind) => switch (kind) {
      'water' => DailyReminderAction.logWater,
      'group' => DailyReminderAction.doneGroup,
      _ => DailyReminderAction.takeSupplement,
    };

/// An action tapped on a water or supplement reminder (#975).
@immutable
class DailyReminderAction {
  const DailyReminderAction({required this.action, required this.payload});
  static const String logWater = 'water_add';
  static const String takeSupplement = 'supplement_taken';
  static const String doneGroup = 'group_done';
  static const String later = 'later';

  /// water_add or supplement_taken.
  final String action;
  final Map<String, dynamic> payload;
}

/// When "Later" should ask again: 30 minutes on, or never if Sleep hours start first.
DateTime? laterTime(DateTime now, DateTime sleepAt) {
  final DateTime next = now.add(const Duration(minutes: 30));
  return next.isBefore(sleepAt) ? next : null;
}

/// Schedules workout reminders as local notifications, so they fire offline
/// (#840). Android gets the real implementation; elsewhere it is a no-op.
abstract class LocalReminderScheduler {
  bool get isSupported;

  /// Asks for the Android 13+ notification permission. True when granted.
  Future<bool> requestPermission();

  /// Replaces every scheduled workout reminder with [reminders].
  Future<void> replaceAll(List<PlannedReminder> reminders);

  /// Replaces every scheduled water and supplement reminder (#975).
  Future<void> replaceDaily(List<DailyReminder> reminders);

  /// Receives "+ Glass" and "Taken" taps; set once the app can call the API.
  set onAction(void Function(DailyReminderAction action)? handler);
}

class NoopLocalReminderScheduler implements LocalReminderScheduler {
  const NoopLocalReminderScheduler();

  @override
  bool get isSupported => false;

  @override
  Future<bool> requestPermission() async => false;

  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {}

  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {}

  @override
  set onAction(void Function(DailyReminderAction action)? handler) {}
}

/// The reminders still worth scheduling: future ones, at most [maxReminders].
List<PlannedReminder> remindersToSchedule(
  List<PlannedReminder> plan, {
  required DateTime now,
  int maxReminders = AndroidLocalReminderScheduler.maxReminders,
}) =>
    plan.where((PlannedReminder item) => item.at.isAfter(now)).take(maxReminders).toList();

/// Android: inexact, allow-while-idle notifications. Exact alarms stay for the
/// rest timer only (#840). The plugin's boot receiver restores them after a
/// reboot (`RECEIVE_BOOT_COMPLETED`).
class AndroidLocalReminderScheduler implements LocalReminderScheduler {
  AndroidLocalReminderScheduler({
    String Function()? channelName,
    String Function()? channelDescription,
  })  : _channelName = channelName ?? (() => 'Workout reminders'),
        _channelDescription =
            channelDescription ?? (() => 'Reminders on your training days');

  /// One id per planned day; the server plans at most 14.
  static const int maxReminders = 14;
  static const int _firstId = 526000;
  static const String _channel = 'mayos_workout_reminders';

  final String Function() _channelName;
  final String Function() _channelDescription;
  final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();
  Future<void>? _init;

  Future<void> _ensureInitialized() => _init ??= () async {
        // Reminder buttons arrive through the one shared tap callback.
        localActionHandler = _received;
        try {
          tzdata.initializeTimeZones();
        } on Object {
          // Scheduling below uses UTC instants, which need no local zone.
        }
        // Shared with push (#749) so a tap on a reminder opens its screen.
        await _plugin.initialize(
          settings: mayosNotificationSettings,
          onDidReceiveNotificationResponse: onLocalNotificationTap,
          onDidReceiveBackgroundNotificationResponse: dailyReminderBackgroundAction,
        );
        // An action that started the app arrives here, not in the callback.
        final NotificationAppLaunchDetails? launch =
            await _plugin.getNotificationAppLaunchDetails();
        final NotificationResponse? response = launch?.notificationResponse;
        if (launch?.didNotificationLaunchApp == true && response != null) {
          _received(response);
        }
      }();

  void Function(DailyReminderAction action)? _handler;
  DailyReminderAction? _pending;

  @override
  set onAction(void Function(DailyReminderAction action)? handler) {
    _handler = handler;
    final DailyReminderAction? pending = _pending;
    if (handler != null && pending != null) {
      _pending = null;
      handler(pending);
    }
    // Initialized now so a tap that started the app is delivered; best-effort
    // like every other plugin call (unavailable in tests and on old devices).
    if (handler != null) {
      unawaited(() async {
        try {
          await _ensureInitialized();
        } on Object {
          _init = null;
        }
      }());
    }
  }

  void _received(NotificationResponse response) {
    final String? action = response.actionId;
    final String? payload = response.payload;
    if (action == null || payload == null || !payload.startsWith('{')) return;
    final Map<String, dynamic> data =
        Map<String, dynamic>.from(jsonDecode(payload) as Map);
    if (action == DailyReminderAction.later) {
      unawaited(scheduleLater(_plugin, data, DateTime.now()));
      return;
    }
    final DailyReminderAction tapped =
        DailyReminderAction(action: action, payload: data);
    final void Function(DailyReminderAction action)? handler = _handler;
    if (handler == null) {
      _pending = tapped;
    } else {
      handler(tapped);
    }
  }

  /// Water and supplements: their own channel and id range (#975).
  static const int maxDaily = 64;
  static const int _firstDailyId = 527000;
  static const int laterId = 527999;
  static const String dailyChannel = 'mayos_daily_reminders';

  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {
    try {
      await _ensureInitialized();
      for (int index = 0; index < maxDaily; index++) {
        await _plugin.cancel(id: _firstDailyId + index);
      }
      final DateTime now = DateTime.now();
      final List<DailyReminder> due = reminders
          .where((DailyReminder item) => item.at.isAfter(now))
          .take(maxDaily)
          .toList();
      for (int index = 0; index < due.length; index++) {
        final DailyReminder reminder = due[index];
        await _plugin.zonedSchedule(
          id: _firstDailyId + index,
          scheduledDate: tz.TZDateTime.from(reminder.at.toUtc(), tz.UTC),
          title: reminder.title,
          body: reminder.body,
          notificationDetails: dailyDetails(
            _dailyChannelName(),
            actionLabel: reminder.actionLabel,
            laterLabel: reminder.laterLabel,
            action: reminder.action,
          ),
          androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
          payload: reminder.toPayload(),
        );
      }
    } on Object {
      // Best-effort: an unavailable plugin keeps whatever was scheduled.
    }
  }

  String _dailyChannelName() => 'Water and supplements';

  AndroidFlutterLocalNotificationsPlugin? get _android =>
      _plugin.resolvePlatformSpecificImplementation<
          AndroidFlutterLocalNotificationsPlugin>();

  @override
  bool get isSupported => true;

  @override
  Future<bool> requestPermission() async {
    try {
      await _ensureInitialized();
      return await _android?.requestNotificationsPermission() ?? false;
    } on Object {
      return false;
    }
  }

  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {
    try {
      await _ensureInitialized();
      for (int index = 0; index < maxReminders; index++) {
        await _plugin.cancel(id: _firstId + index);
      }
      final NotificationDetails details = NotificationDetails(
        android: AndroidNotificationDetails(
          _channel,
          _channelName(),
          channelDescription: _channelDescription(),
          importance: Importance.defaultImportance,
          priority: Priority.defaultPriority,
          // Lock-screen safe: the copy names no exercise or health detail.
          visibility: NotificationVisibility.public,
          autoCancel: true,
        ),
      );
      final List<PlannedReminder> due =
          remindersToSchedule(reminders, now: DateTime.now());
      for (int index = 0; index < due.length; index++) {
        final PlannedReminder reminder = due[index];
        await _plugin.zonedSchedule(
          id: _firstId + index,
          scheduledDate: tz.TZDateTime.from(reminder.at.toUtc(), tz.UTC),
          title: reminder.title,
          body: reminder.body,
          notificationDetails: details,
          androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
          payload: reminder.url,
        );
      }
    } on Object {
      // Best-effort: an unavailable plugin keeps whatever was scheduled.
    }
  }
}

LocalReminderScheduler platformLocalReminderScheduler({
  String Function()? channelName,
  String Function()? channelDescription,
}) {
  if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
    return AndroidLocalReminderScheduler(
      channelName: channelName,
      channelDescription: channelDescription,
    );
  }
  return const NoopLocalReminderScheduler();
}

/// Fetches the server's reminder plan and hands it to the scheduler (#840).
///
/// A failed fetch (offline, signed out) leaves the existing schedule as it is,
/// so reminders already planned still fire.
class LocalReminderSync {
  LocalReminderSync({
    required this.scheduler,
    required Future<Map<String, dynamic>> Function() fetchPlan,
    bool Function()? canSync,
  })  : _fetchPlan = fetchPlan,
        _canSync = canSync ?? (() => true);

  final LocalReminderScheduler scheduler;
  final Future<Map<String, dynamic>> Function() _fetchPlan;
  final bool Function() _canSync;
  Future<void>? _running;

  Future<void> sync() {
    if (!scheduler.isSupported || !_canSync()) return Future<void>.value();
    return _running ??= _sync().whenComplete(() => _running = null);
  }

  /// Removes every scheduled reminder, as on sign-out.
  Future<void> clear() async {
    if (!scheduler.isSupported) return;
    await scheduler.replaceAll(const <PlannedReminder>[]);
    await scheduler.replaceDaily(const <DailyReminder>[]);
  }

  Future<void> _sync() async {
    final Map<String, dynamic> plan;
    try {
      plan = await _fetchPlan();
    } on Object {
      return;
    }
    final List<PlannedReminder> reminders = <PlannedReminder>[
      for (final Object? item in (plan['reminders'] as List<Object?>? ?? const <Object?>[]))
        if (item is Map) PlannedReminder.fromJson(Map<String, dynamic>.from(item)),
    ];
    await scheduler.replaceAll(reminders);
    await scheduler.replaceDaily(<DailyReminder>[
      for (final Object? item in (plan['daily'] as List<Object?>? ?? const <Object?>[]))
        if (item is Map) DailyReminder.fromJson(Map<String, dynamic>.from(item)),
    ]);
  }
}

/// The notification look for water and supplement reminders, with buttons.
NotificationDetails dailyDetails(
  String channelName, {
  required String actionLabel,
  required String laterLabel,
  required String action,
}) =>
    NotificationDetails(
      android: AndroidNotificationDetails(
        AndroidLocalReminderScheduler.dailyChannel,
        channelName,
        importance: Importance.defaultImportance,
        priority: Priority.defaultPriority,
        visibility: NotificationVisibility.public,
        autoCancel: true,
        actions: <AndroidNotificationAction>[
          // Opens the app, which logs the glass or the dose.
          AndroidNotificationAction(action, actionLabel,
              showsUserInterface: true, cancelNotification: true),
          AndroidNotificationAction(DailyReminderAction.later, laterLabel,
              cancelNotification: true),
        ],
      ),
    );

/// Asks again in 30 minutes, unless Sleep hours start first (#975).
Future<void> scheduleLater(FlutterLocalNotificationsPlugin plugin,
    Map<String, dynamic> data, DateTime now) async {
  final DateTime? at =
      laterTime(now, DateTime.parse(data['sleep_at'] as String));
  if (at == null) return;
  await plugin.zonedSchedule(
    id: AndroidLocalReminderScheduler.laterId,
    scheduledDate: tz.TZDateTime.from(at.toUtc(), tz.UTC),
    title: data['title'] as String,
    body: data['body'] as String,
    notificationDetails: dailyDetails(
      'Water and supplements',
      actionLabel: data['action_label'] as String,
      laterLabel: data['later_label'] as String,
      action: actionForKind(data['kind']),
    ),
    androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
    payload: jsonEncode(data),
  );
}

/// "Later" tapped while the app is closed: runs in a background isolate.
@pragma('vm:entry-point')
void dailyReminderBackgroundAction(NotificationResponse response) {
  final String? payload = response.payload;
  if (response.actionId != DailyReminderAction.later ||
      payload == null ||
      !payload.startsWith('{')) {
    return;
  }
  final FlutterLocalNotificationsPlugin plugin =
      FlutterLocalNotificationsPlugin();
  unawaited(() async {
    try {
      tzdata.initializeTimeZones();
      await plugin.initialize(
        settings: const InitializationSettings(
          android: AndroidInitializationSettings('@mipmap/ic_launcher'),
        ),
      );
      await scheduleLater(plugin,
          Map<String, dynamic>.from(jsonDecode(payload) as Map), DateTime.now());
    } on Object {
      // Best-effort: the next planned reminder still fires.
    }
  }());
}
