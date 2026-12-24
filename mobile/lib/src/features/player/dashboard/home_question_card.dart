import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/display_language/controller.dart';
import '../../../core/display_language/settings_copy.dart';
import '../../../core/models.dart';
import '../../../core/signup_install_guide.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../../shared/install_prompt.dart';
import '../auth/signup_install_guide_view.dart';
import '../tour/tour_controller.dart';
import 'home_planning.dart';
import 'home_question_store.dart';

enum _HomeQuestionKind { notifications, productEmail }

enum _NotifState { canTurnOn, blocked, needsInstall, justTurnedOn }

/// Shared Home question card (#1199): asks to turn on notifications (when off
/// on this device after the first finished workout) or asks once about product
/// emails (never on the same local day as notifications).
class HomeQuestionCard extends ConsumerStatefulWidget {
  const HomeQuestionCard({
    super.key,
    required this.hasTrained,
    this.schedule,
    this.latestSession,
  });

  final bool hasTrained;
  final TrainingSchedule? schedule;
  final LatestSession? latestSession;

  static const Key cardKey = ValueKey<String>('home_question_card');
  static const Key turnOnKey = ValueKey<String>('home_question_card.turn_on');
  static const Key notNowKey = ValueKey<String>('home_question_card.not_now');
  static const Key openSettingsKey =
      ValueKey<String>('home_question_card.open_settings');
  static const Key showMeHowKey =
      ValueKey<String>('home_question_card.show_me_how');
  static const Key chooseRemindersKey =
      ValueKey<String>('home_question_card.choose_reminders');
  static const Key doneKey = ValueKey<String>('home_question_card.done');
  static const Key emailYesKey =
      ValueKey<String>('home_question_card.email_yes');
  static const Key emailNoKey = ValueKey<String>('home_question_card.email_no');

  @override
  ConsumerState<HomeQuestionCard> createState() => _HomeQuestionCardState();
}

class _HomeQuestionCardState extends ConsumerState<HomeQuestionCard>
    with WidgetsBindingObserver {
  static const String _androidDeviceId = 'android-local';
  static const List<String> _enWeekdays = <String>[
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday',
    'Sunday',
  ];
  static const List<String> _arWeekdays = <String>[
    'الاتنين',
    'التلات',
    'الأربع',
    'الخميس',
    'الجمعة',
    'السبت',
    'الحد',
  ];

  String? _accountId;
  _HomeQuestionKind? _kind;
  _NotifState? _notifState;
  Map<String, dynamic>? _status;
  Map<String, dynamic>? _prefs;
  bool _busy = false;
  String? _error;
  String? _reportedKey;
  int _loadGeneration = 0;

  bool get _ar => ref.read(displayLanguageProvider).startsWith('ar');
  String _copy(String en, String ar) => _ar ? ar : en;

  bool _ownsAccount(String accountId, int generation) =>
      mounted &&
      generation == _loadGeneration &&
      ref.read(authControllerProvider).session?.account.accountId == accountId;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _accountId = ref.read(authControllerProvider).session?.account.accountId;
    if (widget.hasTrained && _accountId != null) {
      unawaited(_load());
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didUpdateWidget(HomeQuestionCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.hasTrained && widget.hasTrained) {
      unawaited(_load());
    } else if (oldWidget.hasTrained && !widget.hasTrained) {
      setState(() {
        _kind = null;
        _notifState = null;
        _error = null;
      });
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        _kind == _HomeQuestionKind.notifications &&
        _notifState == _NotifState.blocked &&
        !ref.read(webPushDeviceBridgeProvider).isWeb) {
      unawaited(_recheckAndroidPermissionOnResume());
    }
  }

  Future<void> _load() async {
    final Account? account = ref.read(authControllerProvider).session?.account;
    final String? accountId = account?.accountId;
    if (!widget.hasTrained || account == null || accountId == null) {
      if (mounted) {
        setState(() {
          _kind = null;
          _notifState = null;
          _error = null;
        });
      }
      return;
    }
    final int generation = ++_loadGeneration;
    final HomeQuestionStore store = ref.read(homeQuestionStoreProvider);
    final DateTime now = ref.read(clockProvider)();
    final WebPushDeviceBridge webBridge = ref.read(webPushDeviceBridgeProvider);

    try {
      final NotificationsCardRecord notifRecord =
          await store.readNotifications(accountId);
      final bool emailShownToday =
          await store.wasProductEmailShownToday(accountId, now);
      if (!_ownsAccount(accountId, generation)) return;

      _NotifState? candidateNotif;
      Map<String, dynamic>? loadedStatus;
      Map<String, dynamic>? loadedPrefs;

      if (!emailShownToday) {
        if (webBridge.isWeb) {
          final Map<String, dynamic> loadedDevice = webBridge.deviceState();
          final bool supported = loadedDevice['supported'] == true;
          final bool needsInstall = loadedDevice['needs_install'] == true;
          if (supported || needsInstall) {
            final String deviceId =
                (loadedDevice['device_id'] as String?) ?? 'web';
            final cached = ref.read(pushStatusCacheProvider);
            final bool cacheHit = cached != null && cached.deviceId == deviceId;
            loadedStatus = cacheHit
                ? cached.status
                : await ref.read(apiClientProvider).pushStatus(deviceId);
            if (!_ownsAccount(accountId, generation)) return;
            if (!cacheHit) {
              ref.read(pushStatusCacheProvider.notifier).state =
                  (deviceId: deviceId, status: loadedStatus);
            }
            if (loadedStatus['preferences'] is Map) {
              loadedPrefs =
                  Map<String, dynamic>.from(loadedStatus['preferences'] as Map);
            }
            if (loadedStatus['subscribed'] != true &&
                loadedStatus['enabled'] == true &&
                notifRecord.canAsk(now)) {
              if (needsInstall) {
                candidateNotif = _NotifState.needsInstall;
              } else if (loadedDevice['permission'] == 'denied') {
                candidateNotif = _NotifState.blocked;
              } else if (supported) {
                candidateNotif = _NotifState.canTurnOn;
              }
            }
          }
        } else if (ref.read(localReminderSchedulerProvider).isSupported) {
          final cached = ref.read(pushStatusCacheProvider);
          final bool cacheHit =
              cached != null && cached.deviceId == _androidDeviceId;
          loadedStatus = cacheHit
              ? cached.status
              : await ref.read(apiClientProvider).pushStatus(_androidDeviceId);
          if (!_ownsAccount(accountId, generation)) return;
          if (!cacheHit) {
            ref.read(pushStatusCacheProvider.notifier).state =
                (deviceId: _androidDeviceId, status: loadedStatus);
          }
          if (loadedStatus['preferences'] is Map) {
            loadedPrefs =
                Map<String, dynamic>.from(loadedStatus['preferences'] as Map);
          }
          bool hasPermission = false;
          try {
            hasPermission =
                await ref.read(pushMessagingGatewayProvider).hasPermission();
          } on Object {
            // Unknown permission (e.g. Firebase unavailable) means not allowed.
            hasPermission = false;
          }
          if (!_ownsAccount(accountId, generation)) return;
          final bool androidOn =
              loadedPrefs != null &&
              loadedPrefs['workout_reminders'] == true &&
              hasPermission;
          if (!androidOn && loadedPrefs != null && notifRecord.canAsk(now)) {
            candidateNotif = _NotifState.canTurnOn;
          }
        }
      }

      if (candidateNotif != null) {
        if (!_ownsAccount(accountId, generation)) return;
        setState(() {
          _kind = _HomeQuestionKind.notifications;
          _notifState = candidateNotif;
          _status = loadedStatus;
          _prefs = loadedPrefs;
          _error = null;
        });
        return;
      }

      // Card B: product emails — separate, off by default, never on the same
      // local day as any showing of Card A.
      final bool alreadyOptedIn = account.productEmailsOptedIn;
      final bool emailDone = await store.isProductEmailDone(accountId);
      final bool notifShownToday =
          await store.wasNotificationsShownToday(accountId, now);
      if (!_ownsAccount(accountId, generation)) return;
      if (!alreadyOptedIn && !emailDone && !notifShownToday) {
        setState(() {
          _kind = _HomeQuestionKind.productEmail;
          _notifState = null;
          _error = null;
        });
        return;
      }

      setState(() {
        _kind = null;
        _notifState = null;
        _error = null;
      });
    } on Object {
      // Home stays usable without the question card if status cannot be read.
      if (_ownsAccount(accountId, generation)) {
        setState(() {
          _kind = null;
          _notifState = null;
        });
      }
    }
  }

  Future<void> _recheckAndroidPermissionOnResume() async {
    final String? accountId = _accountId;
    if (accountId == null || _busy || _prefs == null) return;
    final int generation = _loadGeneration;
    try {
      final bool granted =
          await ref.read(pushMessagingGatewayProvider).hasPermission();
      if (!_ownsAccount(accountId, generation) || !granted) return;
      await _finishAndroidTurnOn(accountId, generation);
    } on Object {
      // Keep blocked state if permission check fails.
    }
  }

  Future<void> _turnOn() async {
    final String? accountId = _accountId;
    if (accountId == null || _busy) return;
    final int generation = _loadGeneration;
    final WebPushDeviceBridge webBridge = ref.read(webPushDeviceBridgeProvider);
    if (webBridge.isWeb) {
      await _turnOnWeb(accountId, generation, webBridge);
    } else {
      await _turnOnAndroid(accountId, generation);
    }
  }

  Future<void> _turnOnWeb(
    String accountId,
    int generation,
    WebPushDeviceBridge webBridge,
  ) async {
    final String? publicKey = _status?['public_key'] as String?;
    if (publicKey == null || publicKey.isEmpty) return;
    // Start the browser permission call directly in the tap, before any await.
    final Future<Map<String, dynamic>?> pending = webBridge.enable(publicKey);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final Map<String, dynamic>? subscription = await pending;
      if (!_ownsAccount(accountId, generation)) return;
      final Map<String, dynamic> latestDevice = webBridge.deviceState();
      if (subscription == null || !subscription.containsKey('endpoint')) {
        if (latestDevice['permission'] == 'denied') {
          setState(() => _notifState = _NotifState.blocked);
        }
        return;
      }
      final api = ref.read(apiClientProvider);
      await api.savePushSubscription(subscription);
      if (!_ownsAccount(accountId, generation)) return;
      final Map<String, dynamic> nextPrefs = Map<String, dynamic>.from(
        _prefs ?? const <String, dynamic>{},
      )
        ..['workout_reminders'] = true
        ..['timezone'] = latestDevice['timezone'] ?? _prefs?['timezone'];
      await api.savePushPreferences(nextPrefs);
      if (!_ownsAccount(accountId, generation)) return;
      _prefs = nextPrefs;
      ref.read(pushStatusCacheProvider.notifier).state = null;
      ref.read(analyticsClientProvider).notificationsCardTurnedOn();
      setState(() {
        _notifState = _NotifState.justTurnedOn;
        _error = null;
      });
    } on Object {
      if (_ownsAccount(accountId, generation)) {
        setState(() {
          _error = _copy(
            'Could not turn on notifications. Try again.',
            'معرفناش نشغّل الإشعارات دلوقتي. جرّب تاني.',
          );
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _turnOnAndroid(String accountId, int generation) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final bool granted =
          await ref.read(localReminderSchedulerProvider).requestPermission();
      if (!_ownsAccount(accountId, generation)) return;
      if (!granted) {
        setState(() => _notifState = _NotifState.blocked);
        return;
      }
      await _finishAndroidTurnOn(accountId, generation);
    } on Object {
      if (_ownsAccount(accountId, generation)) {
        setState(() {
          _error = _copy(
            'Could not turn on notifications. Try again.',
            'معرفناش نشغّل الإشعارات دلوقتي. جرّب تاني.',
          );
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _finishAndroidTurnOn(String accountId, int generation) async {
    // The same permission lets server pushes reach this phone (#749).
    unawaited(ref.read(androidPushRegistrationProvider).sync());
    final auth = ref.read(authControllerProvider.notifier);
    final reminderSync = ref.read(localReminderSyncProvider);
    final Map<String, dynamic> nextPrefs = Map<String, dynamic>.from(
      _prefs ?? const <String, dynamic>{},
    )..['workout_reminders'] = true;
    await ref.read(apiClientProvider).savePushPreferences(nextPrefs);
    if (!auth.sameAccountAs(accountId) || !mounted) return;
    await reminderSync.sync();
    if (!_ownsAccount(accountId, generation)) return;
    _prefs = nextPrefs;
    ref.read(pushStatusCacheProvider.notifier).state = null;
    ref.read(analyticsClientProvider).notificationsCardTurnedOn();
    setState(() {
      _notifState = _NotifState.justTurnedOn;
      _error = null;
    });
  }

  Future<void> _notNow() async {
    final String? accountId = _accountId;
    if (accountId == null || _busy) return;
    final DateTime now = ref.read(clockProvider)();
    setState(() {
      _kind = null;
      _notifState = null;
      _error = null;
    });
    ref.read(analyticsClientProvider).notificationsCardNotNow();
    try {
      await ref
          .read(homeQuestionStoreProvider)
          .recordNotificationsNotNow(accountId, now);
    } on Object {
      // Hidden for this visit even if storage failed.
    }
  }

  Future<void> _openPhoneSettings() async {
    await ref.read(openAppNotificationSettingsProvider)();
  }

  void _openInstallGuide() {
    final SignupInstallGuide guide =
        ref.read(signupInstallGuideProvider) ?? SignupInstallGuide.safari;
    unawaited(Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (BuildContext routeContext) => SignupInstallGuideView(
          guide: guide,
          onDone: () => Navigator.of(routeContext).pop(),
        ),
      ),
    ));
  }

  void _openNotificationSettings() {
    unawaited(context.push(playerNotificationsPath));
  }

  void _dismissJustTurnedOn() {
    setState(() {
      _kind = null;
      _notifState = null;
      _error = null;
    });
  }

  Future<void> _answerProductEmail(bool yes) async {
    final String? accountId = _accountId;
    if (accountId == null || _busy) return;
    final int generation = _loadGeneration;
    if (!yes) {
      setState(() {
        _kind = null;
        _error = null;
      });
      ref.read(analyticsClientProvider).productEmailCardAnswered(answer: 'no');
      try {
        await ref
            .read(homeQuestionStoreProvider)
            .markProductEmailDone(accountId);
      } on Object {
        // Hidden for this visit even if storage failed.
      }
      return;
    }

    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(authControllerProvider.notifier)
          .setProductEmailConsent(true);
      if (!_ownsAccount(accountId, generation)) return;
      await ref
          .read(homeQuestionStoreProvider)
          .markProductEmailDone(accountId);
      if (!_ownsAccount(accountId, generation)) return;
      ref.read(analyticsClientProvider).productEmailCardAnswered(answer: 'yes');
      setState(() {
        _kind = null;
        _error = null;
      });
    } on Object {
      if (_ownsAccount(accountId, generation)) {
        setState(() {
          _error = SettingsCopy(ref.read(displayLanguageProvider))
              .productEmailsSaveFailed;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _justTurnedOnBody(DateTime now) {
    final String? reminderTime = _prefs?['reminder_time'] as String?;
    final TrainingSchedule? schedule = widget.schedule;
    if (schedule != null &&
        reminderTime != null &&
        reminderTime.trim().isNotEmpty) {
      final bool trainedToday =
          widget.latestSession?.sessionDate == localCalendarDay(now);
      final bool pastReminderToday = _isPastTimeToday(now, reminderTime);
      final DateTime searchFrom = trainedToday || pastReminderToday
          ? DateTime(now.year, now.month, now.day + 1)
          : DateTime(now.year, now.month, now.day);
      final int? weekday = nextTrainingWeekday(schedule, searchFrom);
      if (weekday != null && weekday >= 1 && weekday <= 7) {
        final String weekdayName =
            (_ar ? _arWeekdays : _enWeekdays)[weekday - 1];
        final String formattedTime =
            formatReminderTime12Hour(reminderTime, arabic: _ar);
        return _copy(
          'Your next workout reminder comes on $weekdayName at $formattedTime.',
          'تذكير تمرينك الجاي هيوصلك يوم $weekdayName الساعة $formattedTime.',
        );
      }
    }
    return _copy(
      'You will get your reminders from now on.',
      'هتوصلك تذكيراتك من دلوقتي.',
    );
  }

  bool _isPastTimeToday(DateTime now, String hhmm) {
    final List<String> parts = hhmm.split(':');
    if (parts.length != 2) return false;
    final int? hour = int.tryParse(parts[0]);
    final int? minute = int.tryParse(parts[1]);
    if (hour == null || minute == null) return false;
    return now.hour > hour || (now.hour == hour && now.minute >= minute);
  }

  void _recordShownOnce(String accountId) {
    final _HomeQuestionKind? kind = _kind;
    if (kind == null) return;
    if (kind == _HomeQuestionKind.notifications) {
      final _NotifState? state = _notifState;
      if (state == null || state == _NotifState.justTurnedOn) return;
      final String wireState = switch (state) {
        _NotifState.canTurnOn => 'can_turn_on',
        _NotifState.blocked => 'blocked',
        _NotifState.needsInstall => 'needs_install',
        _NotifState.justTurnedOn => '',
      };
      final String key = '$accountId:notif:$wireState';
      if (_reportedKey == key) return;
      _reportedKey = key;
      final DateTime now = ref.read(clockProvider)();
      final HomeQuestionStore store = ref.read(homeQuestionStoreProvider);
      runHomeQuestionStoreWrite(
        () => store.recordNotificationsShownDay(accountId, now),
      );
      ref.read(analyticsClientProvider).notificationsCardShown(state: wireState);
      return;
    }
    final String key = '$accountId:email';
    if (_reportedKey == key) return;
    _reportedKey = key;
    final DateTime now = ref.read(clockProvider)();
    final HomeQuestionStore store = ref.read(homeQuestionStoreProvider);
    runHomeQuestionStoreWrite(
      () => store.recordProductEmailShownDay(accountId, now),
    );
    ref.read(analyticsClientProvider).productEmailCardShown();
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(displayLanguageProvider);
    ref.listen<({String deviceId, Map<String, dynamic> status})?>(
      pushStatusCacheProvider,
      (previous, next) {
        if (next != null &&
            _kind == _HomeQuestionKind.notifications &&
            _notifState != _NotifState.justTurnedOn &&
            mounted) {
          unawaited(_load());
        }
      },
    );
    ref.listen<bool>(
      authControllerProvider
          .select((s) => s.session?.account.productEmailsOptedIn == true),
      (previous, next) {
        if (next && _kind == _HomeQuestionKind.productEmail && mounted) {
          setState(() {
            _kind = null;
            _error = null;
          });
        }
      },
    );
    final String? currentAccountId =
        ref.watch(authControllerProvider).session?.account.accountId;
    if (currentAccountId != _accountId) {
      _accountId = currentAccountId;
      _kind = null;
      _notifState = null;
      _status = null;
      _prefs = null;
      _busy = false;
      _error = null;
      _reportedKey = null;
      if (currentAccountId != null && widget.hasTrained) {
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) unawaited(_load());
        });
      }
    }

    if (!widget.hasTrained || _kind == null || currentAccountId == null) {
      return const SizedBox.shrink();
    }

    final bool suppressed =
        ref.watch(activeWorkoutControllerProvider.select((s) => s.hasWorkout)) ||
            ref.watch(tourControllerProvider) != null ||
            ref.watch(installPromptDialogActiveProvider) ||
            ref.watch(discoverySheetActiveProvider) ||
            ref.watch(recoveryEmailDialogActiveProvider) ||
            ref.watch(pendingRankUpProvider) != null ||
            ref.watch(needsAttentionVisibleProvider) ||
            ref.watch(trainingPausedVisibleProvider) ||
            ref.watch(appUpdateAvailableProvider) != null ||
            ref.watch(playerShellTabProvider) != PlayerShellTab.home.index;
    if (suppressed) return const SizedBox.shrink();

    _recordShownOnce(currentAccountId);

    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme textTheme = Theme.of(context).textTheme;
    final bool isWeb = ref.watch(webPushDeviceBridgeProvider).isWeb;
    final DateTime now = ref.watch(clockProvider)();

    late final IconData icon;
    late final String title;
    late final String body;
    late final List<Widget> buttons;

    const Size minButtonSize = Size(0, 48);
    final ButtonStyle primaryStyle =
        FilledButton.styleFrom(minimumSize: minButtonSize);
    final ButtonStyle outlinedStyle =
        OutlinedButton.styleFrom(minimumSize: minButtonSize);
    final ButtonStyle textStyle =
        TextButton.styleFrom(minimumSize: minButtonSize);

    if (_kind == _HomeQuestionKind.notifications) {
      switch (_notifState!) {
        case _NotifState.canTurnOn:
          icon = Icons.notifications_active_outlined;
          title = _copy('Let MAYOS remind you', 'خلّي مايوس يفكّرك');
          body = _copy(
            'A reminder before your workout, a note when it moves to another day, and water if you want it. You choose which ones in Settings.',
            'تذكير قبل تمرينك، ورسالة لو اتنقل ليوم تاني، والماية لو حابب. وتقدر تختار اللي يوصلك من الإعدادات.',
          );
          buttons = <Widget>[
            FilledButton(
              key: HomeQuestionCard.turnOnKey,
              style: primaryStyle,
              onPressed: _busy ? null : _turnOn,
              child: Text(
                _copy('Turn on notifications', 'شغّل الإشعارات'),
              ),
            ),
            TextButton(
              key: HomeQuestionCard.notNowKey,
              style: textStyle,
              onPressed: _busy ? null : _notNow,
              child: Text(_copy('Not now', 'مش دلوقتي')),
            ),
          ];
        case _NotifState.blocked:
          icon = Icons.notifications_off_outlined;
          title = isWeb
              ? _copy('Notifications are blocked', 'الإشعارات مقفولة')
              : _copy('Notifications are blocked', 'الإشعارات مقفولة من موبايلك');
          body = isWeb
              ? _copy(
                  'Your browser or phone is blocking them. Allow notifications for MAYOS in its settings.',
                  'المتصفح أو الموبايل قافل الإشعارات. اسمح بإشعارات مايوس من الإعدادات.',
                )
              : _copy(
                  'Your phone is blocking them. Open its settings and allow notifications for MAYOS.',
                  'افتح إعدادات الموبايل واسمح بإشعارات مايوس.',
                );
          buttons = <Widget>[
            if (!isWeb)
              FilledButton(
                key: HomeQuestionCard.openSettingsKey,
                style: primaryStyle,
                onPressed: _busy ? null : _openPhoneSettings,
                child: Text(
                  _copy('Open phone settings', 'افتح إعدادات الموبايل'),
                ),
              ),
            TextButton(
              key: HomeQuestionCard.notNowKey,
              style: textStyle,
              onPressed: _busy ? null : _notNow,
              child: Text(_copy('Not now', 'مش دلوقتي')),
            ),
          ];
        case _NotifState.needsInstall:
          icon = Icons.add_to_home_screen_outlined;
          title = _copy(
            'Add MAYOS to your Home Screen',
            'ضيف مايوس على الشاشة الرئيسية',
          );
          body = _copy(
            'On iPhone, reminders only work from the installed app. It takes a few taps.',
            'على الآيفون، التذكيرات بتوصل بس لما تفتح مايوس من الشاشة الرئيسية. مش هتاخد غير كام دوسة.',
          );
          buttons = <Widget>[
            FilledButton(
              key: HomeQuestionCard.showMeHowKey,
              style: primaryStyle,
              onPressed: _busy ? null : _openInstallGuide,
              child: Text(_copy('Show me how', 'ورّيني إزاي')),
            ),
            TextButton(
              key: HomeQuestionCard.notNowKey,
              style: textStyle,
              onPressed: _busy ? null : _notNow,
              child: Text(_copy('Not now', 'مش دلوقتي')),
            ),
          ];
        case _NotifState.justTurnedOn:
          icon = Icons.notifications_active;
          title = _copy('Notifications are on', 'الإشعارات اشتغلت');
          body = _justTurnedOnBody(now);
          buttons = <Widget>[
            FilledButton(
              key: HomeQuestionCard.chooseRemindersKey,
              style: primaryStyle,
              onPressed: _openNotificationSettings,
              child: Text(_copy('Choose reminders', 'اختار التذكيرات')),
            ),
            TextButton(
              key: HomeQuestionCard.doneKey,
              style: textStyle,
              onPressed: _dismissJustTurnedOn,
              child: Text(_copy('Done', 'تمام')),
            ),
          ];
      }
    } else {
      icon = Icons.mail_outline;
      title = _copy(
        'News from MAYOS by email?',
        'تحب أخبار مايوس توصلك بالإيميل؟',
      );
      body = _copy(
        'New features and useful updates, now and then. You can stop anytime, in Settings or from any email.',
        'مميزات جديدة وتحديثات مفيدة، من وقت للتاني. وتقدر توقفها في أي وقت من الإعدادات أو من أي إيميل.',
      );
      buttons = <Widget>[
        OutlinedButton(
          key: HomeQuestionCard.emailYesKey,
          style: outlinedStyle,
          onPressed: _busy ? null : () => _answerProductEmail(true),
          child: Text(_copy('Yes, email me', 'أيوه، ابعتولي')),
        ),
        OutlinedButton(
          key: HomeQuestionCard.emailNoKey,
          style: outlinedStyle,
          onPressed: _busy ? null : () => _answerProductEmail(false),
          child: Text(_copy('No thanks', 'لا، شكرًا')),
        ),
      ];
    }

    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: Card(
        key: HomeQuestionCard.cardKey,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Container(
                    width: 40,
                    height: 40,
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      color: c.accentSubtle,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Icon(icon, size: 22, color: c.accent),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(
                          title,
                          style: textTheme.titleMedium
                              ?.copyWith(color: c.textPrimary),
                        ),
                        const SizedBox(height: 4),
                        Text(
                          body,
                          style: textTheme.bodyMedium
                              ?.copyWith(color: c.textSecondary),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              if (_error != null) ...<Widget>[
                const SizedBox(height: 8),
                Text(
                  _error!,
                  style: textTheme.bodySmall?.copyWith(color: c.danger),
                ),
              ],
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: buttons,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Formats a stored 24-hour `HH:MM` reminder time as 12-hour (`5:00 PM` /
/// `5:00 م` / `12:05 ص`). Falls back to [hhmm] if unparseable.
String formatReminderTime12Hour(String hhmm, {required bool arabic}) {
  final List<String> parts = hhmm.trim().split(':');
  if (parts.length != 2) return hhmm;
  final int? hour = int.tryParse(parts[0]);
  final int? minute = int.tryParse(parts[1]);
  if (hour == null ||
      minute == null ||
      hour < 0 ||
      hour > 23 ||
      minute < 0 ||
      minute > 59) {
    return hhmm;
  }
  final bool isPm = hour >= 12;
  final int hour12 = hour % 12 == 0 ? 12 : hour % 12;
  final String mm = minute.toString().padLeft(2, '0');
  final String period = arabic ? (isPm ? 'م' : 'ص') : (isPm ? 'PM' : 'AM');
  return '$hour12:$mm $period';
}
