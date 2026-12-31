import 'nudge_actions.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/ui/mayos_app_header.dart';
import '../../../core/api_client.dart';
import '../../../core/app_mode.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/assignment_copy.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/festive_look.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/festive_art.dart';
import '../../../core/ui/mayos_bottom_navigation.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_scaffold.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../../shared/mode_switch.dart';
import '../../shared/install_prompt.dart';
import '../auth/auth_controller.dart';
import '../dashboard/dashboard_tab.dart';
import '../program/program_tab.dart';
import '../nutrition/nutrition_tab.dart';
import '../progress/progress_tab.dart';
import '../workout/active_workout_controller.dart';
import '../workout/active_workout_prompt.dart';
import '../tour/feature_list.dart';
import '../tour/tab_guide_controller.dart';
import '../tour/tab_guides.dart';
import '../tour/tour_controller.dart';
import '../tour/tour_targets.dart';
import '../tour/whats_new_screen.dart';
import '../xp/xp_widgets.dart';

/// The player navigation shell.
///
/// Bottom navigation is Home, Program, Nutrition, and Progress (#461); Progress ships only
/// because its Strength and Volume experiences derive from real ledger data.
/// Settings opens from the header; every other working surface (coach
/// profile/invite/assignment, workout drafts, assistant chat, profile, plan,
/// logout) is reached from Settings or the header, never a placeholder
/// destination.
class PlayerShell extends ConsumerStatefulWidget {
  const PlayerShell({super.key, this.pushTab, this.nudge, this.voice});

  /// Key on the bar's AI Assistant destination.
  static const Key assistantDestinationKey =
      ValueKey<String>('player.nav.assistant');

  /// Key on the header's profile avatar (non-coach accounts).
  static const Key profileAvatarKey = ValueKey<String>('player.header.profile');

  final String? pushTab;

  /// A kind-push button that opened the app (#983): `short` or `tomorrow`.
  final String? nudge;

  /// The Strict trial's answer (#983): `strict` or `gentle`.
  final String? voice;

  @override
  ConsumerState<PlayerShell> createState() => _PlayerShellState();
}

class _PlayerShellState extends ConsumerState<PlayerShell> {
  /// The bar's destinations. AI Assistant sits in the middle but is not a
  /// shell tab: it opens the full-screen chat (#789), so bar positions map onto
  /// [PlayerShellTab] through [_tabForDestination] / [_destinationForTab].
  List<MayosNavItem> _items(MayosCopy copy, {required bool reviewWaiting}) =>
      <MayosNavItem>[
        MayosNavItem(
          key: const ValueKey<String>('player.nav.home'),
          label: copy.home,
          icon: Icons.home_outlined,
          selectedIcon: Icons.home,
          iosSymbol: 'house',
          iosSelectedSymbol: 'house.fill',
        ),
        MayosNavItem(
          key: const ValueKey<String>('player.nav.program'),
          label: copy.program,
          icon: Icons.article_outlined,
          selectedIcon: Icons.article,
          iosSymbol: 'doc.text',
          iosSelectedSymbol: 'doc.text.fill',
        ),
        MayosNavItem(
          key: PlayerShell.assistantDestinationKey,
          label: copy.aiAssistant,
          icon: Icons.chat_bubble_outline,
          selectedIcon: Icons.chat_bubble,
          iosSymbol: 'bubble.left',
          iosSelectedSymbol: 'bubble.left.fill',
          decorateIcon: (Widget icon) =>
              TourTarget(id: 'assistant', child: icon),
        ),
        MayosNavItem(
          key: const ValueKey<String>('player.nav.nutrition'),
          label: copy.nutritionTab,
          icon: Icons.restaurant_menu_outlined,
          selectedIcon: Icons.restaurant_menu,
          iosSymbol: 'fork.knife',
        ),
        MayosNavItem(
          key: const ValueKey<String>('player.nav.progress'),
          label: copy.progress,
          icon: Icons.insights_outlined,
          selectedIcon: Icons.insights,
          iosSymbol: 'chart.line.uptrend.xyaxis',
          dot: reviewWaiting,
          dotLabel: copy.checkpointReviewWaiting,
        ),
      ];

  static const int _assistantDestination = 2;

  static int _destinationForTab(int tab) =>
      tab < _assistantDestination ? tab : tab + 1;

  static int _tabForDestination(int destination) =>
      destination < _assistantDestination ? destination : destination - 1;

  void _onDestinationSelected(int destination) {
    if (destination == _assistantDestination) {
      // The chat stays a full-screen route; the shell keeps the tab the
      // Player came from (#789).
      context.push(chatPath);
      return;
    }
    ref.read(playerShellTabProvider.notifier).state =
        _tabForDestination(destination);
  }

  /// Set once this shell visit has offered Resume / Discard, so the prompt
  /// appears at most once per opening of the app (#123).
  bool _offeredResume = false;
  int _confirmedDataRevision = 0;
  bool _rosterAiDisclosureChecked = false;
  String? _whatsNewAttemptedAccountId;
  bool _whatsNewRetryReady = false;
  bool _startupNoticesComplete = false;
  bool _startupNoticesRunning = false;
  bool _nudgeInProgress = false;
  String? _tourAttemptedAccountId;
  GoRouter? _observedRouter;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final GoRouter router = GoRouter.of(context);
    if (_observedRouter != router) {
      _observedRouter?.routerDelegate.removeListener(_onRouteChanged);
      _observedRouter = router;
      router.routerDelegate.addListener(_onRouteChanged);
    }
  }

  void _onRouteChanged() {
    if (mounted) setState(() {});
    if (mounted &&
        !_startupNoticesComplete &&
        !_startupNoticesRunning &&
        !_nudgeInProgress) {
      unawaited(_offerStartupNotices());
    }
    _maybeShowRankUp();
  }

  bool _rankUpShowing = false;

  /// Shows a pending rank-up once the Player is back on Home (#796), so the
  /// celebration follows the saved summary rather than covering it.
  void _maybeShowRankUp() {
    if (_rankUpShowing ||
        _nudgeInProgress ||
        ref.read(pendingRankUpProvider) == null) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || _rankUpShowing || _nudgeInProgress) return;
      final PlayerRank? rank = ref.read(pendingRankUpProvider);
      final String path =
          GoRouter.of(context).routeInformationProvider.value.uri.path;
      if (rank == null || path != homePath || ref.read(tourControllerProvider) != null) {
        return;
      }
      _rankUpShowing = true;
      ref.read(pendingRankUpProvider.notifier).state = null;
      try {
        await showRankUp(context, rank: rank, status: ref.read(trainingStatusProvider));
      } finally {
        _rankUpShowing = false;
      }
    });
  }

  @override
  void initState() {
    super.initState();
    // The stored Active workout may already have been restored before the
    // shell mounted; check once off the first frame, then rely on the listener
    // below for a restore that lands later.
    Future<void>.microtask(_startup);
  }

  Future<void> _startup() async {
    if (!mounted) return;
    _openPushTab();
    if (widget.nudge != null || widget.voice != null) {
      await _runNudge();
      if (!mounted) return;
    }
    await _offerStartupNotices();
  }

  /// Runs a notification button once, then leaves plain Home in the address
  /// bar so a rebuild or reload never runs it twice.
  Future<String?> _runNudge() async {
    if (!mounted || (widget.nudge == null && widget.voice == null)) {
      return null;
    }
    final String? nudge = widget.nudge;
    final String? voice = widget.voice;
    setState(() => _nudgeInProgress = true);
    context.go(homePath);
    try {
      final String? ran =
          await runNudgeAction(context, ref, nudge: nudge, voice: voice);
      if (ran == 'short') {
        _offeredResume = true;
      }
      return ran;
    } finally {
      if (mounted) {
        setState(() => _nudgeInProgress = false);
      } else {
        _nudgeInProgress = false;
      }
    }
  }

  void _openPushTab() {
    if (!mounted) return;
    final tab = widget.pushTab;
    // A notification tap opens its tab; progress pushes land on Progress (#741).
    final PlayerShellTab? target = switch (tab) {
      'program' => PlayerShellTab.program,
      'nutrition' => PlayerShellTab.nutrition,
      'progress' => PlayerShellTab.progress,
      _ => null,
    };
    if (target != null) {
      ref.read(playerShellTabProvider.notifier).state = target.index;
    }
  }

  @override
  void didUpdateWidget(PlayerShell oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.pushTab != widget.pushTab) {
      Future<void>.microtask(_openPushTab);
    }
    if (oldWidget.nudge != widget.nudge || oldWidget.voice != widget.voice) {
      if (widget.nudge != null || widget.voice != null) {
        Future<void>.microtask(_runNudge);
      }
    }
  }

  Future<void> _offerStartupNotices() async {
    if (_startupNoticesComplete ||
        _startupNoticesRunning ||
        _nudgeInProgress) {
      return;
    }
    final String currentPath =
        GoRouter.of(context).routeInformationProvider.value.uri.path;
    if (currentPath != homePath) {
      return;
    }
    _startupNoticesRunning = true;
    try {
      final Account? account =
          ref.read(authControllerProvider).session?.account;
      final AppModeState mode = ref.read(appModeControllerProvider);
      if (account != null &&
          mode.isResolvedFor(account.accountId) &&
          mode.mode == AppMode.player) {
        unawaited(_retryPendingWhatsNewSeen());
      }
      await _offerRosterAiDisclosure();
      if (mounted) {
        setState(() => _startupNoticesComplete = true);
        _offerResume(ref.read(activeWorkoutControllerProvider));
      }
    } finally {
      _startupNoticesRunning = false;
    }
  }

  Future<void> _retryPendingWhatsNewSeen() async {
    await ref.read(tourControllerProvider.notifier).retryPendingWhatsNewSeen();
    if (mounted) setState(() => _whatsNewRetryReady = true);
  }

  Future<void> _offerRosterAiDisclosure() async {
    if (_rosterAiDisclosureChecked) return;
    try {
      final Assignment? assignment =
          await ref.read(apiClientProvider).myAssignment();
      if (!mounted) return;
      _rosterAiDisclosureChecked = true;
      if (_needsRosterAiDisclosure(assignment)) {
        await _showRosterAiDisclosure();
      }
    } on ApiException {
      _rosterAiDisclosureChecked = true;
      // Assignment details may be temporarily unavailable; the server still
      // excludes this assignment from roster snapshots until acknowledgement.
    }
  }

  /// Offers the open tab's first-visit guide (#1359); true while one is due.
  bool _offerGuide(
    int tabIndex,
    String routePath,
    Account? account,
    ActiveWorkoutState workout,
    bool streaming,
    Map<String, TourTargetHandle> targets,
  ) {
    if (account == null) return false;
    final TabGuideController controller =
        ref.read(tabGuideControllerProvider.notifier);
    if (ref.read(tabGuideControllerProvider) != null) return true;
    bool due = false;
    for (final TabGuide guide in tabGuides) {
      if (!guide.location.matches(routePath, tabIndex) ||
          !controller.wants(account, guide)) {
        continue;
      }
      due = true;
      if (!targets.containsKey(guide.spots.first.target)) continue;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_canShowGuide(guide)) return;
        unawaited(controller.offer(guide,
            canShow: () => mounted && _canShowGuide(guide)));
      });
      break;
    }
    return due;
  }

  bool _canShowGuide(TabGuide guide) {
    final ActiveWorkoutState workout = ref.read(activeWorkoutControllerProvider);
    return _startupNoticesComplete &&
        !_nudgeInProgress &&
        widget.nudge == null &&
        widget.voice == null &&
        !ref.read(installPromptDialogActiveProvider) &&
        !ref.read(discoverySheetActiveProvider) &&
        workout.ready &&
        !workout.hasWorkout &&
        !ref.read(playerChatStreamingProvider) &&
        (ModalRoute.of(context)?.isCurrent ?? true) &&
        guide.location.matches(
          GoRouter.of(context).routeInformationProvider.value.uri.path,
          ref.read(playerShellTabProvider),
        );
  }

  void _syncTour({
    required int tabIndex,
    required String routePath,
    required Account? account,
    required ActiveWorkoutState workout,
    required bool streaming,
    required Map<String, TourTargetHandle> targets,
    required TourSession? tour,
    required int version,
    required ProgramFeatureAvailability programAvailability,
  }) {
    final bool homeIsCurrent =
        tabIndex == PlayerShellTab.home.index && routePath == homePath;
    if (!homeIsCurrent) _tourAttemptedAccountId = null;
    if (tour != null) {
      return;
    }
    if (_offerGuide(
        tabIndex, routePath, account, workout, streaming, targets)) {
      return;
    }
    if (!homeIsCurrent ||
        !_startupNoticesComplete ||
        _nudgeInProgress ||
        widget.nudge != null ||
        widget.voice != null ||
        ref.read(installPromptDialogActiveProvider) ||
        !workout.ready ||
        workout.hasWorkout ||
        streaming) {
      return;
    }
    if (account != null &&
        (account.isCoach ||
            !isTourEligible(account, currentVersion: version))) {
      _scheduleWhatsNewSheet(account, programAvailability);
    }
    final String firstStopId = tourV1StopIds.first;
    final FeatureEntry firstStop = featureList.firstWhere(
      (FeatureEntry entry) => entry.id == firstStopId,
    );
    final TourController controller = ref.read(tourControllerProvider.notifier);
    if (account == null ||
        _tourAttemptedAccountId == account.accountId ||
        (!isTourEligible(account, currentVersion: version) &&
            !controller.hasPendingSeenWriteFor(account.accountId)) ||
        !targets.containsKey(firstStop.target)) {
      return;
    }
    final String accountId = account.accountId;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final String currentPath =
          GoRouter.of(context).routeInformationProvider.value.uri.path;
      final Account? currentAccount =
          ref.read(authControllerProvider).session?.account;
      final Map<String, TourTargetHandle> currentTargets =
          ref.read(tourTargetRegistryProvider);
      if (ref.read(playerShellTabProvider) != PlayerShellTab.home.index ||
          currentPath != homePath ||
          currentAccount == null ||
          currentAccount.accountId != accountId ||
          (!isTourEligible(currentAccount, currentVersion: version) &&
              !controller.hasPendingSeenWriteFor(accountId)) ||
          !currentTargets.containsKey(firstStop.target)) {
        return;
      }
      final ActiveWorkoutState currentWorkout =
          ref.read(activeWorkoutControllerProvider);
      if (!currentWorkout.ready ||
          currentWorkout.hasWorkout ||
          _nudgeInProgress ||
          ref.read(installPromptDialogActiveProvider) ||
          ref.read(playerChatStreamingProvider)) {
        return;
      }
      _tourAttemptedAccountId = account.accountId;
      unawaited(controller.startTour(version));
    });
  }

  void _scheduleWhatsNewSheet(
    Account account,
    ProgramFeatureAvailability programAvailability,
  ) {
    if (!_startupNoticesComplete ||
        _nudgeInProgress ||
        !_whatsNewRetryReady ||
        programAvailability.accountId != account.accountId ||
        programAvailability.playerControlsProgram == null ||
        ref.read(tourControllerProvider.notifier)
            .hasShownTourThisSession(account.accountId) ||
        account.whatsNewSeenRelease >= currentFeatureRelease ||
        _whatsNewAttemptedAccountId == account.accountId) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          _nudgeInProgress ||
          _whatsNewAttemptedAccountId == account.accountId) {
        return;
      }
      final ActiveWorkoutState workout = ref.read(activeWorkoutControllerProvider);
      final bool canShow = workout.ready &&
          !workout.hasWorkout &&
          !ref.read(installPromptDialogActiveProvider) &&
          !ref.read(playerChatStreamingProvider) &&
          ref.read(appModeControllerProvider).isResolvedFor(account.accountId) &&
          ref.read(appModeControllerProvider).mode == AppMode.player &&
          !ref.read(tourControllerProvider.notifier)
              .hasShownTourThisSession(account.accountId) &&
          ref.read(tourControllerProvider) == null &&
          GoRouter.of(context).routeInformationProvider.value.uri.path == homePath;
      if (!canShow) return;
      final List<FeatureEntry> entries = ref.read(featureEntriesProvider).where((FeatureEntry entry) =>
          entry.audience == 'lifter' &&
          entry.release > account.whatsNewSeenRelease &&
          entry.release <= currentFeatureRelease &&
          isFeatureAvailableForAccount(entry, account.accountId, programAvailability)).toList();
      if (entries.isEmpty) return;
      _whatsNewAttemptedAccountId = account.accountId;
      _recordWhatsNewOpened(entries);
      unawaited(_showWhatsNewSheet(entries));
    });
  }

  void _recordWhatsNewOpened(List<FeatureEntry> entries) {
    final Set<int> releases = entries.map((FeatureEntry entry) => entry.release).toSet();
    ref.read(analyticsClientProvider).whatsNewOpened(
      releaseCount: releases.length,
      highestRelease: releases.reduce((int a, int b) => a > b ? a : b),
      source: 'sheet',
    );
  }

  Future<void> _showWhatsNewSheet(List<FeatureEntry> entries) async {
    final String language = ref.read(displayLanguageProvider);
    final MayosCopy copy = MayosCopy(language);
    final StateController<bool> discoverySheetActive =
        ref.read(discoverySheetActiveProvider.notifier);
    final TourController tourController =
        ref.read(tourControllerProvider.notifier);
    discoverySheetActive.state = true;
    String? selectedFeature;
    try {
      selectedFeature = await showModalBottomSheet<String>(
        context: context,
        isScrollControlled: true,
        showDragHandle: true,
        builder: (BuildContext sheetContext) => SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(20),
            child: SizedBox(
              height: MediaQuery.sizeOf(sheetContext).height * 0.78,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Expanded(
                        child: Text(copy.whatsNewTitle,
                            style: Theme.of(context).textTheme.headlineSmall),
                      ),
                      IconButton(
                        tooltip: copy.close,
                        constraints: const BoxConstraints.tightFor(
                          width: 44,
                          height: 44,
                        ),
                        onPressed: () => Navigator.pop(sheetContext),
                        icon: const Icon(Icons.close),
                      ),
                    ],
                  ),
                  Text(copy.whatsNewSinceLastVisit),
                  const SizedBox(height: 12),
                  Expanded(
                    child: ListView(
                      padding: EdgeInsets.zero,
                      children: <Widget>[
                        for (final FeatureEntry entry in entries)
                          WhatsNewFeatureRow(
                            entry: entry,
                            copy: copy,
                            onShowMe: () =>
                                _showFeatureFromWhatsNew(sheetContext, entry),
                          ),
                      ],
                    ),
                  ),
                  SizedBox(
                    width: double.infinity,
                    child: FilledButton(
                      onPressed: () => Navigator.pop(sheetContext),
                      child: Text(copy.gotIt),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    } finally {
      if (selectedFeature == null && discoverySheetActive.mounted) {
        discoverySheetActive.state = false;
      }
    }
    unawaited(_markWhatsNewSeen(tourController));
    if (selectedFeature != null) {
      if (!mounted) {
        if (discoverySheetActive.mounted) {
          discoverySheetActive.state = false;
        }
        return;
      }
      try {
        await tourController.showMe(selectedFeature, source: 'whats_new');
      } finally {
        if (discoverySheetActive.mounted) {
          discoverySheetActive.state = false;
        }
      }
    }
  }

  void _showFeatureFromWhatsNew(BuildContext sheetContext, FeatureEntry entry) {
    Navigator.pop(sheetContext, entry.id);
  }

  Future<void> _markWhatsNewSeen([TourController? tourController]) async {
    final TourController controller =
        tourController ?? ref.read(tourControllerProvider.notifier);
    try {
      await controller.markWhatsNewSeen(currentFeatureRelease);
    } on ApiException {
      // The next authenticated account refresh will offer the release again.
    }
  }

  bool _needsRosterAiDisclosure(Assignment? assignment) =>
      assignment != null &&
      (assignment.rosterAiDisclosureVersion != rosterAiDisclosureVersion ||
          assignment.rosterAiDisclosedAt == null);

  Future<void> _showRosterAiDisclosure() => showDialog<void>(
        context: context,
        barrierDismissible: false,
        builder: (BuildContext dialogContext) => PopScope(
          canPop: false,
          child: _RosterAiDisclosureDialog(
            copy: AssignmentCopy(ref.read(displayLanguageProvider)),
            onAcknowledge: () => ref
                .read(apiClientProvider)
                .acknowledgeRosterAiDisclosure(),
          ),
        ),
      );

  /// Offers Resume / Discard when this account restored an Active workout
  /// from device storage; a workout the player just started never re-triggers
  /// the offer. Web resumes its browser-stored workout too.
  void _offerResume(ActiveWorkoutState active) {
    if (!_startupNoticesComplete ||
        _nudgeInProgress ||
        widget.nudge != null ||
        widget.voice != null ||
        _offeredResume ||
        !active.ready ||
        !active.restoredFromDevice ||
        active.workout == null) {
      return;
    }
    _offeredResume = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _nudgeInProgress) {
        return;
      }
      unawaited(offerActiveWorkoutOnOpen(context, ref));
    });
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<AuthState>(authControllerProvider, (previous, next) {
      if (previous?.isShowingSavedData == true &&
          next.isAuthenticated &&
          !next.isShowingSavedData) {
        // Recreate the read views once after confirmation, including the nested
        // Nutrition day. Active workouts remain in their account-scoped provider.
        setState(() => _confirmedDataRevision++);
      }
    });
    ref.listen<ActiveWorkoutState>(
      activeWorkoutControllerProvider,
      (_, ActiveWorkoutState next) => _offerResume(next),
    );
    ref.listen<PlayerRank?>(
      pendingRankUpProvider,
      (_, PlayerRank? next) => _maybeShowRankUp(),
    );
    final Account? account =
        ref.watch(authControllerProvider).session?.account;
    // The router redirects on the next frame. Do not recreate the keyed tabs
    // for a null account and start fresh reads after session cleanup.
    if (account == null) return const SizedBox.shrink();
    final int index = ref.watch(playerShellTabProvider);
    final bool isCoach = account.isCoach;
    final MayosCopy copy = MayosCopy(ref.watch(displayLanguageProvider));
    final String settingsLabel = copy.settings;
    final ActiveWorkoutState workout =
        ref.watch(activeWorkoutControllerProvider);
    final bool streaming = ref.watch(playerChatStreamingProvider);
    ref.watch(installPromptDialogActiveProvider);
    ref.watch(tabGuideControllerProvider);
    final TourSession? tour = ref.watch(tourControllerProvider);
    final Map<String, TourTargetHandle> targets =
        ref.watch(tourTargetRegistryProvider);
    final ProgramFeatureAvailability programAvailability =
        ref.watch(programFeatureAvailabilityProvider);
    final int tourVersion = ref.watch(tourCurrentVersionProvider);
    final String currentRoutePath =
        GoRouter.of(context).routeInformationProvider.value.uri.path;
    _syncTour(
      tabIndex: index,
      routePath: currentRoutePath,
      account: account,
      workout: workout,
      streaming: streaming,
      targets: targets,
      tour: tour,
      version: tourVersion,
      programAvailability: programAvailability,
    );
    final FestiveSeason? festiveSeason = watchFestiveSeason(ref);
    final Widget header = TourTarget(
        id: 'brand_mayos',
        child: MayosAppHeader(
          festiveSeason: festiveSeason,
          actions: <Widget>[
            // A coach account's avatar is the C/P mode button (#119); every
            // other account gets an initials avatar that opens Profile (#789).
            if (isCoach)
              const ModeAvatarButton()
            else
              _ProfileAvatarButton(
                username: account.traineeId,
                label: copy.profileLabel,
              ),
            IconButton(
              tooltip: settingsLabel,
              onPressed: () => context.push(settingsPath),
              icon: const Icon(Icons.settings_outlined),
            ),
          ],
        ),
    );
    return MayosScaffold(
      // The lights hang on Home only. The slot stays, so changing tabs never
      // rebuilds the header from scratch.
      header: festiveSeason != null
          ? Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                if (index == 0)
                  const FestiveLights()
                else
                  const SizedBox.shrink(),
                header,
              ],
            )
          : header,
      body: IndexedStack(
            key: ValueKey<String>('${account.accountId}:$_confirmedDataRevision'),
            index: index,
            children: <Widget>[
              TickerMode(enabled: index == 0, child: const DashboardTab()),
              TickerMode(enabled: index == 1, child: const ProgramTab()),
              TickerMode(enabled: index == 2, child: const NutritionTab()),
              TickerMode(enabled: index == 3, child: const ProgressTab()),
            ],
          ),
      bottomBar: TourTarget(
        id: 'player_nav',
        child: MayosBottomNavigation(
          items: _items(
            copy,
            reviewWaiting: ref.watch(pendingCheckpointReviewProvider) != null,
          ),
          index: _destinationForTab(index),
          onSelected: _onDestinationSelected,
        ),
      ),
    );
  }

  @override
  void dispose() {
    _observedRouter?.routerDelegate.removeListener(_onRouteChanged);
    super.dispose();
  }
}

/// The header's initials avatar for a non-coach account; it opens Profile.
class _ProfileAvatarButton extends StatelessWidget {
  const _ProfileAvatarButton({required this.username, required this.label});

  final String username;
  final String label;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final String initials = username
        .substring(0, username.length < 2 ? username.length : 2)
        .toUpperCase();
    return Semantics(
      button: true,
      label: label,
      excludeSemantics: true,
      child: InkWell(
        key: PlayerShell.profileAvatarKey,
        customBorder: const CircleBorder(),
        onTap: () => context.push(profilePath),
        child: SizedBox(
          width: 48,
          height: 48,
          child: Center(
            child: CircleAvatar(
              radius: 17,
              backgroundColor: c.accentSubtle,
              child: Text(
                initials,
                style: MayosTypography.of(context)
                    .avatarInitials
                    .copyWith(color: c.accent),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _RosterAiDisclosureDialog extends StatefulWidget {
  const _RosterAiDisclosureDialog({
    required this.copy,
    required this.onAcknowledge,
  });

  final AssignmentCopy copy;
  final Future<void> Function() onAcknowledge;

  @override
  State<_RosterAiDisclosureDialog> createState() =>
      _RosterAiDisclosureDialogState();
}

class _RosterAiDisclosureDialogState
    extends State<_RosterAiDisclosureDialog> {
  bool _saving = false;
  FailureMessage? _error;

  Future<void> _acknowledge() async {
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await widget.onAcknowledge();
      if (mounted) Navigator.of(context).pop();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _error = apiFailureMessage(error);
      });
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(widget.copy.rosterAiDisclosure),
            if (_error != null) ...<Widget>[
              const SizedBox(height: 12),
              Text(
                displayCopyOf(context).failureMessage(_error!),
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
        actions: <Widget>[
          MayosButton(
            label: widget.copy.rosterAiDisclosureOk,
            expand: false,
            loading: _saving,
            onPressed: _saving ? null : _acknowledge,
          ),
        ],
      );
}
