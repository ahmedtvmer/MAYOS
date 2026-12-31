import 'dart:async';

import 'package:posthog_flutter/posthog_flutter.dart';

import 'client_dimensions.dart';
import 'install_prompt_store.dart';
import 'posthog_web_setup_stub.dart'
    if (dart.library.js_interop) 'posthog_web_setup_web.dart';

const String configuredPostHogClientKey =
    String.fromEnvironment('POSTHOG_CLIENT_KEY');
const String postHogEuHost = 'https://eu.i.posthog.com';

const Set<String> onboardingAnalyticsSteps = <String>{
  'disclosure',
  'gender',
  'birthday',
  'height_cm',
  'weight_kg',
  'target_weight_kg',
  'current_goal',
  'training_experience',
  'level_training_time',
  'level_training_now',
  'level_progress',
  'level_lifts',
  'weekly_frequency',
  'session_minutes',
  'equipment_access',
  'injury_areas',
  'stress_level',
  'sleep_hours',
  'skipped_exercises',
  'weak_points',
  'review',
};

/// Why an onboarding answer was not accepted (#1041).
const Set<String> onboardingStepErrorKinds = <String>{
  'validation',
  'server',
  'offline',
};

/// How waiting for the first program ended (#1042).
const Set<String> programWaitOutcomes = <String>{'ready', 'failed', 'left'};

/// States reported when the Home notifications card is shown (#1199).
const Set<String> notificationsCardStates = <String>{
  'can_turn_on',
  'blocked',
  'needs_install',
};

/// Answers reported for the Home product-email card (#1199).
const Set<String> productEmailCardAnswers = <String>{'yes', 'no'};

/// Seconds sent in onboarding timings are capped at an hour.
const int onboardingSecondsCap = 3600;

abstract interface class AnalyticsClient {
  void setEnabled(bool enabled);

  void identify(String accountId, {required String role});

  void onboardingStepViewed(String step);

  /// The answer on [step] was accepted after [secondsOnStep] (#1041).
  void onboardingStepCompleted(String step, {required int secondsOnStep});

  /// An attempt on [step] failed; [errorKind] is one of
  /// [onboardingStepErrorKinds] (#1041). Never carries the answer.
  void onboardingStepError(String step, {required String errorKind});

  /// The Player confirmed onboarding and the program build started (#1042).
  void programWaitStarted();

  /// The program wait ended: [outcome] is one of [programWaitOutcomes].
  void programWaitEnded({required String outcome, required int waitSeconds});

  void workoutStarted();

  void workoutDraftDiscarded({required String workoutId});

  void notificationsCardShown({required String state});

  void notificationsCardTurnedOn();

  void notificationsCardNotNow();

  void productEmailCardShown();

  void productEmailCardAnswered({required String answer});

  void shareCardShared({
    required String source,
    required bool hasPhoto,
    required String photoSource,
  });

  void shareCardFailed({required String source, required String stage, required String errorType});

  void installPromptShown(InstallPromptVariant variant);

  void installPromptAccepted(InstallPromptVariant variant);

  void installPromptDismissed(InstallPromptVariant variant);

  void appInstalled(InstallPromptVariant variant);

  void appLaunched({required String displayMode});

  void tourEvent(String event, {int? step, bool replay = false});

  /// A first-visit guide was shown, skipped or finished (#1359).
  void guideEvent(String event, {required String guide, bool replay = false});

  void showMeTapped(String featureId, {String? source});

  /// [example] is a fixed id, never chat text (#1350).
  void assistantExampleTapped(String example);

  void whatsNewOpened({
    required int releaseCount,
    required int highestRelease,
    required String source,
  });

  void reset();
}

class NoOpAnalyticsClient implements AnalyticsClient {
  const NoOpAnalyticsClient();

  @override
  void setEnabled(bool enabled) {}

  @override
  void identify(String accountId, {required String role}) {}

  @override
  void onboardingStepViewed(String step) {}

  @override
  void onboardingStepCompleted(String step, {required int secondsOnStep}) {}

  @override
  void onboardingStepError(String step, {required String errorKind}) {}

  @override
  void programWaitStarted() {}

  @override
  void programWaitEnded({required String outcome, required int waitSeconds}) {}

  @override
  void workoutStarted() {}

  @override
  void workoutDraftDiscarded({required String workoutId}) {}

  @override
  void notificationsCardShown({required String state}) {}

  @override
  void notificationsCardTurnedOn() {}

  @override
  void notificationsCardNotNow() {}

  @override
  void productEmailCardShown() {}

  @override
  void productEmailCardAnswered({required String answer}) {}

  @override
  void shareCardShared({
    required String source,
    required bool hasPhoto,
    required String photoSource,
  }) {}

  @override
  void shareCardFailed({required String source, required String stage, required String errorType}) {}

  @override
  void installPromptShown(InstallPromptVariant variant) {}

  @override
  void installPromptAccepted(InstallPromptVariant variant) {}

  @override
  void installPromptDismissed(InstallPromptVariant variant) {}

  @override
  void appInstalled(InstallPromptVariant variant) {}

  @override
  void appLaunched({required String displayMode}) {}

  @override
  void tourEvent(String event, {int? step, bool replay = false}) {}

  @override
  void guideEvent(String event, {required String guide, bool replay = false}) {}

  @override
  void showMeTapped(String featureId, {String? source}) {}

  @override
  void assistantExampleTapped(String example) {}

  @override
  void whatsNewOpened({
    required int releaseCount,
    required int highestRelease,
    required String source,
  }) {}

  @override
  void reset() {}
}

bool analyticsEnabledForBuild({
  required bool isRelease,
  required String clientKey,
}) =>
    isRelease && clientKey.trim().isNotEmpty;

AnalyticsClient createAnalyticsClient({
  required bool isRelease,
  required String clientKey,
  required bool isWeb,
}) {
  if (!analyticsEnabledForBuild(isRelease: isRelease, clientKey: clientKey)) {
    return const NoOpAnalyticsClient();
  }
  return PostHogAnalyticsClient(
    clientKey.trim(),
    isWeb: isWeb,
    commonDimensions: analyticsCommonDimensions(isRelease: isRelease),
  );
}

class PostHogAnalyticsClient implements AnalyticsClient {
  PostHogAnalyticsClient(
    String clientKey, {
    required bool isWeb,
    required Map<String, String> commonDimensions,
  })  : _isWeb = isWeb,
        _commonDimensions = commonDimensions,
        _ready = _initialize(
          clientKey,
          isWeb: isWeb,
          commonDimensions: commonDimensions,
        ).then(
          (_) => true,
          onError: (Object _) => false,
        );

  final bool _isWeb;
  final Map<String, String> _commonDimensions;
  final Future<bool> _ready;
  Future<void> _permissionChange = Future<void>.value();
  bool _accountEnabled = true;
  final Set<String> _discardedWorkoutIds = <String>{};

  static Future<void> _initialize(
    String clientKey, {
    required bool isWeb,
    required Map<String, String> commonDimensions,
  }) async {
    if (isWeb) {
      await initializePostHogWeb(clientKey, commonDimensions)
          .timeout(const Duration(seconds: 8));
      return;
    }
    final PostHogConfig config = PostHogConfig(clientKey)
      ..host = postHogEuHost
      ..captureApplicationLifecycleEvents = false
      ..preloadFeatureFlags = false
      ..sendFeatureFlagEvents = false
      ..rageClickConfig.enabled = false
      ..sessionReplay = false
      ..surveys = false
      ..capturePushNotificationSubscriptions = false
      ..capturePushNotificationOpened = false
      ..errorTrackingConfig.captureFlutterErrors = false
      ..errorTrackingConfig.captureSilentFlutterErrors = false
      ..errorTrackingConfig.capturePlatformDispatcherErrors = false
      ..errorTrackingConfig.captureNativeExceptions = false
      ..errorTrackingConfig.captureNativeCrashes = false
      ..errorTrackingConfig.captureIsolateErrors = false;
    await Posthog().setup(config);
    for (final MapEntry<String, String> property in commonDimensions.entries) {
      await Posthog().register(property.key, property.value);
    }
    await Posthog().register('\$geoip_disable', true);
  }

  Future<void> _run(Future<void> Function() action) async {
    try {
      if (!await _ready) return;
      await _permissionChange;
      if (!_accountEnabled) return;
      await action();
    } on Object {
      // Analytics failures must not interrupt MAYOS account or onboarding work.
    }
  }

  @override
  void setEnabled(bool enabled) {
    _accountEnabled = enabled;
    _permissionChange = _permissionChange.then((_) async {
      if (!await _ready) return;
      if (enabled) {
        await Posthog().enable();
      } else {
        await Posthog().disable();
      }
    }).catchError((Object _) {
      // The local gate remains authoritative if the SDK call fails.
    });
  }

  Future<void> _identify(String accountId, String role) async {
    for (final MapEntry<String, String> property in _commonDimensions.entries) {
      await Posthog().register(property.key, property.value);
    }
    await Posthog().register('role', role);
    await Posthog().identify(userId: accountId);
  }

  @override
  void identify(String accountId, {required String role}) {
    _currentRole = role;
    unawaited(
      _run(
        () => _isWeb
            ? identifyPostHogWeb(accountId, role, _commonDimensions)
            : _identify(accountId, role),
      ),
    );
  }

  @override
  void onboardingStepViewed(String step) {
    if (!onboardingAnalyticsSteps.contains(step)) return;
    _captureOnboardingEvent('onboarding_step_viewed', <String, Object>{'step': step});
  }

  @override
  void onboardingStepCompleted(String step, {required int secondsOnStep}) {
    if (!onboardingAnalyticsSteps.contains(step)) return;
    _captureOnboardingEvent('onboarding_step_completed', <String, Object>{
      'step': step,
      'seconds_on_step': secondsOnStep.clamp(0, onboardingSecondsCap),
    });
  }

  @override
  void onboardingStepError(String step, {required String errorKind}) {
    if (!onboardingAnalyticsSteps.contains(step)) return;
    if (!onboardingStepErrorKinds.contains(errorKind)) return;
    _captureOnboardingEvent('onboarding_step_error', <String, Object>{
      'step': step,
      'error_kind': errorKind,
    });
  }

  @override
  void programWaitStarted() =>
      _captureOnboardingEvent('program_wait_started', const <String, Object>{});

  @override
  void programWaitEnded({required String outcome, required int waitSeconds}) {
    if (!programWaitOutcomes.contains(outcome)) return;
    _captureOnboardingEvent('program_wait_ended', <String, Object>{
      'wait_outcome': outcome,
      'wait_seconds': waitSeconds.clamp(0, onboardingSecondsCap),
    });
  }

  /// Onboarding events need a known role, like the step views (#92).
  void _captureOnboardingEvent(String event, Map<String, Object> extra) {
    final String? role = _currentRole;
    if (role == null) return;
    final Map<String, Object> properties = <String, Object>{
      ..._commonDimensions,
      'role': role,
      ...extra,
    };
    unawaited(
      _run(
        () => _isWeb
            ? capturePostHogWeb(event, properties)
            : Posthog().capture(eventName: event, properties: properties),
      ),
    );
  }

  @override
  void workoutStarted() => _captureWorkoutEvent('workout_started');

  @override
  void workoutDraftDiscarded({required String workoutId}) {
    if (!_discardedWorkoutIds.add(workoutId)) return;
    _captureWorkoutEvent('workout_draft_discarded');
  }

  @override
  void notificationsCardShown({required String state}) {
    if (!notificationsCardStates.contains(state)) return;
    _captureOnboardingEvent('notifications_card_shown', <String, Object>{
      'state': state,
    });
  }

  @override
  void notificationsCardTurnedOn() =>
      _captureWorkoutEvent('notifications_card_turned_on');

  @override
  void notificationsCardNotNow() =>
      _captureWorkoutEvent('notifications_card_not_now');

  @override
  void productEmailCardShown() =>
      _captureWorkoutEvent('product_email_card_shown');

  @override
  void productEmailCardAnswered({required String answer}) {
    if (!productEmailCardAnswers.contains(answer)) return;
    _captureOnboardingEvent('product_email_card_answered', <String, Object>{
      'answer': answer,
    });
  }

  @override
  void shareCardShared({
    required String source,
    required bool hasPhoto,
    required String photoSource,
  }) => _captureEvent('share_card_shared', <String, Object>{
        'source': source,
        'has_photo': hasPhoto,
        'photo_source': photoSource,
      });

  @override
  void shareCardFailed({required String source, required String stage, required String errorType}) =>
      _captureEvent('share_card_failed', <String, Object>{
        'source': source,
        'stage': stage,
        'error_type': errorType,
      });

  void _captureWorkoutEvent(String event) {
    final String? role = _currentRole;
    if (role == null) return;
    final Map<String, Object> properties = <String, Object>{
      ..._commonDimensions,
      'role': role,
    };
    unawaited(
      _run(
        () => _isWeb
            ? capturePostHogWeb(event, properties)
            : Posthog().capture(eventName: event, properties: properties),
      ),
    );
  }

  @override
  void installPromptShown(InstallPromptVariant variant) =>
      _captureInstallEvent('install_prompt_shown', variant);

  @override
  void installPromptAccepted(InstallPromptVariant variant) =>
      _captureInstallEvent('install_prompt_accepted', variant);

  @override
  void installPromptDismissed(InstallPromptVariant variant) =>
      _captureInstallEvent('install_prompt_dismissed', variant);

  @override
  void appInstalled(InstallPromptVariant variant) =>
      _captureInstallEvent('app_installed', variant);

  void _captureInstallEvent(String event, InstallPromptVariant variant) {
    _captureEvent(event, <String, Object>{'variant': variant.wireValue});
  }

  @override
  void appLaunched({required String displayMode}) {
    if (displayMode != 'browser' && displayMode != 'standalone') return;
    _captureEvent('app_launched', <String, Object>{'display_mode': displayMode});
  }

  @override
  void tourEvent(String event, {int? step, bool replay = false}) => _captureEvent(
        event,
        <String, Object>{if (step != null) 'step': step, if (replay) 'replay': true},
      );

  @override
  void guideEvent(String event, {required String guide, bool replay = false}) =>
      _captureEvent(event, <String, Object>{'guide': guide, 'replay': replay});

  @override
  void showMeTapped(String featureId, {String? source}) => _captureEvent(
        'show_me_tapped',
        <String, Object>{'feature_id': featureId, if (source != null) 'source': source},
      );

  @override
  void assistantExampleTapped(String example) => _captureEvent(
        'assistant_example_tapped',
        <String, Object>{'example': example},
      );

  @override
  void whatsNewOpened({
    required int releaseCount,
    required int highestRelease,
    required String source,
  }) => _captureEvent(
        'whats_new_opened',
        <String, Object>{
          'release_count': releaseCount,
          'highest_release': highestRelease,
          'source': source,
        },
      );

  void _captureEvent(String event, Map<String, Object> properties) {
    final Map<String, Object> allProperties = <String, Object>{
      ..._commonDimensions,
      ...properties,
      if (_currentRole != null) 'role': _currentRole!,
    };
    unawaited(_run(() => _isWeb
        ? capturePostHogWeb(event, allProperties)
        : Posthog().capture(eventName: event, properties: allProperties)));
  }

  @override
  void reset() {
    _currentRole = null;
    _permissionChange = _permissionChange.then((_) async {
      if (!await _ready) return;
      await (_isWeb ? resetPostHogWeb() : Posthog().reset());
    }).catchError((Object _) {
      // Reset is best effort and must not affect sign-out.
    });
  }

  String? _currentRole;
}
