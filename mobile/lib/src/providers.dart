import 'dart:async';

import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, kIsWeb, kReleaseMode, TargetPlatform;
import 'package:flutter/material.dart'
    show GlobalKey, ScaffoldMessengerState, SnackBar, Text, ThemeMode;
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'core/account_data_eraser.dart';
import 'core/acquisition_source.dart';
import 'core/active_program.dart';
import 'core/active_workout.dart';
import 'core/android_push.dart';
import 'core/analytics_client.dart';
import 'core/api_client.dart';
import 'core/app_update_required.dart';
import 'core/app_mode.dart';
import 'core/baseline_service.dart';
import 'core/baselines.dart';
import 'core/browser_key_value_store.dart';
import 'core/chat_storage.dart';
import 'core/client_dimensions.dart';
import 'core/config.dart';
import 'core/connection_failures.dart';
import 'core/display_language/controller.dart';
import 'core/display_language/store.dart';
import 'core/festive_look.dart';
import 'core/models.dart';
import 'core/saved_player_data.dart';
import 'core/saved_player_reads.dart';
import 'core/personal_records.dart';
import 'core/recovery_email_reminder_store.dart';
import 'core/rest_alert_permission_access.dart';
import 'core/local_reminders.dart';
import 'core/rest_alerts.dart';
import 'core/rest_alert_permission_prompt_store.dart';
import 'core/rest_length.dart';
import 'core/shared_program_text.dart';
import 'core/theme/theme_mode_controller.dart';
import 'core/theme/theme_mode_store.dart';
import 'core/training_status_controller.dart';
import 'core/token_store.dart';
import 'core/web_active_workout_store.dart';
import 'core/workout_start_notice_store.dart';
import 'core/workout_storage.dart';
import 'features/coach/coach_assistant_state.dart';
import 'features/player/auth/auth_controller.dart';
import 'features/player/auth/apple_auth_gateway.dart';
import 'features/player/auth/auth_repository.dart';
import 'features/player/auth/google_auth_gateway.dart';
import 'features/player/workout/active_workout_controller.dart';
import 'features/player/workout/draft_sync_service.dart';
import 'features/player/workout/web_workout_committer.dart';

/// A question waiting to be typed into the chat composer, set by a screen
/// that opens the chat for the Player (#1048). The chat takes it once, only
/// into an empty composer, and never sends it.
final StateProvider<String?> chatComposerPrefillProvider =
    StateProvider<String?>((ref) => null);

/// True while the Player assistant is receiving a streamed reply.
final StateProvider<bool> playerChatStreamingProvider =
    StateProvider<bool>((ref) => false);

final Provider<TokenStore> tokenStoreProvider = Provider<TokenStore>(
  (ref) => SecureTokenStore(),
);

final Provider<ConnectionFailureStore> connectionFailureStoreProvider =
    Provider<ConnectionFailureStore>(
  (ref) => SecureConnectionFailureStore(),
);

final Provider<SavedPlayerDataStore> savedPlayerDataStoreProvider =
    Provider<SavedPlayerDataStore>((ref) {
  final SavedPlayerDataStore store = SavedPlayerDataStore(
    browser: kIsWeb ? ref.watch(browserKeyValueStoreProvider) : null,
  );
  ref.onDispose(store.dispose);
  return store;
});

final Provider<SharedProgramTextSource> sharedProgramTextSourceProvider =
    Provider<SharedProgramTextSource>((ref) => kIsWeb ||
            defaultTargetPlatform != TargetPlatform.android
        ? NoopSharedProgramTextSource()
        : AndroidSharedProgramTextSource());

final Provider<SharedProgramTextStore> sharedProgramTextStoreProvider =
    Provider<SharedProgramTextStore>((ref) {
  final SharedProgramTextStore store = SharedProgramTextStore();
  ref.onDispose(store.dispose);
  return store;
});

/// Device-level appearance persistence (System/Light/Dark).
final Provider<ThemeModeStore> themeModeStoreProvider =
    Provider<ThemeModeStore>((ref) => SecureThemeModeStore());

final StateNotifierProvider<ThemeModeController, ThemeMode>
    themeModeControllerProvider =
    StateNotifierProvider<ThemeModeController, ThemeMode>((ref) {
  return ThemeModeController(ref.watch(themeModeStoreProvider));
});

final Provider<UnauthorizedEvents> unauthorizedEventsProvider =
    Provider<UnauthorizedEvents>((ref) {
  final UnauthorizedEvents events = UnauthorizedEvents();
  ref.onDispose(events.dispose);
  return events;
});

/// Signals an `account_deleted` 401 so the app erases the account's protected
/// local data instead of offering the logout keep/discard prompt (ADR 039).
final Provider<AccountDeletedEvents> accountDeletedEventsProvider =
    Provider<AccountDeletedEvents>((ref) {
  final AccountDeletedEvents events = AccountDeletedEvents();
  ref.onDispose(events.dispose);
  return events;
});

final Provider<ApiClient> apiClientProvider = Provider<ApiClient>((ref) {
  final TokenStore tokens = ref.watch(tokenStoreProvider);
  final ApiClient client = ApiClient(
    tokens: tokens,
    baseUrl: apiBaseUrl,
    displayLanguageLoader: () => ref.read(displayLanguageProvider),
    connectionFailureOptions: ConnectionFailureOptions(
      store: ref.watch(connectionFailureStoreProvider),
    ),
  );
  ref.onDispose(client.dispose);
  final SavedPlayerDataStore savedData = ref.watch(savedPlayerDataStoreProvider);
  client.dio.interceptors.add(SavedPlayerReads(tokens, savedData));
  client.isShowingSavedData = () => savedData.offline;
  final UnauthorizedEvents unauthorized =
      ref.watch(unauthorizedEventsProvider);
  final AccountDeletedEvents accountDeleted =
      ref.watch(accountDeletedEventsProvider);
  client.onUnauthorized = unauthorized.signal;
  client.waitForUnauthorizedHandling =
      unauthorized.waitForCleanup;
  client.onAccountDeleted = accountDeleted.signal;
  client.waitForAccountDeletedHandling =
      accountDeleted.waitForCleanup;
  client.onAppUpdateRequired = (AppVersionPolicy policy) {
    ref
        .read(appUpdateRequiredProvider.notifier)
        .requireUpdate(policy);
  };
  return client;
});

/// Null on web and non-Android platforms, where no Android build policy applies.
final Provider<int?> androidBuildNumberProvider = Provider<int?>(
  (ref) => clientAndroidBuildNumber,
);

final StateNotifierProvider<AppUpdateRequiredController, AppVersionPolicy?>
    appUpdateRequiredProvider =
    StateNotifierProvider<AppUpdateRequiredController, AppVersionPolicy?>(
  (ref) => AppUpdateRequiredController(
    api: ref.read(apiClientProvider),
    androidBuildNumber: () => ref.read(androidBuildNumberProvider),
    onPolicy: (AppVersionPolicy policy) {
      ref.read(festiveLookProvider.notifier).setAllowed(policy.festiveLook);
      unawaited(ref.read(appUpdateAvailableProvider.notifier).consider(policy));
    },
  ),
);

final Provider<UpdateBannerStore> updateBannerStoreProvider =
    Provider<UpdateBannerStore>((ref) => SecureUpdateBannerStore());

final Provider<RecoveryEmailReminderStore> recoveryEmailReminderStoreProvider =
    Provider<RecoveryEmailReminderStore>(
  (ref) => SecureRecoveryEmailReminderStore(),
);

/// The Home "update available" banner (#1020); null hides it.
final StateNotifierProvider<AppUpdateAvailableController, AppVersionPolicy?>
    appUpdateAvailableProvider =
    StateNotifierProvider<AppUpdateAvailableController, AppVersionPolicy?>(
  (ref) => AppUpdateAvailableController(
    androidBuildNumber: () => ref.read(androidBuildNumberProvider),
    store: ref.read(updateBannerStoreProvider),
  ),
);

final Provider<AnalyticsClient> analyticsClientProvider =
    Provider<AnalyticsClient>(
  (ref) => createAnalyticsClient(
    isRelease: kReleaseMode,
    clientKey: configuredPostHogClientKey,
    isWeb: kIsWeb,
  ),
);

final Provider<AcquisitionSource> acquisitionSourceProvider =
    Provider<AcquisitionSource>((ref) => createAcquisitionSource());

final Provider<FirstTouchCapture> firstTouchCaptureProvider =
    Provider<FirstTouchCapture>(
  (ref) => FirstTouchCapture(ref.watch(acquisitionSourceProvider)),
);

final recoveryEmailDetailsProvider =
    FutureProvider.autoDispose<RecoveryEmailDetails>(
  (ref) => ref.watch(apiClientProvider).recoveryEmailDetails(),
);

final Provider<AuthRepository> authRepositoryProvider =
    Provider<AuthRepository>(
  (ref) => AuthRepository(
    api: ref.watch(apiClientProvider),
    tokens: ref.watch(tokenStoreProvider),
    chatCache: ref.watch(chatCacheStoreProvider),
    savedData: ref.watch(savedPlayerDataStoreProvider),
    displayLanguageStore: ref.watch(displayLanguageStoreProvider),
    readFirstTouch: () => ref.read(firstTouchCaptureProvider).capture(),
    clearFirstTouch: () =>
        ref.read(firstTouchCaptureProvider).clearAfterRegistration(),
    // Read at sign-out time, so the providers never depend on each other.
    detachNativePush: () => ref.read(androidPushRegistrationProvider).detach(),
    eraser: AccountDataEraser(
      drafts: ref.watch(draftStoreProvider),
      workoutCache: ref.watch(workoutCacheStoreProvider),
      chatCache: ref.watch(chatCacheStoreProvider),
      baselines: ref.watch(baselineCacheStoreProvider),
      activeWorkout: ref.watch(activeWorkoutStoreProvider),
      workoutStartNotice: ref.watch(workoutStartNoticeStoreProvider),
      connectionFailures: ref.watch(connectionFailureStoreProvider),
      recoveryEmailReminder: ref.watch(recoveryEmailReminderStoreProvider),
    ),
  ),
);

final StateNotifierProvider<AuthController, AuthState> authControllerProvider =
    StateNotifierProvider<AuthController, AuthState>((ref) {
  final AuthController controller = AuthController(
    ref.watch(authRepositoryProvider),
    ref.watch(unauthorizedEventsProvider),
    ref.watch(accountDeletedEventsProvider),
    ref.watch(googleAuthGatewayProvider),
    apple: ref.watch(appleAuthGatewayProvider),
  );
  final SavedPlayerDataStore saved = ref.watch(savedPlayerDataStoreProvider);
  void onSavedData() {
    if (saved.offline) controller.useSavedData();
  }
  saved.addListener(onSavedData);
  ref.onDispose(() => saved.removeListener(onSavedData));
  return controller;
});

/// The one seam to the Google SDK (#115): tests replace it with a fake, and
/// the web half (#127) plugs in behind the same interface.
final Provider<GoogleAuthGateway> googleAuthGatewayProvider =
    Provider<GoogleAuthGateway>((ref) => GoogleSdkAuthGateway());

/// Sign in with Apple (#919); offered on iOS only.
final Provider<AppleAuthGateway> appleAuthGatewayProvider =
    Provider<AppleAuthGateway>((ref) => const NativeAppleAuthGateway());

/// Device-level persistence of the last Player mode / Coach mode per account
/// (issue #119).
final Provider<AppModeStore> appModeStoreProvider = Provider<AppModeStore>(
  (ref) => SecureAppModeStore(),
);

/// The effective mode for the signed-in account, resolved from the stored
/// choice and the live coach capability. Not `ready` until the account's
/// stored choice has been read, so the app never flashes the wrong shell.
final StateNotifierProvider<AppModeController, AppModeState>
    appModeControllerProvider =
    StateNotifierProvider<AppModeController, AppModeState>((ref) {
  final AppModeController controller = AppModeController(
    ref.watch(appModeStoreProvider),
  );
  ref.listen<AuthState>(authControllerProvider, (
    AuthState? previous,
    AuthState next,
  ) {
    final Account? account = next.session?.account;
    controller.syncAccount(
      accountId: account?.accountId,
      isCoach: account?.isCoach ?? false,
    );
  }, fireImmediately: true);
  return controller;
});

/// The coach assistant's in-memory transcript for ONE selected player (#45).
///
/// It is never written to secure storage, caches, shared preferences, or logs,
/// so nothing survives app close. The auth listener below clears it on logout,
/// session teardown, loss of the coach capability, and loss of the feature flag
/// (a resumed app re-reads `GET /auth/me`); `CoachAssistantController` clears it
/// on player switch and on a revoked/ended assignment; `MayosApp` clears it on
/// `AppLifecycleState.detached`.
final StateNotifierProvider<CoachAssistantController, CoachAssistantTranscript?>
    coachAssistantControllerProvider =
    StateNotifierProvider<CoachAssistantController, CoachAssistantTranscript?>((
  ref,
) {
  final CoachAssistantController controller = CoachAssistantController();
  ref.listen<AuthState>(authControllerProvider, (
    AuthState? previous,
    AuthState next,
  ) {
    final Account? account = next.session?.account;
    // A signed-out session, a lost coach capability, or a switched-off feature
    // all end the assistant's context (issue #45).
    if (!next.isAuthenticated ||
        account == null ||
        !account.isCoach ||
        !account.coachAiEnabled) {
      controller.clear();
    }
  });
  ref.listen<AppModeState>(appModeControllerProvider, (
    AppModeState? previous,
    AppModeState next,
  ) {
    if (previous != null && previous.mode != next.mode) controller.clear();
  });
  return controller;
});

/// The Coach roster assistant's in-memory, de-identified conversation.
/// Assignment mappings are retained only beside replies for rendering names
/// and links; the server never stores them with the transcript.
final StateNotifierProvider<CoachRosterAssistantController,
        CoachRosterAssistantTranscript> coachRosterAssistantControllerProvider =
    StateNotifierProvider<CoachRosterAssistantController,
        CoachRosterAssistantTranscript>((ref) {
  final CoachRosterAssistantController controller =
      CoachRosterAssistantController();
  ref.listen<AuthState>(authControllerProvider, (
    AuthState? previous,
    AuthState next,
  ) {
    final Account? account = next.session?.account;
    if (!next.isAuthenticated ||
        account == null ||
        !account.isCoach ||
        !account.coachRosterAiEnabled) {
      controller.clear();
    }
  });
  ref.listen<AppModeState>(appModeControllerProvider, (
    AppModeState? previous,
    AppModeState next,
  ) {
    if (previous != null && previous.mode != next.mode) controller.clear();
  });
  return controller;
});

/// Whether this client captures protected offline workout drafts (ADR 020).
///
/// Offline Workout drafts remain Android-only (ADR 022). On web the Active
/// workout, first-start notice and saved Player reads (ADR 112) persist in
/// browser storage; this flag continues to control only the draft-era stores.
final Provider<bool> offlineWorkoutDraftsEnabledProvider = Provider<bool>(
  (ref) => !kIsWeb,
);

/// The web Active workout commits directly instead of becoming a Workout
/// draft. Injectable so tests can exercise the web flow on a native host.
final Provider<bool> webDirectWorkoutCommitEnabledProvider = Provider<bool>(
  (ref) => !ref.watch(offlineWorkoutDraftsEnabledProvider),
);

final Provider<BrowserKeyValueStore> browserKeyValueStoreProvider =
    Provider<BrowserKeyValueStore>((ref) => createBrowserKeyValueStore());

/// The wall clock **Workout time** reads: the top bar's label and the
/// workout summary's duration snapshot (#159). Injectable so a test can tick
/// it and pin the snapshot without waiting on the real clock.
final Provider<DateTime Function()> clockProvider =
    Provider<DateTime Function()>((ref) => DateTime.now);

/// Flutter lifecycle changes reflect browser tab visibility on web. Injectable
/// so widget tests can exercise that path on the native test host.
final Provider<bool> webPageVisibilityEnabledProvider = Provider<bool>(
  (ref) => kIsWeb,
);

/// The workout summary the logger is showing (#159): Finish takes the
/// snapshot, Back drops it. While it is set the top bar freezes Workout time
/// at the snapshot's duration, so no live clock ticks next to the summary's
/// frozen "Duration"; dropping it resumes the live tick.
final StateProvider<WorkoutSummary?> loggerSummaryProvider =
    StateProvider<WorkoutSummary?>((ref) => null);

/// Protected, account-separated storage for offline workout drafts.
final Provider<DraftStore> draftStoreProvider = Provider<DraftStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureDraftStore()
      : InMemoryDraftStore(),
);

/// Protected cache of the active program and its prescription for offline logging.
final Provider<WorkoutCacheStore> workoutCacheStoreProvider =
    Provider<WorkoutCacheStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureWorkoutCacheStore()
      : InMemoryWorkoutCacheStore(),
);

/// A rank a workout commit reached, waiting for its celebration on Home
/// (#796). Set from the commit response's `xp.rank_up`, cleared when shown.
final StateProvider<PlayerRank?> pendingRankUpProvider =
    StateProvider<PlayerRank?>((ref) => null);

/// Accepts one committed workout's response: the training status cache, a
/// rank-up for the celebration (#796), and a Nutrition reload (#739). Both
/// save paths use it: the web direct commit and a draft synced later.
Future<void> acceptWorkoutCommit(
  Ref ref,
  String accountId,
  Map<String, dynamic> response,
) async {
  final PlayerRank? rankUp = WorkoutXp.tryParse(response['xp'])?.rankUp;
  if (rankUp != null) {
    ref.read(pendingRankUpProvider.notifier).state = rankUp;
  }
  // Nutrition stays alive behind the logger: reload it, so today's cardio
  // calories and target are there when the Player opens it (#739).
  ref.read(playerNutritionRevisionProvider.notifier).state++;
  await ref.read(trainingStatusProvider.notifier).acceptCommit(accountId, response);
  // Today is trained: the refreshed plan drops today's reminder (#840).
  unawaited(ref.read(localReminderSyncProvider).sync());
}

/// Last-known server training status, loaded at app start and persisted with
/// the Android workout cache for the Finish summary (#220).
final StateNotifierProvider<TrainingStatusController, TrainingStatus?>
    trainingStatusProvider =
    StateNotifierProvider<TrainingStatusController, TrainingStatus?>((ref) {
  final TrainingStatusController controller = TrainingStatusController(
    api: ref.watch(apiClientProvider),
    cache: ref.watch(workoutCacheStoreProvider),
  );
  ref.listen<AuthState>(
    authControllerProvider,
    (AuthState? previous, AuthState next) {
      controller.syncAccount(
        next.isAuthenticated ? next.session?.account.accountId : null,
      );
    },
    fireImmediately: true,
  );
  return controller;
});

final FutureProvider<List<CheckpointReviewListItem>> checkpointReviewsProvider =
    FutureProvider<List<CheckpointReviewListItem>>(
  (ref) => ref.watch(apiClientProvider).checkpointReviews(),
);

/// Protected, account-separated disclosure acceptance and chat-history cache
/// for read-only offline viewing (#37, ADR 016/036).
final Provider<ChatCacheStore> chatCacheStoreProvider =
    Provider<ChatCacheStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureChatCacheStore()
      : InMemoryChatCacheStore(),
);

final Provider<WebActiveWorkoutStore> webActiveWorkoutStoreProvider =
    Provider<WebActiveWorkoutStore>(
  (ref) => WebActiveWorkoutStore(
    storage: ref.watch(browserKeyValueStoreProvider),
  ),
);

final Provider<WorkoutStartNoticeStore> workoutStartNoticeStoreProvider =
    Provider<WorkoutStartNoticeStore>(
  (ref) => ref.watch(webDirectWorkoutCommitEnabledProvider)
      ? ref.watch(webActiveWorkoutStoreProvider)
      : InMemoryWorkoutStartNoticeStore(),
);

/// Runs [reset] whenever the signed-in account changes or the session ends.
///
/// The listener sits on the auth state itself, so the reset lands with the
/// same synchronous notification that changes the session and no rebuilt shell
/// can read the previous account's value (#119).
void _resetOnAccountChange(Ref ref, void Function() reset) {
  String? account = ref.read(authControllerProvider).session?.account.accountId;
  ref.listen<AuthState>(authControllerProvider, (_, AuthState next) {
    final String? nextAccount = next.session?.account.accountId;
    if (nextAccount != account) {
      account = nextAccount;
      reset();
    }
  });
}

/// The selected bottom-navigation tab in the player shell. Home's no-program
/// state points at Program so the player can generate a program through the
/// existing Program-tab flow.
enum PlayerShellTab { home, program, nutrition, progress }

final StateProvider<int> playerShellTabProvider = StateProvider<int>(
  (ref) => PlayerShellTab.home.index,
);

/// The Checkpoint number of the Player's first unopened review, or null when
/// none waits. Home and Progress set it from the reviews they already load,
/// and opening that review clears it; the Progress tab shows a dot while it is
/// set (#789). It resets when the account changes, so one account's waiting
/// review never shows a dot for another (#794).
/// The last web push status read for this device, kept for the session so
/// opening Settings again does not fetch it again (#756). Push actions in
/// Settings refresh it; it resets when the account changes.
final StateProvider<({String deviceId, Map<String, dynamic> status})?>
    pushStatusCacheProvider =
    StateProvider<({String deviceId, Map<String, dynamic> status})?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// Schedules workout reminders as local notifications on Android (#840).
final Provider<LocalReminderScheduler> localReminderSchedulerProvider =
    Provider<LocalReminderScheduler>((ref) {
  return platformLocalReminderScheduler(
    channelName: () => ref.read(displayLanguageProvider).startsWith('ar')
        ? 'تذكيرات التدريب'
        : 'Workout reminders',
    channelDescription: () => ref.read(displayLanguageProvider).startsWith('ar')
        ? 'تذكيرات في أيام تدريبك'
        : 'Reminders on your training days',
  );
});

/// Refreshes this device's offline workout reminders from the server plan (#840).
///
/// Only a signed-in Player fetches a plan; signing out clears this device's
/// reminders so another account's never fire here.
/// Re-plans this device's reminders after a glass or a tick (#975); a no-op
/// where nothing is scheduled locally (web, tests).
void resyncLocalReminders(WidgetRef ref) {
  if (!ref.read(localReminderSchedulerProvider).isSupported) return;
  unawaited(ref.read(localReminderSyncProvider).sync());
}

final Provider<LocalReminderSync> localReminderSyncProvider =
    Provider<LocalReminderSync>((ref) {
  final LocalReminderSync sync = LocalReminderSync(
    scheduler: ref.watch(localReminderSchedulerProvider),
    fetchPlan: () => ref.read(apiClientProvider).localReminders(),
    canSync: () =>
        ref.read(authControllerProvider).session?.account.capabilities.player ==
        true,
  );
  // "+ Glass" and "Taken" on a reminder (#975): logged once a Player is signed
  // in (a tap can start the app before the session is restored).
  DailyReminderAction? waiting;
  bool signedIn() =>
      ref.read(authControllerProvider).session?.account.capabilities.player ==
      true;
  Future<void> handle(DailyReminderAction action) async {
    final ApiClient api = ref.read(apiClientProvider);
    try {
      if (action.action == DailyReminderAction.logWater) {
        await api.changeWaterGlasses(undo: false);
      } else if (action.action == DailyReminderAction.takeSupplement) {
        await api.setSupplementDose(
          action.payload['supplement_id'] as String,
          action.payload['date'] as String,
          (action.payload['dose'] as num).toInt(),
          taken: true,
        );
      } else if (action.action == DailyReminderAction.doneGroup) {
        // Everything due together (#983): every dose, and the glass if joined.
        for (final Object? item
            in action.payload['doses'] as List<Object?>? ?? const <Object?>[]) {
          if (item is! Map) continue;
          await api.setSupplementDose(
            item['supplement_id'] as String,
            action.payload['date'] as String,
            (item['dose'] as num).toInt(),
            taken: true,
          );
        }
        if (action.payload['water'] == true) {
          await api.changeWaterGlasses(undo: false);
        }
      }
      await sync.sync();
    } on Object {
      // The Player can still log it in the app.
    }
  }

  sync.scheduler.onAction = (DailyReminderAction action) {
    if (signedIn()) {
      unawaited(handle(action));
    } else {
      waiting = action;
    }
  };
  ref.listen<String?>(
    authControllerProvider.select(
      (AuthState state) => state.session?.account.accountId,
    ),
    (String? previous, String? next) {
      if (next == null) {
        waiting = null;
        unawaited(sync.clear());
      } else if (previous != next) {
        unawaited(sync.sync());
        final DailyReminderAction? pending = waiting;
        if (pending != null && signedIn()) {
          waiting = null;
          unawaited(handle(pending));
        }
      }
    },
  );
  return sync;
});

/// Firebase Messaging on Android, a no-op elsewhere (#749).
final Provider<PushMessagingGateway> pushMessagingGatewayProvider =
    Provider<PushMessagingGateway>((ref) {
  return platformPushMessagingGateway(
    channelName: () => ref.read(displayLanguageProvider).startsWith('ar')
        ? 'التنبيهات والتحديثات'
        : 'Alerts and updates',
    channelDescription: () => ref.read(displayLanguageProvider).startsWith('ar')
        ? 'تنبيهات التدريب وتحديثات المدرب'
        : 'Training alerts and Coach updates',
  );
});

final Provider<PushDeviceIdStore> pushDeviceIdStoreProvider =
    Provider<PushDeviceIdStore>((ref) => SecurePushDeviceIdStore());

/// Keeps this phone's push token registered for whoever is signed in (#749).
///
/// Sign-in registers when notifications are already allowed; sign-out is
/// handled before the session ends (`AuthRepository.detachPushDevice`).
final Provider<AndroidPushRegistration> androidPushRegistrationProvider =
    Provider<AndroidPushRegistration>((ref) {
  final AndroidPushRegistration registration = AndroidPushRegistration(
    gateway: ref.watch(pushMessagingGatewayProvider),
    api: ref.watch(apiClientProvider),
    deviceIds: ref.watch(pushDeviceIdStoreProvider),
    signedIn: () => ref.read(authControllerProvider).isAuthenticated,
  );
  ref.listen<String?>(
    authControllerProvider.select(
      (AuthState state) => state.isAuthenticated ? state.session?.account.accountId : null,
    ),
    (String? previous, String? next) {
      if (next != null && previous != next) unawaited(registration.sync());
    },
    fireImmediately: true,
  );
  return registration;
});

final StateProvider<int?> pendingCheckpointReviewProvider =
    StateProvider<int?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// Carries My coach's committed Assignment response to mounted Player tabs
/// without requiring a second API read.
class PlayerAssignmentUpdate {
  const PlayerAssignmentUpdate(this.assignment);

  final Assignment? assignment;
}

final StateProvider<PlayerAssignmentUpdate?> playerAssignmentUpdateProvider =
    StateProvider<PlayerAssignmentUpdate?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

class PlayerProgramUpdate {
  const PlayerProgramUpdate({
    required this.accountId,
    required this.program,
    required this.fromCache,
  });

  final String accountId;
  final TrainingProgram? program;
  final bool fromCache;
}

/// Tracks the latest active program loaded in Player mode across its tabs.
final StateProvider<PlayerProgramUpdate?> playerProgramUpdateProvider =
    StateProvider<PlayerProgramUpdate?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// The number of coach alerts still in the `new` state, published by the
/// Alerts tab so the shell's badge tracks acknowledge/resolve without a second
/// fetch. It resets whenever the account changes, so one account's badge count
/// is never shown for another (#119).
final StateProvider<int> coachNewAlertsCountProvider = StateProvider<int>((
  ref,
) {
  _resetOnAccountChange(ref, () => ref.controller.state = 0);
  return 0;
});

/// Bumped when chat saves a Nutrition plan rebuild (#861). The Player's
/// Nutrition tab stays alive in the shell, so it listens and reloads.
///
/// Only chat bumps it; the Nutrition tab never does, so a bump cannot loop.
/// Whether the plan holds a meal the Player changed for good (#1271); set each
/// time the planned meals load, and read before new meals are built.
final StateProvider<bool> hasOwnMealsProvider =
    StateProvider<bool>((ref) => false);

final StateProvider<int> playerNutritionRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

/// Bumped when the Player switches today between a training and a rest day
/// (#1369). Only today's targets follow; the week's cards do not reload.
final StateProvider<int> playerDayTypeRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

/// Bumped when the training schedule or a pause changes (#1196). Home and
/// the needs-attention card listen and reload without reloading on every
/// logged meal.
final StateProvider<int> trainingScheduleRevisionProvider =
    StateProvider<int>((ref) => 0);

/// Bumped when a body composition test is saved (#901), so Progress reloads.
final StateProvider<int> bodyCompositionRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

/// Bumped whenever a coaching action changes what a roster row shows
/// (acknowledge/resolve on either the player page or the Alerts tab, and a
/// saved check-in). The Roster tab listens and reloads in the background, so
/// the row's chips track the action without a restart (#120).
///
/// Only producers bump it; the Roster tab never does, so a bump cannot loop.
final StateProvider<int> coachRosterRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

class CoachLocationMemory {
  const CoachLocationMemory({required this.accountId, required this.location});

  final String accountId;
  final String location;
}

/// The latest Coach route for this signed-in account, kept in memory only.
final StateProvider<CoachLocationMemory?> coachLocationMemoryProvider =
    StateProvider<CoachLocationMemory?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// Shared in-memory roster data so URL selection can replace the right pane
/// without refetching or rebuilding the mounted list pane.
final StateProvider<List<CoachRosterEntry>?> coachRosterEntriesProvider =
    StateProvider<List<CoachRosterEntry>?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

final StateProvider<int?> coachRosterEntriesRevisionProvider =
    StateProvider<int?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// Bumped whenever a coach alert is acknowledged or resolved outside the
/// Alerts tab (the player page). The Alerts tab listens and refetches, which
/// also republishes [coachNewAlertsCountProvider] (#120).
///
/// Only the player page bumps it; the Alerts tab never does, so a bump cannot
/// loop.
final StateProvider<int> coachAlertsRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

/// Shared in-memory Alerts data across coach route transitions.
final StateProvider<List<CoachAlert>?> coachAlertsListProvider =
    StateProvider<List<CoachAlert>?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

final StateProvider<int?> coachAlertsListRevisionProvider =
    StateProvider<int?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// The number of the coach's pending program requests, published by the
/// Requests tab so the shell's badge tracks apply/decline without a second
/// fetch. It resets whenever the account changes, so one account's badge count
/// is never shown for another (#119/#121).
final StateProvider<int> coachPendingRequestsCountProvider = StateProvider<int>(
  (ref) {
    _resetOnAccountChange(ref, () => ref.controller.state = 0);
    return 0;
  },
);

/// Shared in-memory Requests tab data across URL selection changes.
final StateProvider<List<ProgramRequest>?> coachRequestsListProvider =
    StateProvider<List<ProgramRequest>?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

final StateProvider<int?> coachRequestsListRevisionProvider =
    StateProvider<int?>((ref) {
  _resetOnAccountChange(ref, () => ref.controller.state = null);
  return null;
});

/// Bumped whenever a program request is applied or declined outside the
/// Requests tab (the player page). The Requests tab listens and refetches,
/// which also republishes [coachPendingRequestsCountProvider] (#121).
///
/// Only the player page bumps it; the Requests tab never does, so a bump
/// cannot loop.
final StateProvider<int> coachRequestsRevisionProvider = StateProvider<int>(
  (ref) => 0,
);

/// Processes the logged-in account's drafts on login, after a save, on demand,
/// and periodically while the app is in the foreground (ADR 020/033).
final ChangeNotifierProvider<DraftSyncService> draftSyncServiceProvider =
    ChangeNotifierProvider<DraftSyncService>((ref) {
  final DraftSyncService service = DraftSyncService(
    api: ref.watch(apiClientProvider),
    store: ref.watch(draftStoreProvider),
    analytics: ref.watch(analyticsClientProvider),
    onCommit: (String accountId, Map<String, dynamic> response) =>
        acceptWorkoutCommit(ref, accountId, response),
  );
  ref.listen<AuthState>(authControllerProvider, (
    AuthState? previous,
    AuthState next,
  ) {
    final String? accountId = next.session?.account.accountId;
    if (next.isAuthenticated && accountId != null) {
      service.startFor(accountId);
    } else {
      service.stop();
    }
  }, fireImmediately: true);
  return service;
});

/// Protected, account-separated cache of the last successful
/// `GET /workouts/baselines` fetch (#123). Same offline gate as the drafts:
/// it stays in memory on web (ADR 022).
final Provider<BaselineCacheStore> baselineCacheStoreProvider =
    Provider<BaselineCacheStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureBaselineCacheStore()
      : InMemoryBaselineCacheStore(),
);

/// Device storage for the single Active workout held per account (#123).
final Provider<ActiveWorkoutStore> activeWorkoutStoreProvider =
    Provider<ActiveWorkoutStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureActiveWorkoutStore()
      : ref.watch(webActiveWorkoutStoreProvider),
);

/// The baselines reader: Home's fire-and-forget prefetch and the fresh →
/// cache → empty resolution a workout start freezes (#123).
final Provider<BaselinesService> baselinesServiceProvider =
    Provider<BaselinesService>(
  (ref) => BaselinesService(
    api: ref.watch(apiClientProvider),
    cache: ref.watch(baselineCacheStoreProvider),
    drafts: ref.watch(draftStoreProvider),
  ),
);

/// The root scaffold messenger, so a one-line explanation raised outside any
/// screen's own messenger — the rest-alarm permission ask (#125) — still has
/// somewhere to appear.
final GlobalKey<ScaffoldMessengerState> mayosMessengerKey =
    GlobalKey<ScaffoldMessengerState>();

/// The one seam to the platform's rest-alert machinery (notification, alarm,
/// end-of-rest sound/vibration, #125): the real Android implementation on
/// Android, in-app-only no-op elsewhere (web included).
final Provider<RestAlerts> restAlertsProvider = Provider<RestAlerts>((ref) {
  return platformRestAlerts(
    now: ref.watch(clockProvider),
    displayLanguage: () => ref.read(displayLanguageProvider),
    explain: (String line) => mayosMessengerKey.currentState?.showSnackBar(
      SnackBar(content: Text(line)),
    ),
  );
});

/// Permission access for the post-onboarding rest-alert explanation (#409).
/// Android's existing rest-alert implementation owns both the permission
/// checks and ordered requests; unsupported platforms skip the screen.
final Provider<RestAlertPermissionAccess> restAlertPermissionAccessProvider =
    Provider<RestAlertPermissionAccess>((ref) {
  final RestAlerts alerts = ref.watch(restAlertsProvider);
  return alerts is RestAlertPermissionAccess
      ? alerts as RestAlertPermissionAccess
      : const UnsupportedRestAlertPermissionAccess();
});

/// Whether the Android rest-alert explanation was already shown to one
/// account on this device (#409).
final Provider<RestAlertPermissionPromptStore>
    restAlertPermissionPromptStoreProvider =
    Provider<RestAlertPermissionPromptStore>(
  (ref) => SecureRestAlertPermissionPromptStore(),
);

/// Device persistence for the player's per-exercise rest overrides, per
/// account (#125) — the same online/offline gate as the other protected
/// stores, so this store stays in memory on web (ADR 022).
final Provider<RestLengthStore> restLengthStoreProvider =
    Provider<RestLengthStore>(
  (ref) => ref.watch(offlineWorkoutDraftsEnabledProvider)
      ? SecureRestLengthStore()
      : InMemoryRestLengthStore(),
);

/// The signed-in account's Active workout, restored from device storage when
/// the session resolves and persisted after every change (#123).
final StateNotifierProvider<ActiveWorkoutController, ActiveWorkoutState>
    activeWorkoutControllerProvider =
    StateNotifierProvider<ActiveWorkoutController, ActiveWorkoutState>((ref) {
  final ApiClient api = ref.watch(apiClientProvider);
  final WorkoutCacheStore cache = ref.watch(workoutCacheStoreProvider);
  final ActiveWorkoutController controller = ActiveWorkoutController(
    store: ref.watch(activeWorkoutStoreProvider),
    baselines: ref.watch(baselinesServiceProvider),
    persistClientSessionId: ref.watch(
      webDirectWorkoutCommitEnabledProvider,
    ),
    // The prescription a start seeds and hints from: fresh with a short
    // timeout, else the cache, as the old logger resolved it (#123).
    loadWeekPrescription: (
      String accountId,
      int dayOrder,
      int weekOrder,
    ) => loadDayPrescription(
      api: api,
      cache: cache,
      accountId: accountId,
      dayOrder: dayOrder,
      weekOrder: weekOrder,
    ),
    loadMovementRestrictionAnnotations: (List<String> exerciseIds, List<String> slots, List<String> rowIds) =>
        api.movementRestrictionAnnotations(exerciseIds, slots, rowIds),
    restLengths: ref.watch(restLengthStoreProvider),
    alerts: ref.watch(restAlertsProvider),
    analytics: ref.watch(analyticsClientProvider),
    now: ref.watch(clockProvider),
    displayLanguage: () => ref.read(displayLanguageProvider),
  );
  ref.listen<AuthState>(authControllerProvider, (
    AuthState? previous,
    AuthState next,
  ) {
    final String? accountId = next.session?.account.accountId;
    if (next.isAuthenticated && accountId != null) {
      controller.syncAccount(accountId);
    } else {
      controller.syncAccount(null);
    }
  }, fireImmediately: true);
  return controller;
});

final Provider<WebWorkoutCommitter> webWorkoutCommitterProvider =
    Provider<WebWorkoutCommitter>(
  (ref) => WebWorkoutCommitter(
    api: ref.watch(apiClientProvider),
    controller: ref.watch(activeWorkoutControllerProvider.notifier),
    onCommit: (String accountId, Map<String, dynamic> response) =>
        acceptWorkoutCommit(ref, accountId, response),
  ),
);
