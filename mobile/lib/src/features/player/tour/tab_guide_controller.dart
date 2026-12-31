import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../../../core/api_client.dart';
import '../../../core/app_mode.dart';
import '../../../core/models.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../auth/auth_controller.dart';
import 'tab_guides.dart';
import 'tour_controller.dart';
import 'tour_targets.dart';

/// A guide on the screen: the spots it found and the one shown now.
class TabGuideSession {
  const TabGuideSession({
    required this.guide,
    required this.spots,
    required this.index,
    required this.accountId,
    required this.replay,
  });

  final TabGuide guide;
  final List<GuideSpot> spots;
  final int index;
  final String accountId;
  final bool replay;

  GuideSpot get spot => spots[index];
  bool get isLast => index == spots.length - 1;
}

/// Keeps guides seen on this device until the service has saved them, so a
/// guide dismissed offline does not come back.
abstract interface class GuidesSeenRetryStore {
  Future<Set<String>> read(String accountId);
  Future<void> write(String accountId, Set<String> guides);
}

class SecureGuidesSeenRetryStore implements GuidesSeenRetryStore {
  SecureGuidesSeenRetryStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;
  String _key(String accountId) => 'mayos.guides_seen_pending.$accountId';

  @override
  Future<Set<String>> read(String accountId) async {
    final String value = await _storage.read(key: _key(accountId)) ?? '';
    return value.split(',').where((String id) => id.isNotEmpty).toSet();
  }

  @override
  Future<void> write(String accountId, Set<String> guides) => guides.isEmpty
      ? _storage.delete(key: _key(accountId))
      : _storage.write(key: _key(accountId), value: guides.join(','));
}

final Provider<GuidesSeenRetryStore> guidesSeenRetryStoreProvider =
    Provider<GuidesSeenRetryStore>((ref) => SecureGuidesSeenRetryStore());

/// The Progress section a guide spot needs open; Progress follows it.
final StateProvider<String?> guideProgressSectionProvider =
    StateProvider<String?>((ref) => null);

/// Grows with each replay, so the open tab offers its guide again.
final StateProvider<int> guideReplayProvider = StateProvider<int>((ref) => 0);

final StateNotifierProvider<TabGuideController, TabGuideSession?>
    tabGuideControllerProvider =
    StateNotifierProvider<TabGuideController, TabGuideSession?>(
  (ref) => TabGuideController(ref),
);

/// A guide or a Show me highlight is on the screen: other notices wait for it.
final Provider<bool> highlightActiveProvider = Provider<bool>((ref) =>
    ref.watch(tourControllerProvider) != null ||
    ref.watch(tabGuideControllerProvider) != null);

class TabGuideController extends StateNotifier<TabGuideSession?> {
  TabGuideController(this._ref) : super(null) {
    _ref.listen<AuthState>(authControllerProvider, (_, AuthState next) {
      final String? accountId = next.session?.account.accountId;
      if (accountId == _accountId) return;
      _accountId = accountId;
      _replaying.clear();
      _pending.clear();
      _shown = false;
      _pendingLoaded = false;
      state = null;
    });
    _accountId =
        _ref.read(authControllerProvider).session?.account.accountId;
  }

  final Ref _ref;
  String? _accountId;
  final Set<String> _replaying = <String>{};
  final Set<String> _pending = <String>{};
  bool _pendingLoaded = false;
  bool _starting = false;
  bool _shown = false;

  /// A guide was on the screen since the app opened, so no other notice follows.
  bool get hasShownThisSession => _shown;

  bool wants(Account account, TabGuide guide) =>
      _replaying.contains(guide.id) ||
      (account.tourCreatedVersion >= guidesFromTourVersion &&
          !account.guidesSeen.contains(guide.id) &&
          !_pending.contains(guide.id));

  /// Shows every guide again, each when its tab is next opened.
  void replayAll() {
    if (_accountId == null) return;
    _replaying.addAll(tabGuides.map((TabGuide guide) => guide.id));
    _ref.read(guideReplayProvider.notifier).state++;
    _ref.read(playerShellTabProvider.notifier).state =
        PlayerShellTab.home.index;
    _ref.read(routerProvider).go(homePath);
  }

  /// Starts [guide] when [canShow] still holds after the saved state was read.
  Future<void> offer(TabGuide guide, {required bool Function() canShow}) async {
    if (state != null || _starting) return;
    final String? accountId = _accountId;
    if (accountId == null) return;
    _starting = true;
    try {
      await _loadPending(accountId);
      // The other spots of the tab register with the frame that built the first.
      await WidgetsBinding.instance.endOfFrame;
      if (!mounted || _accountId != accountId || state != null || !canShow()) {
        return;
      }
      final Account? account =
          _ref.read(authControllerProvider).session?.account;
      final AppModeState mode = _ref.read(appModeControllerProvider);
      if (account == null ||
          !wants(account, guide) ||
          !mode.isResolvedFor(accountId) ||
          mode.mode != AppMode.player ||
          _ref.read(tourControllerProvider) != null) {
        return;
      }
      final List<GuideSpot> spots = <GuideSpot>[
        for (final GuideSpot spot in guide.spots)
          if (spot.progressSection != null || _targetContext(spot) != null)
            spot,
      ];
      if (!guide.canStart(spots.contains)) return;
      await _bringIntoView(spots.first);
      if (!mounted || _accountId != accountId || state != null || !canShow()) {
        return;
      }
      _shown = true;
      state = TabGuideSession(
        guide: guide,
        spots: spots,
        index: 0,
        accountId: accountId,
        replay: _replaying.contains(guide.id),
      );
      _count('guide_shown', state!);
    } finally {
      _starting = false;
    }
  }

  Future<void> next() async {
    final TabGuideSession? current = state;
    if (current == null) return;
    if (current.isLast) {
      _dismiss('guide_finished');
      return;
    }
    final GuideSpot spot = current.spots[current.index + 1];
    if (spot.progressSection case final String section) {
      _ref.read(guideProgressSectionProvider.notifier).state = section;
      await WidgetsBinding.instance.endOfFrame;
      await WidgetsBinding.instance.endOfFrame;
    }
    await _bringIntoView(spot);
    if (!mounted || state != current) return;
    if (_targetContext(spot) == null) {
      _dismiss('guide_finished');
      return;
    }
    state = TabGuideSession(
      guide: current.guide,
      spots: current.spots,
      index: current.index + 1,
      accountId: current.accountId,
      replay: current.replay,
    );
  }

  void skip() => _dismiss('guide_skipped');

  /// The tab was left or a workout started: hide the guide without marking it
  /// seen, so it can show the next time the tab opens.
  void cancel() => state = null;

  void _dismiss(String event) {
    final TabGuideSession? current = state;
    if (current == null) return;
    state = null;
    _count(event, current);
    _replaying.remove(current.guide.id);
    final Account? account = _ref.read(authControllerProvider).session?.account;
    if (account == null ||
        account.accountId != current.accountId ||
        account.guidesSeen.contains(current.guide.id)) {
      return;
    }
    _pending.add(current.guide.id);
    unawaited(_savePending(current.accountId));
  }

  void _count(String event, TabGuideSession session) => _ref
      .read(analyticsClientProvider)
      .guideEvent(event, guide: session.guide.id, replay: session.replay);

  BuildContext? _targetContext(GuideSpot spot) {
    final BuildContext? context = _ref
        .read(tourTargetRegistryProvider)[spot.target]
        ?.key
        .currentContext;
    return context != null && context.mounted ? context : null;
  }

  Future<void> _bringIntoView(GuideSpot spot) async {
    final BuildContext? context = _targetContext(spot);
    if (context == null || Scrollable.maybeOf(context) == null) return;
    await Scrollable.ensureVisible(
      context,
      alignment: 0.35,
      duration: const Duration(milliseconds: 160),
      curve: Curves.easeOut,
    );
    await WidgetsBinding.instance.endOfFrame;
  }

  Future<void> _loadPending(String accountId) async {
    if (_pendingLoaded) return;
    try {
      final Set<String> saved =
          await _ref.read(guidesSeenRetryStoreProvider).read(accountId);
      if (!mounted || _accountId != accountId) return;
      _pending.addAll(saved);
    } on Object {
      // A secure-store failure must not stop a guide from showing.
    }
    if (!mounted || _accountId != accountId) return;
    _pendingLoaded = true;
    if (_pending.isNotEmpty) unawaited(_savePending(accountId));
  }

  Future<void> _savePending(String accountId) async {
    final GuidesSeenRetryStore store = _ref.read(guidesSeenRetryStoreProvider);
    final ApiClient api = _ref.read(apiClientProvider);
    final AuthController auth = _ref.read(authControllerProvider.notifier);
    try {
      await store.write(accountId, Set<String>.of(_pending));
    } on Object {
      // Kept in memory; the service write below is still tried.
    }
    for (final String guide in _pending.toList()) {
      if (!mounted || _accountId != accountId) return;
      try {
        final List<String> seen = await api.markGuideSeen(guide);
        if (!mounted || _accountId != accountId) return;
        auth.confirmGuidesSeen(accountId, seen);
        _pending.remove(guide);
      } on ApiException {
        // Stays pending and is tried again when the app next opens.
      }
    }
    if (!mounted || _accountId != accountId) return;
    try {
      await store.write(accountId, Set<String>.of(_pending));
    } on Object {
      // An already saved guide may be sent once more, which changes nothing.
    }
  }
}
