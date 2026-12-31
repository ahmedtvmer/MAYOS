import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/app_mode.dart';
import '../../../core/models.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../auth/auth_controller.dart';
import '../workout/active_workout_controller.dart';
import 'tour_targets.dart';
import 'feature_list.dart';

const Duration _targetRegistrationWait = Duration(seconds: 2);
// Profile and media reads can outlast the initial target registration window.
const Duration _loadingDestinationWait = Duration(seconds: 35);

/// A feature opened with Show me, highlighted once it is on the screen.
class TourSession {
  const TourSession({
    required this.featureId,
    required this.visible,
    required this.accountId,
  });

  final String featureId;
  final bool visible;
  final String accountId;

  TourSession withVisible({required bool visible}) => TourSession(
        featureId: featureId,
        visible: visible,
        accountId: accountId,
      );
}

abstract interface class WhatsNewSeenRetryStore {
  Future<int?> read(String accountId);
  Future<void> write(String accountId, int release);
  Future<void> clear(String accountId);
}

class SecureWhatsNewSeenRetryStore implements WhatsNewSeenRetryStore {
  SecureWhatsNewSeenRetryStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;
  String _key(String accountId) => 'mayos.whats_new_seen_pending.$accountId';

  @override
  Future<int?> read(String accountId) async =>
      int.tryParse(await _storage.read(key: _key(accountId)) ?? '');

  @override
  Future<void> write(String accountId, int release) =>
      _storage.write(key: _key(accountId), value: '$release');

  @override
  Future<void> clear(String accountId) => _storage.delete(key: _key(accountId));
}

final Provider<WhatsNewSeenRetryStore> whatsNewSeenRetryStoreProvider =
    Provider<WhatsNewSeenRetryStore>((ref) => SecureWhatsNewSeenRetryStore());

final StateNotifierProvider<TourController, TourSession?>
    tourControllerProvider = StateNotifierProvider<TourController, TourSession?>(
  (ref) => TourController(ref),
);

class TourController extends StateNotifier<TourSession?> {
  TourController(this._ref) : super(null) {
    _ref.listen<AuthState>(authControllerProvider, (previous, next) {
      final TourSession? current = state;
      if (current != null &&
          next.session?.account.accountId != current.accountId) {
        _operation++;
        state = null;
      }
    });
    _ref.listen<AppModeState>(appModeControllerProvider, (_, next) {
      final TourSession? current = state;
      if (current != null &&
          (!next.isResolvedFor(current.accountId) ||
              next.mode != AppMode.player)) {
        _operation++;
        state = null;
      }
    });
  }

  final Ref _ref;
  int _operation = 0;
  bool _focusing = false;
  String? _pendingWhatsNewAccountId;
  int? _pendingWhatsNewRelease;
  final Set<String> _tourShownThisSession = <String>{};

  bool hasShownTourThisSession(String accountId) =>
      _tourShownThisSession.contains(accountId);

  Future<void> retryPendingWhatsNewSeen() async {
    final Account? account = _ref.read(authControllerProvider).session?.account;
    if (account == null) return;
    final String accountId = account.accountId;
    final AuthController auth = _ref.read(authControllerProvider.notifier);
    final WhatsNewSeenRetryStore store =
        _ref.read(whatsNewSeenRetryStoreProvider);
    try {
      final int? release = await store.read(accountId);
      if (!mounted || !auth.ownsAccount(accountId) || release == null) return;
      _pendingWhatsNewAccountId = accountId;
      _pendingWhatsNewRelease = release;
      auth.confirmWhatsNewSeenRelease(accountId, release);
      await _persistWhatsNewSeen(accountId, store, auth: auth);
    } on Object {
      // Secure-store failures leave any in-memory write pending for this session.
    }
  }

  Future<void> markWhatsNewSeen(int release) async {
    final Account? account = _ref.read(authControllerProvider).session?.account;
    if (account == null) return;
    final String accountId = account.accountId;
    final int nextRelease = release > account.whatsNewSeenRelease
        ? release
        : account.whatsNewSeenRelease;
    final AuthController auth = _ref.read(authControllerProvider.notifier);
    final WhatsNewSeenRetryStore store =
        _ref.read(whatsNewSeenRetryStoreProvider);
    _pendingWhatsNewAccountId = accountId;
    _pendingWhatsNewRelease = nextRelease;
    auth.confirmWhatsNewSeenRelease(accountId, nextRelease);
    try {
      await store.write(accountId, nextRelease);
    } on Object {
      // Keep the in-memory dismissal and attempt the network write now.
    }
    if (!auth.ownsAccount(accountId)) return;
    await _persistWhatsNewSeen(accountId, store, auth: auth);
  }

  Future<void> _persistWhatsNewSeen(
    String accountId,
    WhatsNewSeenRetryStore store, {
    required AuthController auth,
  }) async {
    final int? release = _pendingWhatsNewRelease;
    if (release == null ||
        _pendingWhatsNewAccountId != accountId ||
        !auth.ownsAccount(accountId)) {
      return;
    }
    try {
      final int savedRelease =
          await _ref.read(apiClientProvider).markWhatsNewSeen(release);
      if (!mounted || !auth.ownsAccount(accountId)) return;
      auth.confirmWhatsNewSeenRelease(accountId, savedRelease);
      _pendingWhatsNewAccountId = null;
      _pendingWhatsNewRelease = null;
      await store.clear(accountId);
    } on ApiException {
      // The local dismissal remains in secure storage and retries next app open.
    }
  }

  Future<void> showMe(String featureId, {String? source}) async {
    FeatureEntry? entry;
    for (final FeatureEntry candidate in featureList) {
      if (candidate.id == featureId) {
        entry = candidate;
        break;
      }
    }
    if (entry == null ||
        entry.release > currentFeatureRelease ||
        entry.audience != 'lifter') {
      return;
    }
    final Account? account =
        _ref.read(authControllerProvider).session?.account;
    final AppModeState mode = _ref.read(appModeControllerProvider);
    if (account == null ||
        !mode.isResolvedFor(account.accountId) ||
        mode.mode != AppMode.player) {
      return;
    }
    final ActiveWorkoutState workout =
        _ref.read(activeWorkoutControllerProvider);
    if (!workout.ready || workout.hasWorkout) return;
    _ref.read(analyticsClientProvider).showMeTapped(featureId, source: source);
    _operation++;
    state = TourSession(
      featureId: featureId,
      visible: false,
      accountId: account.accountId,
    );
    _tourShownThisSession.add(account.accountId);
    await _focusCurrent();
  }

  /// The Player read the highlight or closed it.
  void dismiss() {
    if (state?.visible != true) return;
    _operation++;
    state = null;
  }

  void suspend() {
    final TourSession? current = state;
    if (current != null) {
      _operation++;
      state = current.withVisible(visible: false);
    }
  }

  Future<void> _focusCurrent() async {
    final TourSession? current = state;
    if (current == null || _focusing) return;
    _focusing = true;
    final int operation = ++_operation;
    final FeatureEntry entry = featureList.firstWhere(
      (FeatureEntry feature) => feature.id == current.featureId,
    );
    final StateController<int> tabController =
        _ref.read(playerShellTabProvider.notifier);
    final GoRouter router = _ref.read(routerProvider);
    final AuthController auth = _ref.read(authControllerProvider.notifier);
    final String accountId = current.accountId;
    try {
      final ActiveWorkoutState initialWorkout =
          _ref.read(activeWorkoutControllerProvider);
      if (!initialWorkout.ready || initialWorkout.hasWorkout) {
        return;
      }
      entry.location.navigate(router, tabController);
      final TourTargetHandle? target = await _waitForTarget(entry, operation);
      if (!mounted || operation != _operation || state == null) return;
      BuildContext? targetContext = target?.key.currentContext;
      if (target == null || targetContext == null || !targetContext.mounted) {
        state = null;
        return;
      }
      await Scrollable.ensureVisible(
        targetContext,
        alignment: 0.35,
        duration: const Duration(milliseconds: 160),
        curve: Curves.easeOut,
      );
      await WidgetsBinding.instance.endOfFrame;
      if (!mounted || operation != _operation || state == null) return;
      if (!targetContext.mounted) {
        final BuildContext? refreshedTargetContext =
            _ref.read(tourTargetRegistryProvider)[entry.target]?.key.currentContext;
        if (refreshedTargetContext == null || !refreshedTargetContext.mounted) {
          return;
        }
        targetContext = refreshedTargetContext;
        await Scrollable.ensureVisible(
          refreshedTargetContext,
          alignment: 0.35,
          duration: const Duration(milliseconds: 160),
          curve: Curves.easeOut,
        );
        await WidgetsBinding.instance.endOfFrame;
        if (!mounted || operation != _operation || state == null ||
            !refreshedTargetContext.mounted) {
          return;
        }
      }
      final String routePath = currentTourRoutePath(router);
      final ActiveWorkoutState workout =
          _ref.read(activeWorkoutControllerProvider);
      if (!entry.location.matches(routePath, tabController.state) ||
          !workout.ready ||
          workout.hasWorkout) {
        return;
      }
      if (!auth.ownsAccount(accountId)) {
        state = null;
        return;
      }
      state = state!.withVisible(visible: true);
    } finally {
      _focusing = false;
    }
  }

  Future<TourTargetHandle?> _waitForTarget(
    FeatureEntry entry,
    int operation,
  ) async {
    bool waitExpired = false;
    bool extendedForLoading = false;
    bool loadingResolved = false;
    Timer targetWaitTimer = Timer(_targetRegistrationWait, () {
      waitExpired = true;
    });
    final String? loadingDestination = entry.location is TourRouteLocation
        ? (entry.location as TourRouteLocation).path
        : null;
    try {
      while (!waitExpired) {
        await WidgetsBinding.instance.endOfFrame;
        if (!mounted || operation != _operation || state == null) return null;
        final TourTargetHandle? target =
            _ref.read(tourTargetRegistryProvider)[entry.target];
        final BuildContext? targetContext = target?.key.currentContext;
        if (targetContext != null && targetContext.mounted) return target;
        final bool destinationLoading = loadingDestination != null &&
            _ref.read(tourLoadingDestinationsProvider)
                .contains(loadingDestination);
        final bool targetLoading =
            _ref.read(tourLoadingTargetsProvider).contains(entry.target);
        if (!extendedForLoading && (destinationLoading || targetLoading)) {
          targetWaitTimer.cancel();
          targetWaitTimer = Timer(_loadingDestinationWait, () {
            waitExpired = true;
          });
          extendedForLoading = true;
        } else if (extendedForLoading &&
            !loadingResolved &&
            !destinationLoading &&
            !targetLoading) {
          targetWaitTimer.cancel();
          targetWaitTimer = Timer(_targetRegistrationWait, () {
            waitExpired = true;
          });
          loadingResolved = true;
        }
      }
      return null;
    } finally {
      targetWaitTimer.cancel();
    }
  }
}
