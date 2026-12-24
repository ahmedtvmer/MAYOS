import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/app.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/android_push.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/browser_key_value_store.dart';
import 'package:mayos_mobile/src/core/local_reminders.dart';
import 'package:mayos_mobile/src/core/rest_length.dart';
import 'package:mayos_mobile/src/core/signup_install_guide.dart';
import 'package:mayos_mobile/src/core/theme/mayos_theme.dart';
import 'package:mayos_mobile/src/core/theme/theme_mode_store.dart';
import 'package:mayos_mobile/src/core/token_store.dart';
import 'package:mayos_mobile/src/core/workout_storage.dart';
import 'package:mayos_mobile/src/features/player/auth/signup_install_guide_view.dart';
import 'package:mayos_mobile/src/features/player/dashboard/dashboard_tab.dart';
import 'package:mayos_mobile/src/features/player/dashboard/home_question_card.dart';
import 'package:mayos_mobile/src/features/player/dashboard/home_question_store.dart';
import 'package:mayos_mobile/src/features/player/tour/feature_list.dart';
import 'package:mayos_mobile/src/features/settings/notification_settings_fold.dart';
import 'package:mayos_mobile/src/providers.dart';
import 'package:mayos_mobile/src/router.dart';

import 'support/auth_harness.dart';
import 'support/fake_analytics_client.dart';
import 'support/fake_mayos_api.dart';

class _MemoryBrowserStore implements BrowserKeyValueStore {
  final Map<String, String> data = <String, String>{};

  @override
  String? getItem(String key) => data[key];

  @override
  void setItem(String key, String value) => data[key] = value;

  @override
  void removeItem(String key) => data.remove(key);
}

class _MemoryPushDeviceIdStore implements PushDeviceIdStore {
  @override
  Future<String> deviceId() async => 'android-device-1';
}

class _FakeLocalScheduler implements LocalReminderScheduler {
  _FakeLocalScheduler({
    this.grantPermission = true,
    this.onPermissionGranted,
  });

  bool grantPermission;
  final VoidCallback? onPermissionGranted;
  int permissionRequests = 0;
  int replaceAllCalls = 0;

  @override
  bool get isSupported => true;

  @override
  Future<bool> requestPermission() async {
    permissionRequests += 1;
    if (grantPermission) onPermissionGranted?.call();
    return grantPermission;
  }

  @override
  Future<void> replaceAll(List<PlannedReminder> reminders) async {
    replaceAllCalls += 1;
  }

  @override
  Future<void> replaceDaily(List<DailyReminder> reminders) async {}

  @override
  set onAction(void Function(DailyReminderAction action)? handler) {}
}

class _FakePushGateway implements PushMessagingGateway {
  _FakePushGateway({
    this.permitted = false,
    this.throwOnHasPermission = false,
  });

  bool permitted;
  final bool throwOnHasPermission;

  @override
  bool get isSupported => true;

  @override
  Future<bool> hasPermission() async {
    if (throwOnHasPermission) {
      throw StateError('Firebase unavailable');
    }
    return permitted;
  }

  @override
  Future<bool> requestPermission() async => permitted;

  @override
  Future<String?> token() async => 'fcm-token-1';

  @override
  Stream<String> get tokenRefreshes => const Stream<String>.empty();

  @override
  Future<void> deleteToken() async {}

  @override
  Stream<String> get openedLocations => const Stream<String>.empty();
}

class _ThrowingHomeQuestionStore extends HomeQuestionStore {
  _ThrowingHomeQuestionStore()
      : super(isWeb: false, browser: _MemoryBrowserStore());

  @override
  Future<void> markProductEmailDone(String accountId) async {
    throw StateError('keystore unavailable');
  }
}

class _FakeWebBridge implements WebPushDeviceBridge {
  _FakeWebBridge({
    required this.state,
    this.denyOnEnable = false,
  });

  Map<String, dynamic> state;
  bool denyOnEnable;
  int enableCalls = 0;
  bool enableStartedSynchronously = false;

  @override
  bool get isWeb => true;

  @override
  Map<String, dynamic> deviceState() => Map<String, dynamic>.from(state);

  @override
  Future<Map<String, dynamic>?> enable(String publicKey) {
    enableCalls += 1;
    enableStartedSynchronously = true;
    if (denyOnEnable) {
      state = <String, dynamic>{...state, 'permission': 'denied'};
      return Future<Map<String, dynamic>?>.value(null);
    }
    return Future<Map<String, dynamic>?>.value(
      <String, dynamic>{
        'device_id': state['device_id'] ?? 'web-dev-1',
        'endpoint': 'https://push.example/sub-1',
        'keys': <String, String>{'p256dh': 'k1', 'auth': 'a1'},
      },
    );
  }
}

Map<String, dynamic> _latestSession({String date = '2026-12-20'}) =>
    <String, dynamic>{
      'session_id': 'sess-1',
      'session_date': date,
      'split_name': 'Upper 1',
      'day_order': 1,
      'program_version': 1,
      'duration_seconds': 3600,
      'working_sets': 12,
      'volume_kg': 4200,
    };

Map<String, dynamic> _defaultPushPrefs({
  bool workoutReminders = false,
  String reminderTime = '18:00',
}) =>
    <String, dynamic>{
      'workout_reminders': workoutReminders,
      'alerts': true,
      'coach_updates': true,
      'reminder_time': reminderTime,
      'quiet_start': '22:00',
      'quiet_end': '08:00',
      'timezone': 'Africa/Cairo',
    };

FakeMayosApi _signedInApi({
  String username = 'alice',
  String language = 'en',
  bool trained = true,
  bool productEmailsOptedIn = false,
  bool pushEnabled = true,
  bool fcmEnabled = false,
  bool pushSubscribed = false,
  Map<String, dynamic>? pushPrefs,
  List<int>? scheduleWeekdays,
  String latestDate = '2026-12-20',
}) {
  final FakeMayosApi api = FakeMayosApi()
    ..currentUsername = username
    ..issuedToken = 'token-$username'
    ..displayLanguage = language
    ..profileExists = true
    ..recoveryEmail = '$username@example.com'
    ..recoveryEmailVerified = true
    ..tourSeenVersion = tourCurrentVersion
    ..whatsNewSeenRelease = currentFeatureRelease
    ..productEmailsOptedIn = productEmailsOptedIn
    ..pushEnabled = pushEnabled
    ..fcmEnabled = fcmEnabled
    ..pushSubscribed = pushSubscribed
    ..pushPublicKey = pushEnabled ? 'vapid-public-key' : null
    ..pushPreferences = pushPrefs ?? _defaultPushPrefs()
    ..latestSessionBody = trained ? _latestSession(date: latestDate) : null;
  if (scheduleWeekdays != null) {
    api.scheduleEmpty = false;
    api.scheduleVersions = <Map<String, dynamic>>[
      <String, dynamic>{
        'schedule_id': 'schedule-1',
        'weekdays': scheduleWeekdays,
        'timezone': 'Africa/Cairo',
        'effective_from': '2026-12-01',
      },
    ];
    api.trainingPauses = <Map<String, dynamic>>[];
  } else {
    api.scheduleEmpty = true;
    api.trainingPauses = <Map<String, dynamic>>[];
  }
  return api;
}

Future<ProviderContainer> _startOneApp(
  WidgetTester tester,
  FakeMayosApi api, {
  FakeAnalyticsClient? analytics,
  DateTime Function()? clock,
  _MemoryBrowserStore? browserStore,
  List<Override> extraOverrides = const <Override>[],
  ThemeMode initialTheme = ThemeMode.light,
  Size? surfaceSize,
  double textScale = 1.0,
}) async {
  if (surfaceSize != null) {
    tester.view.physicalSize = surfaceSize;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
  }
  final InMemoryTokenStore tokens = InMemoryTokenStore();
  await tokens.save(api.issuedToken!);
  final FakeAnalyticsClient fakeAnalytics = analytics ?? FakeAnalyticsClient();
  final _MemoryBrowserStore browser = browserStore ?? _MemoryBrowserStore();
  final ProviderContainer container = authContainerFor(
    api,
    tokens,
    analytics: fakeAnalytics,
    savedPlayerDataBrowser: browser,
    extraOverrides: <Override>[
      browserKeyValueStoreProvider.overrideWithValue(browser),
      clockProvider.overrideWithValue(
        clock ?? () => DateTime(2026, 12, 24, 10, 0),
      ),
      draftStoreProvider.overrideWithValue(InMemoryDraftStore()),
      workoutCacheStoreProvider.overrideWithValue(InMemoryWorkoutCacheStore()),
      activeWorkoutStoreProvider.overrideWithValue(InMemoryActiveWorkoutStore()),
      baselineCacheStoreProvider
          .overrideWithValue(InMemoryBaselineCacheStore()),
      restLengthStoreProvider.overrideWithValue(InMemoryRestLengthStore()),
      themeModeStoreProvider
          .overrideWithValue(InMemoryThemeModeStore(initialTheme)),
      pushDeviceIdStoreProvider.overrideWithValue(_MemoryPushDeviceIdStore()),
      ...extraOverrides,
    ],
  );
  addTearDown(() {
    container.read(draftSyncServiceProvider).stop();
    container.dispose();
  });
  Widget app = UncontrolledProviderScope(
    container: container,
    child: const MayosApp(),
  );
  if (textScale != 1.0) {
    app = MediaQuery(
      data: MediaQueryData(
        size: surfaceSize ?? const Size(800, 600),
        textScaler: TextScaler.linear(textScale),
      ),
      child: app,
    );
  }
  await tester.pumpWidget(app);
  await _pumpUntil(tester, () => find.byKey(DashboardTab.listKey).evaluate().isNotEmpty);
  return container;
}

Future<void> _pumpUntil(
  WidgetTester tester,
  bool Function() condition, {
  int maxPumps = 60,
}) async {
  for (int i = 0; i < maxPumps; i++) {
    await tester.pump(const Duration(milliseconds: 50));
    if (condition()) return;
  }
}

void main() {
  setUp(() {
    FlutterSecureStorage.setMockInitialValues(<String, String>{});
  });

  group('Notifications card states in EN and AR', () {
    for (final String lang in <String>['en', 'ar']) {
      testWidgets('can_turn_on -> just_turned_on with planned day ($lang)',
          (tester) async {
        final FakeAnalyticsClient analytics = FakeAnalyticsClient();
        final _FakePushGateway gateway = _FakePushGateway(permitted: false);
        final _FakeLocalScheduler scheduler = _FakeLocalScheduler(
          onPermissionGranted: () => gateway.permitted = true,
        );
        // 2026-12-24 is Thursday; next scheduled weekday is Friday (5).
        final FakeMayosApi api = _signedInApi(
          language: lang,
          fcmEnabled: true,
          scheduleWeekdays: <int>[5, 7],
          pushPrefs: _defaultPushPrefs(reminderTime: '18:30'),
        );
        await _startOneApp(
          tester,
          api,
          analytics: analytics,
          clock: () => DateTime(2026, 12, 24, 10, 0),
          extraOverrides: <Override>[
            localReminderSchedulerProvider.overrideWithValue(scheduler),
            pushMessagingGatewayProvider.overrideWithValue(gateway),
          ],
        );

        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        expect(
          find.text(lang == 'ar' ? 'خلّي مايوس يفكّرك' : 'Let MAYOS remind you'),
          findsOneWidget,
        );
        expect(
          find.text(lang == 'ar' ? 'شغّل الإشعارات' : 'Turn on notifications'),
          findsOneWidget,
        );
        expect(
          find.text(lang == 'ar' ? 'مش دلوقتي' : 'Not now'),
          findsOneWidget,
        );

        // Shown event emitted once with state=can_turn_on.
        final List<Map<String, Object>> shown = analytics.events
            .where((e) => e['event'] == 'notifications_card_shown')
            .toList();
        expect(shown, hasLength(1));
        expect(shown.single['properties'], <String, Object>{
          'state': 'can_turn_on',
        });

        await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
        await tester.pumpAndSettle();

        // Android device registration + preferences + local sync happened.
        expect(scheduler.permissionRequests, 1);
        expect(api.pushPreferences!['workout_reminders'], isTrue);
        expect(api.registeredFcmTokens, hasLength(1));
        expect(api.localReminderRequests, greaterThanOrEqualTo(1));
        expect(
          analytics.events.where((e) => e['event'] == 'notifications_card_turned_on'),
          hasLength(1),
        );

        expect(
          find.text(lang == 'ar' ? 'الإشعارات اشتغلت' : 'Notifications are on'),
          findsOneWidget,
        );
        expect(
          find.text(
            lang == 'ar'
                ? 'تذكير تمرينك الجاي هيوصلك يوم الجمعة الساعة 6:30 م.'
                : 'Your next workout reminder comes on Friday at 6:30 PM.',
          ),
          findsOneWidget,
        );

        await tester.tap(find.byKey(HomeQuestionCard.doneKey));
        await tester.pumpAndSettle();
        expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
      });

      testWidgets('just_turned_on without planned day ($lang)', (tester) async {
        final _FakeLocalScheduler scheduler = _FakeLocalScheduler();
        final FakeMayosApi api = _signedInApi(language: lang);
        await _startOneApp(
          tester,
          api,
          extraOverrides: <Override>[
            localReminderSchedulerProvider.overrideWithValue(scheduler),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
        await tester.pumpAndSettle();

        expect(
          find.text(
            lang == 'ar'
                ? 'هتوصلك تذكيراتك من دلوقتي.'
                : 'You will get your reminders from now on.',
          ),
          findsOneWidget,
        );
        expect(
          find.text(lang == 'ar' ? 'اختار التذكيرات' : 'Choose reminders'),
          findsOneWidget,
        );
      });

      testWidgets('Android blocked state, open phone settings, and resume re-check ($lang)',
          (tester) async {
        final _FakeLocalScheduler scheduler =
            _FakeLocalScheduler(grantPermission: false);
        final _FakePushGateway gateway = _FakePushGateway(permitted: false);
        int settingsOpened = 0;
        final FakeMayosApi api = _signedInApi(language: lang);
        await _startOneApp(
          tester,
          api,
          extraOverrides: <Override>[
            localReminderSchedulerProvider.overrideWithValue(scheduler),
            pushMessagingGatewayProvider.overrideWithValue(gateway),
            openAppNotificationSettingsProvider.overrideWithValue(() async {
              settingsOpened += 1;
              return true;
            }),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
        await tester.pumpAndSettle();

        expect(
          find.text(
            lang == 'ar'
                ? 'الإشعارات مقفولة من موبايلك'
                : 'Notifications are blocked',
          ),
          findsOneWidget,
        );
        expect(
          find.text(
            lang == 'ar'
                ? 'افتح إعدادات الموبايل واسمح بإشعارات مايوس.'
                : 'Your phone is blocking them. Open its settings and allow notifications for MAYOS.',
          ),
          findsOneWidget,
        );
        expect(
          find.byKey(HomeQuestionCard.openSettingsKey),
          findsOneWidget,
        );
        await tester.tap(find.byKey(HomeQuestionCard.openSettingsKey));
        await tester.pump();
        expect(settingsOpened, 1);

        // User enables notifications in phone settings and returns to MAYOS.
        gateway.permitted = true;
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
        await tester.pumpAndSettle();
        expect(
          find.text(lang == 'ar' ? 'الإشعارات اشتغلت' : 'Notifications are on'),
          findsOneWidget,
        );
      });

      testWidgets('Web blocked state shows Not now only ($lang)', (tester) async {
        final FakeAnalyticsClient analytics = FakeAnalyticsClient();
        final _FakeWebBridge webBridge = _FakeWebBridge(
          state: <String, dynamic>{
            'supported': true,
            'needs_install': false,
            'permission': 'denied',
            'device_id': 'web-1',
            'timezone': 'Africa/Cairo',
          },
        );
        final FakeMayosApi api = _signedInApi(language: lang);
        await _startOneApp(
          tester,
          api,
          analytics: analytics,
          extraOverrides: <Override>[
            webPushDeviceBridgeProvider.overrideWithValue(webBridge),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        expect(
          find.text(lang == 'ar' ? 'الإشعارات مقفولة' : 'Notifications are blocked'),
          findsOneWidget,
        );
        expect(find.byKey(HomeQuestionCard.openSettingsKey), findsNothing);
        expect(find.byKey(HomeQuestionCard.notNowKey), findsOneWidget);
        expect(
          analytics.events
              .where((e) => e['event'] == 'notifications_card_shown')
              .single['properties'],
          <String, Object>{'state': 'blocked'},
        );
      });

      testWidgets('Web needs_install state opens install guide ($lang)',
          (tester) async {
        final FakeAnalyticsClient analytics = FakeAnalyticsClient();
        final _FakeWebBridge webBridge = _FakeWebBridge(
          state: <String, dynamic>{
            'supported': false,
            'needs_install': true,
            'permission': 'default',
            'device_id': 'ios-web-1',
            'timezone': 'Africa/Cairo',
          },
        );
        final FakeMayosApi api = _signedInApi(language: lang);
        await _startOneApp(
          tester,
          api,
          analytics: analytics,
          extraOverrides: <Override>[
            webPushDeviceBridgeProvider.overrideWithValue(webBridge),
            signupInstallGuideProvider
                .overrideWithValue(SignupInstallGuide.safari),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        expect(
          find.text(
            lang == 'ar'
                ? 'ضيف مايوس على الشاشة الرئيسية'
                : 'Add MAYOS to your Home Screen',
          ),
          findsOneWidget,
        );
        expect(
          find.text(
            lang == 'ar'
                ? 'على الآيفون، التذكيرات بتوصل بس لما تفتح مايوس من الشاشة الرئيسية. مش هتاخد غير كام دوسة.'
                : 'On iPhone, reminders only work from the installed app. It takes a few taps.',
          ),
          findsOneWidget,
        );
        expect(
          analytics.events
              .where((e) => e['event'] == 'notifications_card_shown')
              .single['properties'],
          <String, Object>{'state': 'needs_install'},
        );

        await tester.tap(find.byKey(HomeQuestionCard.showMeHowKey));
        await tester.pumpAndSettle();
        expect(find.byType(SignupInstallGuideView), findsOneWidget);
        expect(
          find.text(
            lang == 'ar'
                ? 'على الآيفون، التذكيرات بتوصل بس من التطبيق المتضاف. هتسجّل دخولك فيه مرة واحدة.'
                : 'On iPhone, reminders only work from the installed app. Log in once there.',
          ),
          findsOneWidget,
        );
        expect(
          find.textContaining(
            lang == 'ar'
                ? 'افتح مايوس من الشاشة الرئيسية وسجّل دخولك'
                : 'Open MAYOS from your home screen and log in',
          ),
          findsOneWidget,
        );
      });

      testWidgets('Product email card in $lang has two outlined buttons',
          (tester) async {
        final FakeAnalyticsClient analytics = FakeAnalyticsClient();
        final FakeMayosApi api = _signedInApi(
          language: lang,
          pushPrefs: _defaultPushPrefs(workoutReminders: true),
        );
        await _startOneApp(
          tester,
          api,
          analytics: analytics,
          extraOverrides: <Override>[
            localReminderSchedulerProvider
                .overrideWithValue(_FakeLocalScheduler()),
            pushMessagingGatewayProvider
                .overrideWithValue(_FakePushGateway(permitted: true)),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        expect(
          find.text(
            lang == 'ar'
                ? 'تحب أخبار مايوس توصلك بالإيميل؟'
                : 'News from MAYOS by email?',
          ),
          findsOneWidget,
        );
        final OutlinedButton yesBtn = tester.widget<OutlinedButton>(
          find.byKey(HomeQuestionCard.emailYesKey),
        );
        final OutlinedButton noBtn = tester.widget<OutlinedButton>(
          find.byKey(HomeQuestionCard.emailNoKey),
        );
        expect(yesBtn, isA<OutlinedButton>());
        expect(noBtn, isA<OutlinedButton>());
        expect(
          find.descendant(
            of: find.byKey(HomeQuestionCard.cardKey),
            matching: find.byType(FilledButton),
          ),
          findsNothing,
        );
        expect(
          analytics.events.where((e) => e['event'] == 'product_email_card_shown'),
          hasLength(1),
        );
      });
    }
  });

  group('Web turn-on registration and error handling', () {
    testWidgets('Web turn-on starts permission synchronously and registers device',
        (tester) async {
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      final _FakeWebBridge webBridge = _FakeWebBridge(
        state: <String, dynamic>{
          'supported': true,
          'needs_install': false,
          'permission': 'default',
          'device_id': 'web-dev-1',
          'timezone': 'Africa/Cairo',
        },
      );
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        analytics: analytics,
        extraOverrides: <Override>[
          webPushDeviceBridgeProvider.overrideWithValue(webBridge),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
      await tester.pumpAndSettle();

      expect(webBridge.enableCalls, 1);
      expect(webBridge.enableStartedSynchronously, isTrue);
      expect(api.savedPushSubscriptions, hasLength(1));
      expect(api.pushPreferences!['workout_reminders'], isTrue);
      expect(
        analytics.events
            .where((e) => e['event'] == 'notifications_card_turned_on'),
        hasLength(1),
      );
      expect(find.text('Notifications are on'), findsOneWidget);
    });

    testWidgets('Web turn-on network failure shows error and keeps button',
        (tester) async {
      final _FakeWebBridge webBridge = _FakeWebBridge(
        state: <String, dynamic>{
          'supported': true,
          'needs_install': false,
          'permission': 'default',
          'device_id': 'web-dev-1',
          'timezone': 'Africa/Cairo',
        },
      );
      final FakeMayosApi api = _signedInApi()..pushSaveFails = true;
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          webPushDeviceBridgeProvider.overrideWithValue(webBridge),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
      await tester.pumpAndSettle();

      expect(
        find.text('Could not turn on notifications. Try again.'),
        findsOneWidget,
      );
      expect(find.byKey(HomeQuestionCard.turnOnKey), findsOneWidget);
    });

    testWidgets('Web refused browser permission transitions to blocked state',
        (tester) async {
      final _FakeWebBridge webBridge = _FakeWebBridge(
        denyOnEnable: true,
        state: <String, dynamic>{
          'supported': true,
          'needs_install': false,
          'permission': 'default',
          'device_id': 'web-dev-1',
          'timezone': 'Africa/Cairo',
        },
      );
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          webPushDeviceBridgeProvider.overrideWithValue(webBridge),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.turnOnKey));
      await tester.pumpAndSettle();

      expect(find.text('Notifications are blocked'), findsOneWidget);
      expect(find.byKey(HomeQuestionCard.openSettingsKey), findsNothing);
      expect(find.byKey(HomeQuestionCard.notNowKey), findsOneWidget);
    });

    testWidgets('lost web registration is asked again because turning on does not mark done',
        (tester) async {
      final _FakeWebBridge webBridge = _FakeWebBridge(
        state: <String, dynamic>{
          'supported': true,
          'needs_install': false,
          'permission': 'default',
          'device_id': 'web-dev-1',
          'timezone': 'Africa/Cairo',
        },
      );
      final FakeMayosApi api = _signedInApi(
        pushSubscribed: false,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          webPushDeviceBridgeProvider.overrideWithValue(webBridge),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });
  });

  group('14-day snooze, 3-ask cap, legacy 1 value, and one card per day', () {
    testWidgets('13 days after Not now stays hidden', (tester) async {
      final DateTime day0 = DateTime(2026, 12, 1, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.notificationsKey('account-alice'): jsonEncode(
          <String, Object?>{
            'count': 1,
            'last_not_now_at': day0.toUtc().toIso8601String(),
            'done': false,
          },
        ),
        HomeQuestionStore.productEmailDoneKey('account-alice'): '1',
      });
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        clock: () => day0.add(const Duration(days: 13)),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('14 days after Not now asks again', (tester) async {
      final DateTime day0 = DateTime(2026, 12, 1, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.notificationsKey('account-alice'): jsonEncode(
          <String, Object?>{
            'count': 1,
            'last_not_now_at': day0.toUtc().toIso8601String(),
            'done': false,
          },
        ),
      });
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        clock: () => day0.add(const Duration(days: 14)),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });

    testWidgets('third Not now stops asking forever even after 14+ days',
        (tester) async {
      final DateTime day0 = DateTime(2026, 12, 1, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.notificationsKey('account-alice'): jsonEncode(
          <String, Object?>{
            'count': 3,
            'last_not_now_at': day0.toUtc().toIso8601String(),
            'done': false,
          },
        ),
        HomeQuestionStore.productEmailDoneKey('account-alice'): '1',
      });
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        clock: () => day0.add(const Duration(days: 30)),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('old legacy "1" value counts as one Not now and asks again now',
        (tester) async {
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.legacyAndroidDismissedKey('account-alice'): '1',
      });
      final FakeMayosApi api = _signedInApi();
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        analytics: analytics,
        clock: () => DateTime(2026, 12, 24, 10, 0),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
      await tester.tap(find.byKey(HomeQuestionCard.notNowKey));
      await tester.pumpAndSettle();

      final NotificationsCardRecord record = await container
          .read(homeQuestionStoreProvider)
          .readNotifications('account-alice');
      expect(record.notNowCount, 2);
      expect(
        analytics.events.where((e) => e['event'] == 'notifications_card_not_now'),
        hasLength(1),
      );
    });

    testWidgets('never shows both cards on the same local day', (tester) async {
      final DateTime today = DateTime(2026, 12, 24, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.notificationsKey('account-alice'): jsonEncode(
          <String, Object?>{
            'count': 1,
            'last_not_now_at': today.toUtc().toIso8601String(),
            'done': false,
          },
        ),
        HomeQuestionStore.notificationsShownDayKey('account-alice'):
            localCalendarDay(today),
      });
      final FakeMayosApi api = _signedInApi(productEmailsOptedIn: false);
      await _startOneApp(
        tester,
        api,
        clock: () => today.add(const Duration(hours: 2)),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('email card shown today blocks notifications card today',
        (tester) async {
      final DateTime today = DateTime(2026, 12, 24, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.productEmailShownDayKey('account-alice'):
            localCalendarDay(today),
        HomeQuestionStore.productEmailDoneKey('account-alice'): '1',
      });
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        clock: () => today.add(const Duration(hours: 2)),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('email card shown yesterday does not block notifications card today',
        (tester) async {
      final DateTime yesterday = DateTime(2026, 12, 23, 10, 0);
      FlutterSecureStorage.setMockInitialValues(<String, String>{
        HomeQuestionStore.productEmailShownDayKey('account-alice'):
            localCalendarDay(yesterday),
        HomeQuestionStore.productEmailDoneKey('account-alice'): '1',
      });
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        clock: () => DateTime(2026, 12, 24, 10, 0),
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });
  });

  group('Product emails yes, no, and failure', () {
    testWidgets('Yes opts in, emits analytics, and hides card', (tester) async {
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      final FakeMayosApi api = _signedInApi(
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      await _startOneApp(
        tester,
        api,
        analytics: analytics,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.emailYesKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.emailYesKey));
      await tester.pumpAndSettle();

      expect(api.productEmailsOptedIn, isTrue);
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
      final Map<String, Object> answered = analytics.events
          .singleWhere((e) => e['event'] == 'product_email_card_answered');
      expect(answered['properties'], <String, Object>{'answer': 'yes'});
    });

    testWidgets('No thanks keeps opted out, emits analytics, and hides card',
        (tester) async {
      final FakeAnalyticsClient analytics = FakeAnalyticsClient();
      final FakeMayosApi api = _signedInApi(
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      await _startOneApp(
        tester,
        api,
        analytics: analytics,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.emailNoKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.emailNoKey));
      await tester.pumpAndSettle();

      expect(api.productEmailsOptedIn, isFalse);
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
      final Map<String, Object> answered = analytics.events
          .singleWhere((e) => e['event'] == 'product_email_card_answered');
      expect(answered['properties'], <String, Object>{'answer': 'no'});
    });

    testWidgets('Yes save failure shows error and keeps buttons',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      )..productEmailsSaveFails = true;
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.emailYesKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.emailYesKey));
      await tester.pumpAndSettle();

      expect(api.productEmailsOptedIn, isFalse);
      expect(find.byKey(HomeQuestionCard.emailYesKey), findsOneWidget);
      expect(find.byKey(HomeQuestionCard.emailNoKey), findsOneWidget);
    });
  });

  group('Suppression, Settings opt-out, account switch, and responsive layout',
      () {
    testWidgets('shows nothing while a workout is active', (tester) async {
      final InMemoryActiveWorkoutStore workoutStore =
          InMemoryActiveWorkoutStore();
      await workoutStore.write(
        'account-alice',
        ActiveWorkout(
          id: 'workout-1',
          accountId: 'account-alice',
          dayOrder: 1,
          dayName: 'Upper 1',
          programVersion: 1,
          weekOrder: 1,
          startedAt: DateTime(2026, 12, 24, 9, 30).toUtc().toIso8601String(),
          exercises: const <ActiveWorkoutExercise>[],
          baselines: const <String, BaselineExercise>{},
        ),
      );
      final FakeMayosApi api = _signedInApi();
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          activeWorkoutStoreProvider.overrideWithValue(workoutStore),
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('turning product emails off in Settings prevents Home card',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: true,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      container.read(routerProvider).push(settingsPath);
      await tester.pumpAndSettle();
      final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(api.productEmailsOptedIn, isFalse);

      container.read(routerProvider).pop();
      await tester.pumpAndSettle();
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('turning notifications off in Settings prevents Home card',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: true,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      container.read(routerProvider).push(playerNotificationsPath);
      await tester.pumpAndSettle();
      final Finder expandButton = find.byKey(NotificationSettingsFold.changeKey);
      await _pumpUntil(tester, () => expandButton.evaluate().isNotEmpty);
      await tester.tap(expandButton);
      await tester.pumpAndSettle();
      final Finder toggle =
          find.byKey(const Key('android_workout_reminders_switch'));
      await _pumpUntil(tester, () => toggle.evaluate().isNotEmpty);
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(api.pushPreferences!['workout_reminders'], isFalse);

      container.read(routerProvider).pop();
      await tester.pumpAndSettle();
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('Android with reminders on but no phone permission is still asked',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: true,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: false)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });

    testWidgets('Android with reminders on and phone permission is not asked',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: true,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('Android permission check throwing still shows the card',
        (tester) async {
      final FakeMayosApi api = _signedInApi(productEmailsOptedIn: true);
      await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider.overrideWithValue(
            _FakePushGateway(throwOnHasPermission: true),
          ),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });

    testWidgets('opening notification Settings with filled cache raises no error',
        (tester) async {
      final FakeMayosApi api = _signedInApi(productEmailsOptedIn: true);
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: false)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(container.read(pushStatusCacheProvider), isNotNull);

      container.read(routerProvider).push(playerNotificationsPath);
      await tester.pumpAndSettle();
      final Finder expandButton = find.byKey(NotificationSettingsFold.changeKey);
      await _pumpUntil(tester, () => expandButton.evaluate().isNotEmpty);
      await tester.tap(expandButton);
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(
        find.byKey(const Key('android_workout_reminders_switch')),
        findsOneWidget,
      );
    });

    testWidgets('storage failure while turning product emails off in Settings finishes cleanly',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: true,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
          homeQuestionStoreProvider
              .overrideWithValue(_ThrowingHomeQuestionStore()),
        ],
      );
      container.read(routerProvider).push(settingsPath);
      await tester.pumpAndSettle();
      final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();

      expect(tester.takeException(), isNull);
      expect(api.productEmailsOptedIn, isFalse);
      final SwitchListTile tile = tester.widget<SwitchListTile>(toggle);
      expect(tile.value, isFalse);
      expect(tile.onChanged, isNotNull);
    });

    testWidgets('turning notifications on in Settings hides mounted Home card',
        (tester) async {
      final _FakePushGateway gateway = _FakePushGateway(permitted: false);
      final _FakeLocalScheduler scheduler = _FakeLocalScheduler();
      final FakeMayosApi api = _signedInApi(productEmailsOptedIn: true);
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider.overrideWithValue(scheduler),
          pushMessagingGatewayProvider.overrideWithValue(gateway),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);

      container.read(routerProvider).push(playerNotificationsPath);
      await tester.pumpAndSettle();
      final Finder expandButton = find.byKey(NotificationSettingsFold.changeKey);
      await _pumpUntil(tester, () => expandButton.evaluate().isNotEmpty);
      await tester.tap(expandButton);
      await tester.pumpAndSettle();
      gateway.permitted = true;
      final Finder toggle =
          find.byKey(const Key('android_workout_reminders_switch'));
      await _pumpUntil(tester, () => toggle.evaluate().isNotEmpty);
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(api.pushPreferences!['workout_reminders'], isTrue);

      container.read(routerProvider).pop();
      await tester.pumpAndSettle();
      await tester.pump(const Duration(milliseconds: 200));
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('turning product emails on in Settings hides mounted Home card',
        (tester) async {
      final FakeMayosApi api = _signedInApi(
        productEmailsOptedIn: false,
        pushPrefs: _defaultPushPrefs(workoutReminders: true),
      );
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
          pushMessagingGatewayProvider
              .overrideWithValue(_FakePushGateway(permitted: true)),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.emailYesKey).evaluate().isNotEmpty,
      );

      container.read(routerProvider).push(settingsPath);
      await tester.pumpAndSettle();
      final Finder toggle = find.byKey(const Key('product_emails_opt_in'));
      await tester.ensureVisible(toggle);
      await tester.tap(toggle);
      await tester.pumpAndSettle();
      expect(api.productEmailsOptedIn, isTrue);

      container.read(routerProvider).pop();
      await tester.pumpAndSettle();
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);
    });

    testWidgets('SignupInstallGuideView keeps signup wording when onDone is null',
        (tester) async {
      final FakeMayosApi api = _signedInApi();
      final InMemoryTokenStore tokens = InMemoryTokenStore();
      final ProviderContainer container = authContainerFor(api, tokens);
      addTearDown(container.dispose);
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp(
            theme: MayosTheme.lightForLanguage('en'),
            home: const SignupInstallGuideView(guide: SignupInstallGuide.safari),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Install MAYOS first, then create your account'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Open MAYOS from your home screen and create your account'),
        findsOneWidget,
      );
    });

    test('formatReminderTime12Hour formats 00:xx, 12:xx, AM and PM in EN and AR',
        () {
      expect(formatReminderTime12Hour('00:05', arabic: false), '12:05 AM');
      expect(formatReminderTime12Hour('00:05', arabic: true), '12:05 ص');
      expect(formatReminderTime12Hour('12:30', arabic: false), '12:30 PM');
      expect(formatReminderTime12Hour('12:30', arabic: true), '12:30 م');
      expect(formatReminderTime12Hour('17:00', arabic: false), '5:00 PM');
      expect(formatReminderTime12Hour('17:00', arabic: true), '5:00 م');
      expect(formatReminderTime12Hour('07:15', arabic: false), '7:15 AM');
      expect(formatReminderTime12Hour('07:15', arabic: true), '7:15 ص');
    });

    testWidgets('account switch does not leak answers from previous account',
        (tester) async {
      final FakeMayosApi api = _signedInApi(username: 'alice');
      api.passwords['bob'] = 'password-123';
      final ProviderContainer container = await _startOneApp(
        tester,
        api,
        extraOverrides: <Override>[
          localReminderSchedulerProvider
              .overrideWithValue(_FakeLocalScheduler()),
        ],
      );
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      await tester.tap(find.byKey(HomeQuestionCard.notNowKey));
      await tester.pumpAndSettle();
      expect(find.byKey(HomeQuestionCard.cardKey), findsNothing);

      // Sign out Alice and sign in Bob in the same app.
      await container.read(authControllerProvider.notifier).logout();
      await tester.pumpAndSettle();
      api.currentUsername = 'bob';
      api.issuedToken = 'token-bob';
      await container
          .read(authControllerProvider.notifier)
          .login(username: 'bob', password: 'password-123');
      await _pumpUntil(
        tester,
        () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
      );
      expect(find.text('Let MAYOS remind you'), findsOneWidget);
    });

    for (final String lang in <String>['en', 'ar']) {
      testWidgets('no overflow at 320 px width and text scale 2.0 ($lang)',
          (tester) async {
        final FakeMayosApi api = _signedInApi(language: lang);
        await _startOneApp(
          tester,
          api,
          surfaceSize: const Size(320, 800),
          textScale: 2.0,
          initialTheme: lang == 'ar' ? ThemeMode.dark : ThemeMode.light,
          extraOverrides: <Override>[
            localReminderSchedulerProvider
                .overrideWithValue(_FakeLocalScheduler()),
          ],
        );
        await _pumpUntil(
          tester,
          () => find.byKey(HomeQuestionCard.cardKey).evaluate().isNotEmpty,
        );
        expect(tester.takeException(), isNull);
        final Size turnOnSize =
            tester.getSize(find.byKey(HomeQuestionCard.turnOnKey));
        final Size notNowSize =
            tester.getSize(find.byKey(HomeQuestionCard.notNowKey));
        expect(turnOnSize.height, greaterThanOrEqualTo(48));
        expect(notNowSize.height, greaterThanOrEqualTo(48));
      });
    }
  });
}
