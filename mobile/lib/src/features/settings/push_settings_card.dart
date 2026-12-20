import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/display_language/controller.dart';
import '../../core/push_device.dart';
import '../../core/secure_store.dart';
import '../../providers.dart';
import 'daily_reminder_settings.dart';
import 'kind_push_settings.dart';
import '../../core/display_language/settings_copy.dart';

/// The compact variant is offered only after a completed workout on Home.
class PushSettingsCard extends ConsumerStatefulWidget {
  const PushSettingsCard({super.key, this.compact = false, this.hasTrained = false});
  final bool compact;

  /// Android: the compact reminder prompt waits for the first finished workout.
  final bool hasTrained;

  @override
  ConsumerState<PushSettingsCard> createState() => _PushSettingsCardState();
}

class _PushSettingsCardState extends ConsumerState<PushSettingsCard> {
  Map<String, dynamic>? _status;
  Map<String, dynamic> _device = <String, dynamic>{};
  bool _busy = false;
  bool _dismissed = false;
  bool _failed = false;
  String? _accountId;

  bool get _ar => ref.read(displayLanguageProvider).startsWith('ar');
  SettingsCopy get _ui => SettingsCopy(ref.read(displayLanguageProvider));
  String _copy(String en, String ar) => _ar ? ar : en;
  String get _dismissKey => 'mayos.push.dismissed.$_accountId';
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
      _dismissed =
          ref.read(browserKeyValueStoreProvider).getItem(_dismissKey) == '1';
      final String deviceId = _device['device_id'] as String;
      final cached = ref.read(pushStatusCacheProvider);
      final Map<String, dynamic> status =
          !refresh && cached != null && cached.deviceId == deviceId
              ? cached.status
              : await ref.read(apiClientProvider).pushStatus(deviceId);
      if (!_ownsAccount) return;
      ref.read(pushStatusCacheProvider.notifier).state =
          (deviceId: deviceId, status: status);
      setState(() {
        _status = status;
        _failed = false;
      });
    } on Object {
      if (_ownsAccount) setState(() => _failed = true);
    }
  }

  Future<void> _enable() async {
    // This call starts before any await, preserving the originating tap.
    final pending = enablePushDevice(_status!['public_key'] as String);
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

  Future<void> _disable() async {
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      await ref
          .read(apiClientProvider)
          .deletePushSubscription(_device['device_id'] as String);
      await disablePushDevice();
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

  void _dismiss() {
    ref.read(browserKeyValueStoreProvider).setItem(_dismissKey, '1');
    setState(() => _dismissed = true);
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
      if (!widget.compact && ref.watch(localReminderSchedulerProvider).isSupported) {
        return const AndroidReminderSettingsCard();
      }
      if (widget.compact) {
        return widget.hasTrained && ref.watch(localReminderSchedulerProvider).isSupported
            ? const AndroidReminderPrompt()
            : const SizedBox.shrink();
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
    if (widget.compact &&
        (_dismissed ||
            status == null ||
            status['enabled'] != true ||
            subscribed ||
            _device['permission'] == 'denied')) {
      return const SizedBox.shrink();
    }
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
            if (widget.compact)
              Text(
                _copy(
                  'Keep a little encouragement close, with reminders and updates from your coach.',
                  'احصل على بعض التشجيع مع تذكيرات التدريب وتحديثات مدربك.',
                ),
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
            if (!widget.compact) settingsGroup(context, _ui.groupThisDevice),
            if (subscribed)
              TextButton(
                onPressed: _busy ? null : _disable,
                child: Text(
                  _copy('Turn off on this device', 'إيقاف على هذا الجهاز'),
                ),
              )
            else if (canEnable)
              FilledButton(
                onPressed: _busy ? null : _enable,
                child: Text(_copy('Turn on', 'تشغيل')),
              ),
            if (widget.compact)
              TextButton(
                onPressed: _dismiss,
                child: Text(_copy('Not now', 'ليس الآن')),
              ),
            if (!widget.compact && status != null) ...<Widget>[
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
      final Map<String, dynamic> status =
          !refresh && cached != null && cached.deviceId == _deviceId
              ? cached.status
              : await ref.read(apiClientProvider).pushStatus(_deviceId);
      if (!mounted) return;
      ref.read(pushStatusCacheProvider.notifier).state =
          (deviceId: _deviceId, status: status);
      setState(() {
        _prefs = Map<String, dynamic>.from(status['preferences'] as Map);
        _failed = false;
      });
    } on Object {
      if (mounted) setState(() => _failed = true);
    }
  }

  Future<void> _save(String key, Object value) async {
    final Map<String, dynamic> prefs = Map<String, dynamic>.from(_prefs!);
    prefs[key] = value;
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


/// Android: a one-time Home prompt to turn on workout reminders, shown after
/// the first finished workout while reminders are off (owner request,
/// 2026-11-29). "Not now" hides it for good on this phone for this account.
class AndroidReminderPrompt extends ConsumerStatefulWidget {
  const AndroidReminderPrompt({super.key, this.store});

  /// Where the dismissal is kept; the phone's secure storage by default.
  final SecureStore? store;

  static const Key cardKey = ValueKey<String>('android_reminder_prompt');

  @override
  ConsumerState<AndroidReminderPrompt> createState() => _AndroidReminderPromptState();
}

class _AndroidReminderPromptState extends ConsumerState<AndroidReminderPrompt> {
  late final SecureStore _store = widget.store ?? SecureStore();
  Map<String, dynamic>? _prefs;
  bool _hidden = true;
  bool _busy = false;
  bool _blocked = false;

  bool get _ar => ref.read(displayLanguageProvider).startsWith('ar');
  String _copy(String en, String ar) => _ar ? ar : en;
  String? get _accountId => ref.read(authControllerProvider).session?.account.accountId;
  String get _dismissKey => 'mayos.reminder_prompt.dismissed.$_accountId';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    if (_accountId == null) return;
    try {
      final bool dismissed = await _store.readString(_dismissKey) == '1';
      if (dismissed || !mounted) return;
      final Map<String, dynamic> status =
          await ref.read(apiClientProvider).pushStatus('android-local');
      final Map<String, dynamic> prefs = Map<String, dynamic>.from(status['preferences'] as Map);
      if (!mounted) return;
      setState(() {
        _prefs = prefs;
        _hidden = prefs['workout_reminders'] == true;
      });
    } on Object {
      // No prompt when the settings cannot be read.
    }
  }

  Future<void> _turnOn() async {
    setState(() => _busy = true);
    try {
      final bool granted =
          await ref.read(localReminderSchedulerProvider).requestPermission();
      if (!mounted) return;
      if (!granted) {
        setState(() => _blocked = true);
        return;
      }
      // The same permission lets server pushes reach this phone (#749).
      unawaited(ref.read(androidPushRegistrationProvider).sync());
      final auth = ref.read(authControllerProvider.notifier);
      final String? accountId =
          ref.read(authControllerProvider).session?.account.accountId;
      final reminderSync = ref.read(localReminderSyncProvider);
      await ref
          .read(apiClientProvider)
          .savePushPreferences(<String, dynamic>{..._prefs!, 'workout_reminders': true});
      if (auth.sameAccountAs(accountId)) {
        await reminderSync.sync();
      }
      if (mounted) setState(() => _hidden = true);
    } on Object {
      // The Settings card offers the same switch.
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _notNow() async {
    setState(() => _hidden = true);
    try {
      await _store.writeString(_dismissKey, '1');
    } on Object {
      // Hidden for this visit even if it could not be saved.
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    if (_hidden || _prefs == null) return const SizedBox.shrink();
    return Card(
      key: AndroidReminderPrompt.cardKey,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              _copy('Workout reminders', 'تذكيرات التدريب'),
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Text(_copy(
              'Recommended: a gentle nudge on your training days, at the time you choose.',
              'موصى به: تذكير لطيف في أيام تدريبك، في الوقت الذي تختاره.',
            )),
            if (_blocked)
              Text(_copy(
                'Notifications are blocked. Allow notifications for MAYOS in your phone settings, then try again.',
                'الإشعارات محظورة. اسمح بإشعارات MAYOS من إعدادات الهاتف، ثم حاول مرة أخرى.',
              )),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              children: <Widget>[
                FilledButton(
                  key: const Key('android_reminder_prompt_on'),
                  onPressed: _busy ? null : _turnOn,
                  child: Text(_copy('Turn on reminders', 'شغّل التذكيرات')),
                ),
                TextButton(
                  key: const Key('android_reminder_prompt_not_now'),
                  onPressed: _busy ? null : _notNow,
                  child: Text(_copy('Not now', 'ليس الآن')),
                ),
              ],
            ),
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
