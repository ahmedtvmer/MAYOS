import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/display_language/controller.dart';
import '../../core/push_device.dart';
import '../../providers.dart';
import '../player/dashboard/home_question_store.dart';
import 'daily_reminder_settings.dart';
import 'kind_push_settings.dart';
import 'test_notification_section.dart';
import '../../core/display_language/settings_copy.dart';

/// Full notification settings card for Settings (web push or Android local
/// reminders).
class PushSettingsCard extends ConsumerStatefulWidget {
  const PushSettingsCard({super.key});

  @override
  ConsumerState<PushSettingsCard> createState() => _PushSettingsCardState();
}

class _PushSettingsCardState extends ConsumerState<PushSettingsCard> {
  Map<String, dynamic>? _status;
  Map<String, dynamic> _device = <String, dynamic>{};
  bool _busy = false;
  bool _failed = false;
  String? _accountId;

  bool get _ar => ref.read(displayLanguageProvider).startsWith('ar');
  SettingsCopy get _ui => SettingsCopy(ref.read(displayLanguageProvider));
  String _copy(String en, String ar) => _ar ? ar : en;
  Map<String, dynamic> get _prefs =>
      Map<String, dynamic>.from(_status!['preferences'] as Map);

  @override
  void initState() {
    super.initState();
    _accountId = ref.read(authControllerProvider).session?.account.accountId;
    if (kIsWeb) _load();
  }

  bool get _ownsAccount =>
      mounted &&
      _accountId != null &&
      ref.read(authControllerProvider).session?.account.accountId == _accountId;

  /// Reads the push status, from the session cache unless [refresh] (#756).
  Future<void> _load({bool refresh = false}) async {
    try {
      _device = pushDeviceState();
      final String deviceId = _device['device_id'] as String;
      final cached = ref.read(pushStatusCacheProvider);
      final bool cacheHit =
          !refresh && cached != null && cached.deviceId == deviceId;
      final Map<String, dynamic> status = cacheHit
          ? cached.status
          : await ref.read(apiClientProvider).pushStatus(deviceId);
      if (!_ownsAccount) return;
      if (!cacheHit) {
        ref.read(pushStatusCacheProvider.notifier).state =
            (deviceId: deviceId, status: status);
      }
      setState(() {
        _status = status;
        _failed = false;
      });
    } on Object {
      if (_ownsAccount) setState(() => _failed = true);
    }
  }

  Future<void> _enable({bool fresh = false}) async {
    // This call starts before any await, preserving the originating tap.
    final pending =
        enablePushDevice(_status!['public_key'] as String, fresh: fresh);
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      final subscription = await pending;
      if (!_ownsAccount) return;
      if (subscription != null && subscription.containsKey('endpoint')) {
        await ref.read(apiClientProvider).savePushSubscription(subscription);
        if (!_ownsAccount) return;
        final prefs = _prefs;
        prefs['timezone'] = _device['timezone'] ?? prefs['timezone'];
        await ref.read(apiClientProvider).savePushPreferences(prefs);
      }
      await _load(refresh: true);
    } on Object {
      if (_ownsAccount) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// The push service forgot this device (#1205): the next visit shows Turn on.
  void _deviceGone() {
    ref.read(pushStatusCacheProvider.notifier).state = (
      deviceId: _device['device_id'] as String,
      status: <String, dynamic>{..._status!, 'subscribed': false},
    );
  }

  Future<bool> _turnOnAgain() async {
    await _enable(fresh: true);
    return mounted && !_failed && _status?['subscribed'] == true;
  }

  Future<void> _disable() async {
    final HomeQuestionStore questionStore = ref.read(homeQuestionStoreProvider);
    final String? accountId = _accountId;
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      await ref
          .read(apiClientProvider)
          .deletePushSubscription(_device['device_id'] as String);
      await disablePushDevice();
      if (accountId != null) {
        runHomeQuestionStoreWrite(
          () => questionStore.markNotificationsDone(accountId),
        );
      }
      await _load(refresh: true);
    } on Object {
      if (_ownsAccount) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save(String key, Object value) async {
    final prefs = _prefs;
    prefs[key] = value;
    // The schedule timezone wins server-side; browser timezone is the fallback.
    if (prefs['timezone'] == 'UTC') {
      prefs['timezone'] = _device['timezone'] ?? 'UTC';
    }
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      await ref.read(apiClientProvider).savePushPreferences(prefs);
      await _load(refresh: true);
    } on Object {
      if (_ownsAccount) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _time(String key) async {
    final parts = (_prefs[key] as String).split(':');
    final selected = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(
        hour: int.parse(parts[0]),
        minute: int.parse(parts[1]),
      ),
    );
    if (selected != null && _ownsAccount) {
      await _save(
        key,
        '${selected.hour.toString().padLeft(2, '0')}:${selected.minute.toString().padLeft(2, '0')}',
      );
    }
  }

  /// Gentle, Buddy or Strict (#983); its own endpoint, so other settings
  /// never answer the Strict trial.
  Future<void> _voice(String voice) async {
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      await ref.read(apiClientProvider).choosePushVoice(voice);
      await _load(refresh: true);
    } on Object {
      if (mounted) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    if (!kIsWeb) {
      if (ref.watch(localReminderSchedulerProvider).isSupported) {
        return const AndroidReminderSettingsCard();
      }
      return Text(
        _copy(
          'Push notifications are available in the installed web app.',
          'تتوفر الإشعارات في تطبيق الويب المثبّت.',
        ),
      );
    }
    final status = _status;
    final subscribed = status?['subscribed'] == true;
    final canEnable =
        status?['enabled'] == true &&
        _device['supported'] == true &&
        _device['needs_install'] != true &&
        _device['permission'] != 'denied';
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              _copy('Training notifications', 'إشعارات التدريب'),
              style: Theme.of(context).textTheme.titleMedium,
            ),
            if (_failed) ...<Widget>[
              Text(
                _copy(
                  'Could not save or load notifications. Please retry.',
                  'تعذّر حفظ الإشعارات أو تحميلها. أعد المحاولة.',
                ),
              ),
              TextButton(
                onPressed: _busy ? null : _load,
                child: Text(_copy('Retry', 'إعادة المحاولة')),
              ),
            ],
            if (status == null && !_failed) const LinearProgressIndicator(),
            if (_device['needs_install'] == true)
              Text(
                _copy(
                  'On iPhone, add MAYOS to your Home Screen and open it there. Notifications need iOS 16.4 or later.',
                  'على iPhone، أضف MAYOS إلى الشاشة الرئيسية وافتحه منها. تتطلب الإشعارات iOS 16.4 أو أحدث.',
                ),
              )
            else if (_device['permission'] == 'denied')
              Text(
                _copy(
                  'Notifications are blocked. In your browser or device settings, allow notifications for MAYOS, then return here.',
                  'الإشعارات محظورة. اسمح بإشعارات MAYOS من إعدادات المتصفح أو الجهاز، ثم عد إلى هنا.',
                ),
              )
            else if (_device['supported'] != true)
              Text(
                _copy(
                  'This browser does not support push notifications.',
                  'هذا المتصفح لا يدعم الإشعارات.',
                ),
              )
            else if (status != null && status['enabled'] != true)
              Text(
                _copy(
                  'Notifications are temporarily unavailable.',
                  'الإشعارات غير متاحة مؤقتًا.',
                ),
              ),
            settingsGroup(context, _ui.groupThisDevice),
            if (subscribed)
              TestNotificationSection(
                platform: defaultTargetPlatform == TargetPlatform.iOS
                    ? TestNotificationPlatform.iphone
                    : TestNotificationPlatform.web,
                busy: _busy,
                deviceId: () async => _device['device_id'] as String,
                onDeviceGone: _deviceGone,
                onTurnOn: _turnOnAgain,
                turnOff: TextButton(
                  onPressed: _busy ? null : _disable,
                  child: Text(
                    _copy('Turn off on this device', 'إيقاف على هذا الجهاز'),
                  ),
                ),
              )
            else if (canEnable)
              FilledButton(
                onPressed: _busy ? null : _enable,
                child: Text(_copy('Turn on', 'تشغيل')),
              ),
            if (status != null) ...<Widget>[
              settingsGroup(context, _ui.groupReminderVoice),
              KindPushSettings(
                prefs: _prefs,
                arabic: _ar,
                busy: _busy,
                onSave: _save,
                onVoice: _voice,
              ),
              settingsGroup(context, _ui.groupTraining),
              for (final item in <(String, String, String)>[
                ('workout_reminders', 'Workout reminders', 'تذكيرات التدريب'),
                ('progress_updates', 'Progress updates', 'تحديثات التقدم'),
              ])
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  subtitle: item.$1 == 'workout_reminders'
                      ? Text(
                          _copy('Recommended', 'موصى به'),
                          key: const Key('workout_reminders_recommended'),
                        )
                      : null,
                  value: _prefs[item.$1] == true,
                  onChanged: _busy ? null : (value) => _save(item.$1, value),
                ),
              for (final item in <(String, String, String)>[
                ('reminder_time', 'Reminder time', 'وقت التذكير'),
              ])
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  trailing: Text(_prefs[item.$1] as String),
                  onTap: _busy ? null : () => _time(item.$1),
                ),
              settingsGroup(context, _ui.groupFoodWater),
              DailyReminderSettings(
                prefs: _prefs,
                arabic: _ar,
                busy: _busy,
                onSave: _save,
              ),
              settingsGroup(context, _ui.groupCoachUpdates),
              for (final item in <(String, String, String)>[
                ('alerts', 'Alerts', 'التنبيهات'),
                ('coach_updates', 'Coach updates', 'تحديثات المدرب'),
              ])
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  subtitle: item.$1 == 'workout_reminders'
                      ? Text(
                          _copy('Recommended', 'موصى به'),
                          key: const Key('workout_reminders_recommended'),
                        )
                      : null,
                  value: _prefs[item.$1] == true,
                  onChanged: _busy ? null : (value) => _save(item.$1, value),
                ),
              settingsGroup(context, _ui.groupSleepHours),
              for (final item in <(String, String, String)>[
                ...sleepHourRows(),
              ])
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  trailing: Text(_prefs[item.$1] as String),
                  onTap: _busy ? null : () => _time(item.$1),
                ),
              Text(
                _copy(
                  'Timezone: ${_prefs['timezone']}. Set training days in Profile.',
                  'المنطقة الزمنية: ${_prefs['timezone']}. حدد أيام التدريب في الملف الشخصي.',
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}


/// Android workout reminders, scheduled on the device so they fire offline
/// (#840). The same preferences as the web app's push settings; coach updates
/// and alerts arrive once Android push is set up (#749).
class AndroidReminderSettingsCard extends ConsumerStatefulWidget {
  const AndroidReminderSettingsCard({super.key});

  @override
  ConsumerState<AndroidReminderSettingsCard> createState() =>
      _AndroidReminderSettingsCardState();
}

class _AndroidReminderSettingsCardState
    extends ConsumerState<AndroidReminderSettingsCard> {
  static const String _deviceId = 'android-local';
  Map<String, dynamic>? _prefs;
  bool _busy = false;
  bool _failed = false;
  bool _blocked = false;

  /// Notifications are allowed on this phone, so server pushes can arrive.
  /// The server keeps alerts and Coach updates on by default; the switches
  /// show them on only when they can really reach this phone (#749).
  bool _pushAllowed = false;

  /// The server can send pushes to Android phones.
  bool _pushAvailable = false;

  bool get _ar => ref.read(displayLanguageProvider).startsWith('ar');
  SettingsCopy get _ui => SettingsCopy(ref.read(displayLanguageProvider));
  String _copy(String en, String ar) => _ar ? ar : en;

  @override
  void initState() {
    super.initState();
    _load();
    unawaited(_loadPushPermission());
  }

  Future<void> _loadPushPermission() async {
    try {
      final bool allowed =
          await ref.read(pushMessagingGatewayProvider).hasPermission();
      if (mounted) setState(() => _pushAllowed = allowed);
    } on Object {
      // Unknown permission reads as off; a tap asks again.
    }
  }

  Future<void> _load({bool refresh = false}) async {
    if (!mounted) return;
    try {
      final cached = ref.read(pushStatusCacheProvider);
      final bool cacheHit =
          !refresh && cached != null && cached.deviceId == _deviceId;
      final Map<String, dynamic> status = cacheHit
          ? cached.status
          : await ref.read(apiClientProvider).pushStatus(_deviceId);
      if (!mounted) return;
      if (!cacheHit) {
        ref.read(pushStatusCacheProvider.notifier).state =
            (deviceId: _deviceId, status: status);
      }
      setState(() {
        _prefs = Map<String, dynamic>.from(status['preferences'] as Map);
        _pushAvailable = status['fcm_enabled'] == true;
        _failed = false;
      });
    } on Object {
      if (mounted) setState(() => _failed = true);
    }
  }

  Future<void> _save(String key, Object value) async {
    final Map<String, dynamic> prefs = Map<String, dynamic>.from(_prefs!);
    prefs[key] = value;
    final HomeQuestionStore questionStore = ref.read(homeQuestionStoreProvider);
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      final auth = ref.read(authControllerProvider.notifier);
      final String? accountId =
          ref.read(authControllerProvider).session?.account.accountId;
      final reminderSync = ref.read(localReminderSyncProvider);
      await ref.read(apiClientProvider).savePushPreferences(prefs);
      if (key == 'workout_reminders' && value == false && accountId != null) {
        runHomeQuestionStoreWrite(
          () => questionStore.markNotificationsDone(accountId),
        );
      }
      await _load(refresh: true);
      if (auth.sameAccountAs(accountId)) {
        await reminderSync.sync();
      }
    } on Object {
      if (mounted) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// Water and supplement reminders also need the notification permission.
  Future<void> _saveDaily(String key, Object value) async {
    final bool turningOn = value == true || (value is int && value > 0);
    if (turningOn) {
      final bool granted =
          await ref.read(localReminderSchedulerProvider).requestPermission();
      if (!mounted) return;
      setState(() => _blocked = !granted);
      if (!granted) return;
    }
    await _save(key, value);
  }

  Future<void> _toggle(bool value) async {
    if (value) {
      // Asked here, when the Player turns reminders on, never on first open.
      final bool granted =
          await ref.read(localReminderSchedulerProvider).requestPermission();
      if (!mounted) return;
      setState(() => _blocked = !granted);
      if (!granted) return;
      // The same permission lets server pushes reach this phone (#749).
      unawaited(ref.read(androidPushRegistrationProvider).sync());
    }
    await _save('workout_reminders', value);
  }

  /// Training alerts or Coach updates; turning one on asks for permission
  /// here, from the tap, and registers this phone for push (#749).
  Future<void> _togglePush(String key, bool value) async {
    if (value) {
      final bool granted =
          await ref.read(androidPushRegistrationProvider).enable();
      if (!mounted) return;
      setState(() {
        _blocked = !granted;
        _pushAllowed = granted;
      });
      if (!granted) return;
    }
    await _save(key, value);
  }

  /// The push service forgot this phone (#1205).
  Future<bool> _turnOnAgain() async {
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      final bool granted =
          await ref.read(androidPushRegistrationProvider).renew();
      if (!mounted) return false;
      setState(() {
        _blocked = !granted;
        _pushAllowed = granted;
      });
      return granted;
    } on Object {
      if (mounted) setState(() => _failed = true);
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _time(String key) async {
    final List<String> parts = (_prefs![key] as String).split(':');
    final TimeOfDay? selected = await showTimePicker(
      context: context,
      initialTime:
          TimeOfDay(hour: int.parse(parts[0]), minute: int.parse(parts[1])),
    );
    if (selected != null && mounted) {
      await _save(
        key,
        '${selected.hour.toString().padLeft(2, '0')}:${selected.minute.toString().padLeft(2, '0')}',
      );
    }
  }

  Future<void> _voice(String voice) async {
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      final auth = ref.read(authControllerProvider.notifier);
      final String? accountId =
          ref.read(authControllerProvider).session?.account.accountId;
      final reminderSync = ref.read(localReminderSyncProvider);
      await ref.read(apiClientProvider).choosePushVoice(voice);
      await _load(refresh: true);
      // Workout reminders are written on the phone in the chosen voice.
      if (auth.sameAccountAs(accountId)) {
        await reminderSync.sync();
      }
    } on Object {
      if (mounted) setState(() => _failed = true);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    final Map<String, dynamic>? prefs = _prefs;
    return Card(
      key: const Key('android_reminder_settings'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              _copy('Reminders', 'التذكيرات'),
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Text(
              _copy(
                'Workout, water and supplement reminders, even when you are offline. None in your Sleep hours.',
                'تذكيرات التمرين والمية والمكملات، حتى من غير نت. ومفيش أي تذكير في ساعات نومك.',
              ),
            ),
            if (_failed) ...<Widget>[
              Text(
                _copy(
                  'Could not save or load reminders. Please retry.',
                  'تعذّر حفظ التذكيرات أو تحميلها. أعد المحاولة.',
                ),
              ),
              TextButton(
                onPressed: _busy ? null : () => _load(refresh: true),
                child: Text(_copy('Retry', 'إعادة المحاولة')),
              ),
            ],
            if (_blocked)
              Text(
                _copy(
                  'Notifications are blocked. Allow notifications for MAYOS in your phone settings, then turn reminders on again.',
                  'الإشعارات محظورة. اسمح بإشعارات MAYOS من إعدادات الهاتف، ثم شغّل التذكيرات مرة أخرى.',
                ),
              ),
            if (prefs == null && !_failed) const LinearProgressIndicator(),
            if (prefs != null) ...<Widget>[
              if (_pushAllowed && _pushAvailable) ...<Widget>[
                settingsGroup(context, _ui.groupThisDevice),
                TestNotificationSection(
                  platform: TestNotificationPlatform.android,
                  busy: _busy,
                  deviceId: () =>
                      ref.read(androidPushRegistrationProvider).deviceId(),
                  onTurnOn: _turnOnAgain,
                ),
              ],
              settingsGroup(context, _ui.groupReminderVoice),
              // Kind push (#983): voice, nudges and the way back from quieter.
              KindPushSettings(
                prefs: prefs,
                arabic: _ar,
                busy: _busy,
                onSave: (String key, Object value) =>
                    key == 'slip_alerts' && value == true
                        ? _togglePush(key, true)
                        : _save(key, value),
                onVoice: _voice,
              ),
              settingsGroup(context, _ui.groupTraining),
              SwitchListTile(
                key: const Key('android_workout_reminders_switch'),
                contentPadding: EdgeInsets.zero,
                title: Text(_copy('Workout reminders', 'تذكيرات التدريب')),
                subtitle: Text(
                  _copy(
                    'Recommended: a gentle nudge on your training days.',
                    'موصى به: تذكير لطيف في أيام تدريبك.',
                  ),
                  key: const Key('workout_reminders_recommended'),
                ),
                value: prefs['workout_reminders'] == true,
                onChanged: _busy ? null : _toggle,
              ),
              for (final (String, String, String) item in <(String, String, String)>[
                ('reminder_time', 'Reminder time', 'وقت التذكير'),
              ])
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  trailing: Text(prefs[item.$1] as String),
                  onTap: _busy ? null : () => _time(item.$1),
                ),
              SwitchListTile(
                key: const Key('android_progress_updates_switch'),
                contentPadding: EdgeInsets.zero,
                title: Text(_copy('Progress updates', 'تحديثات التقدم')),
                subtitle: Text(_copy(
                  'Good news: a new PR, a full week, a new rank, a streak shield, and your checkpoint reviews and new Nutrition targets.',
                  'الأخبار الحلوة: PR جديد، أسبوع كامل، رانك جديد، درع للستريك، ومراجعات محطات التقدم وأهداف الأكل الجديدة.',
                )),
                value: _pushAllowed && prefs['progress_updates'] != false,
                onChanged: _busy
                    ? null
                    : (bool value) => _togglePush('progress_updates', value),
              ),
              settingsGroup(context, _ui.groupFoodWater),
              DailyReminderSettings(
                prefs: prefs,
                arabic: _ar,
                busy: _busy,
                onSave: _saveDaily,
              ),
              settingsGroup(context, _ui.groupCoachUpdates),
              // Coach alerts: new alerts and requests from Players (#749).
              if (ref.read(authControllerProvider).session?.account.isCoach ?? false)
                SwitchListTile(
                  key: const Key('android_alerts_switch'),
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy('Coach alerts', 'تنبيهات المدرب')),
                  subtitle: Text(_copy(
                    'New alerts and requests from your Players.',
                    'تنبيهات وطلبات جديدة من لاعيبتك.',
                  )),
                  value: _pushAllowed && prefs['alerts'] == true,
                  onChanged: _busy ? null : (bool value) => _togglePush('alerts', value),
                ),
              SwitchListTile(
                key: const Key('android_coach_updates_switch'),
                contentPadding: EdgeInsets.zero,
                title: Text(_copy('Coach updates', 'تحديثات المدرب')),
                subtitle: Text(_copy(
                  'New programs, meal plans and replies from your Coach.',
                  'برامج وخطط وجبات جديدة وردود من مدربك.',
                )),
                value: _pushAllowed && prefs['coach_updates'] == true,
                onChanged:
                    _busy ? null : (bool value) => _togglePush('coach_updates', value),
              ),
              settingsGroup(context, _ui.groupSleepHours),
              for (final (String, String, String) item in <(String, String, String)>[
                ...sleepHourRows(),
              ])
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(_copy(item.$2, item.$3)),
                  trailing: Text(prefs[item.$1] as String),
                  onTap: _busy ? null : () => _time(item.$1),
                ),
              Text(
                _copy(
                  'Set training days in Profile.',
                  'حدد أيام التدريب في الملف الشخصي.',
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}


/// A group title inside the opened notification settings (#1023).
Widget settingsGroup(BuildContext context, String title) => Padding(
      padding: const EdgeInsets.only(top: 16, bottom: 4),
      child: Text(title, style: Theme.of(context).textTheme.titleSmall),
    );
