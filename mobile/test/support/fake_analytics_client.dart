import 'package:mayos_mobile/src/core/analytics_client.dart';
import 'package:mayos_mobile/src/core/install_prompt_store.dart';

class FakeAnalyticsClient implements AnalyticsClient {
  final List<String> identifiedAccountIds = <String>[];
  final List<String> identifiedRoles = <String>[];
  final List<String> resetAccountIds = <String>[];
  final List<Map<String, Object>> events = <Map<String, Object>>[];
  final List<bool> enabledChanges = <bool>[];
  final Set<String> _discardedWorkoutIds = <String>{};

  String? _currentAccountId;
  bool enabled = true;

  @override
  void setEnabled(bool value) {
    enabled = value;
    enabledChanges.add(value);
  }

  @override
  void identify(String accountId, {required String role}) {
    _currentAccountId = accountId;
    identifiedAccountIds.add(accountId);
    identifiedRoles.add(role);
  }

  @override
  void onboardingStepViewed(String step) {
    if (!onboardingAnalyticsSteps.contains(step)) return;
    events.add(<String, Object>{
      'event': 'onboarding_step_viewed',
      'properties': <String, Object>{'step': step},
    });
  }

  @override
  void onboardingStepCompleted(String step, {required int secondsOnStep}) {
    if (!enabled) return;
    if (!onboardingAnalyticsSteps.contains(step)) return;
    events.add(<String, Object>{
      'event': 'onboarding_step_completed',
      'properties': <String, Object>{'step': step, 'seconds_on_step': secondsOnStep},
    });
  }

  @override
  void onboardingStepError(String step, {required String errorKind}) {
    if (!enabled) return;
    if (!onboardingAnalyticsSteps.contains(step)) return;
    events.add(<String, Object>{
      'event': 'onboarding_step_error',
      'properties': <String, Object>{'step': step, 'error_kind': errorKind},
    });
  }

  @override
  void programWaitStarted() {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'program_wait_started',
      'properties': <String, Object>{},
    });
  }

  @override
  void programWaitEnded({required String outcome, required int waitSeconds}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'program_wait_ended',
      'properties': <String, Object>{'wait_outcome': outcome, 'wait_seconds': waitSeconds},
    });
  }

  @override
  void workoutStarted() => _recordWorkoutEvent('workout_started');

  @override
  void workoutDraftDiscarded({required String workoutId}) {
    if (!_discardedWorkoutIds.add(workoutId)) return;
    _recordWorkoutEvent('workout_draft_discarded');
  }

  @override
  void notificationsCardShown({required String state}) {
    if (!enabled) return;
    if (!notificationsCardStates.contains(state)) return;
    events.add(<String, Object>{
      'event': 'notifications_card_shown',
      'properties': <String, Object>{'state': state},
    });
  }

  @override
  void notificationsCardTurnedOn() {
    if (!enabled) return;
    _recordWorkoutEvent('notifications_card_turned_on');
  }

  @override
  void notificationsCardNotNow() {
    if (!enabled) return;
    _recordWorkoutEvent('notifications_card_not_now');
  }

  @override
  void productEmailCardShown() {
    if (!enabled) return;
    _recordWorkoutEvent('product_email_card_shown');
  }

  @override
  void productEmailCardAnswered({required String answer}) {
    if (!enabled) return;
    if (!productEmailCardAnswers.contains(answer)) return;
    events.add(<String, Object>{
      'event': 'product_email_card_answered',
      'properties': <String, Object>{'answer': answer},
    });
  }

  @override
  void shareCardShared({required String source, required bool hasPhoto, required String photoSource}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'share_card_shared',
      'properties': <String, Object>{
        'source': source,
        'has_photo': hasPhoto,
        'photo_source': photoSource,
      },
    });
  }

  @override
  void shareCardFailed({required String source, required String stage, required String errorType}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'share_card_failed',
        'properties': <String, Object>{'source': source, 'stage': stage, 'error_type': errorType},
    });
  }

  @override
  void installPromptShown(InstallPromptVariant variant) {
    _recordInstallEvent('install_prompt_shown', variant);
  }

  @override
  void installPromptAccepted(InstallPromptVariant variant) {
    _recordInstallEvent('install_prompt_accepted', variant);
  }

  @override
  void installPromptDismissed(InstallPromptVariant variant) {
    _recordInstallEvent('install_prompt_dismissed', variant);
  }

  @override
  void appInstalled(InstallPromptVariant variant) {
    _recordInstallEvent('app_installed', variant);
  }

  void _recordInstallEvent(String event, InstallPromptVariant variant) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': event,
      'properties': <String, Object>{'variant': variant.wireValue},
    });
  }

  @override
  void appLaunched({required String displayMode}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'app_launched',
      'properties': <String, Object>{'display_mode': displayMode},
    });
  }

  @override
  void guideEvent(String event, {required String guide, bool replay = false}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': event,
      'properties': <String, Object>{'guide': guide, 'replay': replay},
    });
  }

  @override
  void tourEvent(String event, {int? step, bool replay = false}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': event,
      'properties': <String, Object>{if (step != null) 'step': step, if (replay) 'replay': true},
    });
  }

  @override
  void showMeTapped(String featureId, {String? source}) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'show_me_tapped',
      'properties': <String, Object>{'feature_id': featureId, if (source != null) 'source': source},
    });
  }

  @override
  void assistantExampleTapped(String example) {
    if (!enabled) return;
    events.add(<String, Object>{
      'event': 'assistant_example_tapped',
      'properties': <String, Object>{'example': example},
    });
  }

  @override
  void whatsNewOpened({required int releaseCount, required int highestRelease, required String source}) {
    if (!enabled) return;
    events.add(<String, Object>{'event': 'whats_new_opened', 'properties': <String, Object>{'release_count': releaseCount, 'highest_release': highestRelease, 'source': source}});
  }

  void _recordWorkoutEvent(String event) {
    events.add(<String, Object>{
      'event': event,
      'properties': <String, Object>{},
    });
  }

  @override
  void reset() {
    if (_currentAccountId != null) resetAccountIds.add(_currentAccountId!);
    _currentAccountId = null;
  }
}
