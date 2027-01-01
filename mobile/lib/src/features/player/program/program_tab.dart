import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/active_program.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/api_client.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/feature_copy_context.dart';
import '../../../core/external_url_launcher.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/first_strong_direction.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/workout_storage.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../assignment/program_request_dialog.dart';
import '../dashboard/home_planning.dart';
import '../exercise/exercise_detail_screen.dart';
import '../exercise_picker_dialog.dart';
import '../../../core/display_language/training_style_copy.dart';
import '../profile/training_style_section.dart';
import 'cardio_step_cards.dart';
import '../workout/active_workout_prompt.dart';
import '../tour/tour_targets.dart';
import '../tour/feature_list.dart';
import '../workout/deload_banner.dart';
import 'focus_extra_tag.dart';
import 'program_authority_recovery.dart';
import 'program_change_summary_card.dart';
import 'program_day_edit_dialog.dart';
import 'program_day_picker.dart';
import 'preparing_program_banner.dart';
import '../../../core/ui/mayos_error_text.dart';

enum _SwapDirection { apply, undo }

class _ProgramSwap {
  const _ProgramSwap({
    required this.dayName,
    required this.weekOrder,
    required this.dayOrder,
    required this.sourceId,
    required this.sourceName,
    required this.replacement,
    required this.allOccurrences,
    this.authorityNotice,
  });

  final String dayName;
  final int weekOrder;
  final int dayOrder;
  final String sourceId;
  final String sourceName;
  final ExerciseCatalogEntry replacement;
  final bool allOccurrences;
  final String? authorityNotice;
}

class _SubstitutionRecovery {
  const _SubstitutionRecovery({
    required this.selectedDay,
    required this.selectedExercise,
    required this.replacement,
    required this.previousPlayerControlsProgram,
  });

  final ProgramDay selectedDay;
  final ProgramExercise selectedExercise;
  final ExerciseCatalogEntry replacement;
  final bool previousPlayerControlsProgram;
}

class ProgramTab extends ConsumerStatefulWidget {
  const ProgramTab({super.key});

  @override
  ConsumerState<ProgramTab> createState() => _ProgramTabState();
}

class _ProgramTabState extends ConsumerState<ProgramTab>
    with RefetchOnReconnect<ProgramTab> {
  @override
  Future<void> refreshAfterReconnect() async {
    if (_loading ||
        _editingProgramDay ||
        _substituting ||
        _requestingProgramChange ||
        _programActionBusy ||
        _pickerBusy ||
        _decidingVolumeReview != null ||
        _dismissingProgramChange ||
        _dismissingProgramDesignOffer) {
      return;
    }
    await _load(quiet: true);
  }

  bool _loading = true;
  bool _substituting = false;
  bool _editingProgramDay = false;
  bool _requestingProgramChange = false;
  bool _programActionBusy = false;
  bool _pickerBusy = false;
  FailureMessage? _loadError;
  FailureMessage? _actionError;
  TrainingProgram? _program;
  List<VolumeReview> _volumeReviews = <VolumeReview>[];
  String? _decidingVolumeReview;
  AssignmentNotice? _programChangeNotice;
  bool _dismissingProgramChange = false;

  /// Counts dismissed rebuild offers, so a program requested before a dismissal
  /// cannot bring that offer back, while a later offer still shows (#1298).
  int _dismissedDesignOffers = 0;
  bool _dismissingProgramDesignOffer = false;
  Map<int, DeloadDecision> _deloadByDay = <int, DeloadDecision>{};
  Map<String, double> _bestE1rmByExercise = <String, double>{};

  final GlobalKey _logWorkoutBarKey = GlobalKey();

  /// The last committed workout, so "Next" here matches Home (#1360).
  LatestSession? _latestSession;

  /// The day the Player opened, or null to follow the next workout. It lasts
  /// until the next workout changes, so an edit or a swap keeps the day open.
  ({int week, int day, int? nextWeek, int? nextDay})? _openedDay;

  /// The player's active assignment, or null when none (used for coach
  /// provenance). [_assignmentKnown] is false when the assignment lookup failed
  /// (e.g. offline), so the label never wrongly claims a coach is "former".
  Assignment? _assignment;
  bool _assignmentKnown = false;

  bool get _showPreparingProgram =>
      _assignmentKnown && _assignment?.coachPreparingProgram == true;

  /// True only when [_program] is being served from the offline cache after
  /// an online fetch failed (ADR 020/033) — never merely because a cache
  /// exists alongside a successful fetch.
  bool _fromCache = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  String? get _accountId =>
      ref.read(authControllerProvider).session?.account.accountId;

  /// [quiet] refreshes a loaded program in place: no spinner, and a failed
  /// refresh keeps what is on screen (#894).
  Future<void> _load({bool quiet = false}) async {
    final bool keepContent = quiet && _program != null;
    final String? accountId = _accountId;
    if (accountId != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted ||
            !ref.read(authControllerProvider.notifier).ownsAccount(accountId)) {
          return;
        }
        ref.read(programFeatureAvailabilityProvider.notifier).state =
            ProgramFeatureAvailability(accountId: accountId);
      });
    }
    setState(() {
      if (!keepContent) {
        _loading = true;
        _bestE1rmByExercise = <String, double>{};
      }
      _loadError = null;
    });
    final WorkoutCacheStore cache = ref.read(workoutCacheStoreProvider);
    final int dismissedOffers = _dismissedDesignOffers;
    final Future<LatestSession?> latestSession = _loadLatestSession(accountId);
    try {
      final ActiveProgram result = await loadActiveProgram(
        api: ref.read(apiClientProvider),
        cache: cache,
        accountId: accountId,
      );
      _latestSession = await latestSession;
      if (!mounted) return;
      _updateProgram(
        dismissedOffers == _dismissedDesignOffers
            ? result.program
            : result.program?.withoutRegenerationOffer(),
        accountId,
        fromCache: result.fromCache,
        loading: false,
      );
      if (result.program?.playerControlsProgram ?? false) {
        try {
          final List<VolumeReview> reviews =
              await ref.read(apiClientProvider).volumeReviews();
          if (mounted) setState(() => _volumeReviews = reviews);
        } on ApiException {
          _volumeReviews = <VolumeReview>[];
        }
      } else {
        _volumeReviews = <VolumeReview>[];
      }
      unawaited(_loadBestE1rm(accountId));
    } on ApiException catch (error) {
      if (!mounted) return;
      // A failed quiet refresh keeps the loaded program and its controls.
      if (!keepContent &&
          accountId != null &&
          ref.read(authControllerProvider.notifier).ownsAccount(accountId)) {
        ref.read(programFeatureAvailabilityProvider.notifier).state =
            ProgramFeatureAvailability(
          accountId: accountId,
          playerControlsProgram: false,
        );
      }
      setState(() {
        if (!keepContent) _loadError = apiFailureMessage(error);
        _loading = false;
      });
    }
    // Coach provenance: an active assignment means the publishing coach is
    // still the player's coach; without one, the coach is former (#40/#53).
    // The screen can close while the program loads; `ref` must not be used
    // after that (Sentry MAYOS-APP-2).
    if (!mounted) return;
    try {
      final Assignment? assignment =
          await ref.read(apiClientProvider).myAssignment();
      if (!mounted) return;
      setState(() {
        _assignment = assignment;
        _assignmentKnown = true;
      });
    } on ApiException {
      // Leave the label as "Published by your coach" rather than guessing.
    }
    if (!mounted) return;
    await _loadProgramChangeNotice();
  }

  Future<void> _decideVolumeReview(VolumeReview review, bool accept) async {
    final ApiClient api = ref.read(apiClientProvider);
    final int dismissedOffers = _dismissedDesignOffers;
    setState(() => _decidingVolumeReview = review.reviewId);
    try {
      await api.decideVolumeReview(review.reviewId, accept: accept);
      if (accept) {
        final TrainingProgram? updated = await api.activeProgram();
        if (updated != null && mounted) {
          _updateProgram(
            dismissedOffers == _dismissedDesignOffers
                ? updated
                : updated.withoutRegenerationOffer(),
            _accountId,
            fromCache: false,
          );
        }
      }
      if (!mounted) return;
      setState(() {
        _volumeReviews = _volumeReviews
            .where((VolumeReview item) => item.reviewId != review.reviewId)
            .toList();
        _decidingVolumeReview = null;
      });
      if (accept) {
        ScaffoldMessenger.of(context).showSnackBar(
          _snackBar(content: Text(displayCopyOf(context).volumeReviewSaved)),
        );
      }
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _decidingVolumeReview = null;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  /// The latest committed workout, or the saved one offline. Never throws.
  Future<LatestSession?> _loadLatestSession(String? accountId) async {
    try {
      return await ref.read(apiClientProvider).latestSession();
    } on ApiException {
      if (accountId == null || !mounted) return null;
      try {
        return await ref
            .read(workoutCacheStoreProvider)
            .readLatestSession(accountId)
            .timeout(kActiveProgramCacheTimeout);
      } on Object {
        // Without it the program still opens, on its first day.
        return null;
      }
    }
  }

  Future<void> _loadBestE1rm(String? accountId) async {
    if (accountId == null) return;
    try {
      final rows = await ref.read(apiClientProvider).baselines();
      if (!mounted) return;
      setState(() => _bestE1rmByExercise = <String, double>{
            for (final row in rows)
              if (row.bestE1rmKg != null) row.exerciseId: row.bestE1rmKg!,
          });
    } on Object {
      // The prescription remains visible without a current e1RM estimate.
    }
  }

  Future<void> _refreshAssignment() async {
    try {
      final Assignment? assignment =
          await ref.read(apiClientProvider).myAssignment();
      if (!mounted) return;
      setState(() {
        _assignment = assignment;
        _assignmentKnown = true;
      });
    } on ApiException {
      // Keep the last-known Assignment when a tab-switch refresh is offline.
    }
  }

  Widget _preparingProgramBanner() =>
      PreparingProgramBanner(assignment: _assignment!);

  Future<void> _loadProgramChangeNotice() async {
    if (!mounted) return;
    try {
      final List<AssignmentNotice> notices =
          await ref.read(apiClientProvider).playerNotices();
      AssignmentNotice? latest;
      for (final AssignmentNotice notice in notices) {
        if (notice.kind == 'program_published' &&
            notice.programChangeSummary != null) {
          latest = notice;
          break;
        }
      }
      if (!mounted) return;
      setState(() =>
          _programChangeNotice = latest?.summaryDismissedAt == null ? latest : null);
    } on ApiException {
      if (!mounted) return;
      setState(() => _programChangeNotice = null);
    }
  }

  Future<void> _dismissProgramChange() async {
    if (_dismissingProgramChange) return;
    setState(() {
      _dismissingProgramChange = true;
      _actionError = null;
    });
    try {
      await ref
          .read(apiClientProvider)
          .dismissPlayerProgramChangeSummary(_programChangeNotice!.noticeId);
      if (!mounted) return;
      setState(() {
        _dismissingProgramChange = false;
        _programChangeNotice = null;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _dismissingProgramChange = false;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  void _updateProgram(
    TrainingProgram? program,
    String? accountId, {
    required bool fromCache,
    bool? loading,
  }) {
    if (accountId != null &&
        ref.read(authControllerProvider.notifier).ownsAccount(accountId)) {
      ref.read(programFeatureAvailabilityProvider.notifier).state =
          ProgramFeatureAvailability(
        accountId: accountId,
        playerControlsProgram: program?.playerControlsProgram ?? false,
      );
    }
    setState(() {
      _program = program;
      _deloadByDay = <int, DeloadDecision>{};
      _fromCache = fromCache;
      if (loading != null) _loading = loading;
    });
    _shareProgram(program, accountId, fromCache: fromCache);
    if (program != null) {
      unawaited(_loadProgramDeload(program, accountId));
    }
  }

  void _shareProgram(
    TrainingProgram? program,
    String? accountId, {
    required bool fromCache,
  }) {
    if (accountId == null) return;
    final PlayerProgramUpdate? current =
        ref.read(playerProgramUpdateProvider);
    if (fromCache &&
        current != null &&
        current.accountId == accountId &&
        !current.fromCache) {
      return;
    }
    ref.read(playerProgramUpdateProvider.notifier).state = PlayerProgramUpdate(
      accountId: accountId,
      program: program,
      fromCache: fromCache,
    );
  }

  Future<void> _loadProgramDeload(
    TrainingProgram program,
    String? accountId,
  ) async {
    if (accountId == null || program.days.isEmpty) return;
    final ApiClient api = ref.read(apiClientProvider);
    final WorkoutCacheStore cache = ref.read(workoutCacheStoreProvider);
    Prescription? prescription = await loadDayPrescription(
      api: api,
      cache: cache,
      accountId: accountId,
      dayOrder: program.days.first.dayOrder,
    );
    for (final ProgramDay day in program.days.skip(1)) {
      if (prescription != null) break;
      try {
        prescription = await cache.readPrescription(accountId, day.dayOrder);
      } on Object {
        // One unreadable day cache does not prevent trying the others.
      }
    }
    if (!mounted || _program?.version != program.version) return;
    if (prescription == null) return;
    final DeloadDecision decision = prescription.deload;
    setState(() {
      _deloadByDay = <int, DeloadDecision>{
        for (final ProgramDay day in program.days) day.dayOrder: decision,
      };
    });
  }

  List<Widget> _deloadBannerFor(ProgramDay day) {
    final DeloadDecision? deload = _deloadByDay[day.dayOrder];
    if (deload == null) return const <Widget>[];
    return <Widget>[
      DeloadBanner(
        key: ValueKey<String>('program.deload.${day.dayOrder}'),
        decision: deload,
        onOpenAssistant: () => context.push(chatPath),
      ),
      const SizedBox(height: MayosSpacing.md),
    ];
  }

  Future<void> _requestProgramChange() async {
    final ProgramRequest? createdRequest = await requestProgramChange(
      context,
      ref,
      onSubmitting: () => setState(() {
        _requestingProgramChange = true;
        _actionError = null;
      }),
      onFinished: () {
        if (mounted) setState(() => _requestingProgramChange = false);
      },
    );
    if (createdRequest == null || !mounted) return;
    _showProgramChangeRequestSent();
  }

  Future<void> _repeatProgramFromWeekOne(TrainingProgram program) async {
    if (_programActionBusy || program.version == null) return;
    setState(() {
      _programActionBusy = true;
      _actionError = null;
    });
    try {
      final TrainingProgram updated = await ref
          .read(apiClientProvider)
          .repeatProgramFromWeekOne(expectedActiveVersion: program.version!);
      if (!mounted) return;
      _openedDay = null;
      setState(() => _programActionBusy = false);
      _updateProgram(updated, _accountId, fromCache: false);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _programActionBusy = false;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  Future<void> _changeWalk(
      Future<TrainingProgram> Function(ApiClient api) change) async {
    if (_programActionBusy) return;
    setState(() {
      _programActionBusy = true;
      _actionError = null;
    });
    try {
      final TrainingProgram updated = await change(ref.read(apiClientProvider));
      if (!mounted) return;
      setState(() => _programActionBusy = false);
      _updateProgram(updated, _accountId, fromCache: false);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _programActionBusy = false;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  /// The server sends this once, after the rebuild that first needs it (#550).
  void _showFocusExplanation(TrainingProgram program) {
    final BilingualText? explanation = program.focusCrossDayExplanation;
    if (explanation == null) return;
    ScaffoldMessenger.of(context).showSnackBar(
      _snackBar(
        duration: const Duration(seconds: 10),
        content: Text(explanation.resolve(displayCopyOf(context).languageCode)),
      ),
    );
  }

  /// Asks once, before a new program, whether to try Hybrid (#1339). [style]
  /// is null when there was nothing to ask; [closed] leaves the program as it is.
  Future<({bool closed, TrainingStyleChoice? style})> _askTrainingStyle(
      PlayerProfile profile) async {
    if (!profile.offersTrainingStyle ||
        profile.trainingStyle != null ||
        !profile.playerControlsProgram) {
      return (closed: false, style: null);
    }
    final TrainingStyleChoice? style =
        await showTrainingStyleOffer(context, fatLoss: profile.fatLossGoal);
    return (closed: style == null, style: style);
  }

  Future<void> _generateNewProgram() async {
    if (_programActionBusy) return;
    setState(() {
      _programActionBusy = true;
      _actionError = null;
    });
    try {
      final PlayerProfile profile = await ref.read(apiClientProvider).profile();
      if (!mounted) return;
      setState(() => _programActionBusy = false);
      final ({bool closed, TrainingStyleChoice? style}) choice =
          await _askTrainingStyle(profile);
      if (choice.closed || !mounted) return;
      setState(() => _programActionBusy = true);
      if (choice.style case final TrainingStyleChoice chosen) {
        await ref.read(apiClientProvider).updateProfile(
            trainingStyle: chosen.style, hybridCardioDays: chosen.cardioDays);
        if (!mounted) return;
      }
      final TrainingProgram updated =
          await ref.read(apiClientProvider).generateProgram();
      if (!mounted) return;
      _openedDay = null;
      setState(() => _programActionBusy = false);
      _updateProgram(updated, _accountId, fromCache: false);
      _showFocusExplanation(updated);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _programActionBusy = false;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  /// [askFirst] is false after a Training style change: the Player has just
  /// chosen, so "New program" makes it without more questions (#1339).
  Future<void> _acceptProgramDesignOffer({bool askFirst = true}) async {
    if (_programActionBusy) return;
    ({bool skipped, List<Map<String, String>> weakPoints})? answer =
        (skipped: true, weakPoints: const <Map<String, String>>[]);
    PlayerProfile? profile;
    if (askFirst) {
      profile = await ref.read(apiClientProvider).profile();
      if (!mounted) return;
      final PlayerProfile asked = profile;
      answer = await showDialog<
          ({bool skipped, List<Map<String, String>> weakPoints})>(
        context: context,
        builder: (BuildContext context) => _DesignOfferWeakPointsDialog(
          female: asked.gender == 'female',
          existing: asked.weakPoints,
        ),
      );
    }
    if (answer == null || !mounted) return;
    final ({bool closed, TrainingStyleChoice? style}) choice = profile == null
        ? (closed: false, style: null)
        : await _askTrainingStyle(profile);
    if (choice.closed || !mounted) return;
    setState(() {
      _programActionBusy = true;
      _actionError = null;
    });
    try {
      if (choice.style case final TrainingStyleChoice chosen) {
        await ref.read(apiClientProvider).updateProfile(
            trainingStyle: chosen.style, hybridCardioDays: chosen.cardioDays);
        if (!mounted) return;
      }
      final TrainingProgram updated = await ref
          .read(apiClientProvider)
          .acceptProgramDesignOffer(
            weakPoints: answer.skipped ? null : answer.weakPoints,
          );
      if (!mounted) return;
      _openedDay = null;
      setState(() => _programActionBusy = false);
      _updateProgram(updated, _accountId, fromCache: false);
      _showFocusExplanation(updated);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _programActionBusy = false;
        _actionError = apiFailureMessage(error);
      });
    }
  }

  Future<void> _dismissProgramDesignOffer() async {
    if (_dismissingProgramDesignOffer || _programActionBusy) return;
    setState(() {
      _dismissingProgramDesignOffer = true;
      _actionError = null;
    });
    try {
      await ref.read(apiClientProvider).dismissProgramDesignOffer();
      if (!mounted) return;
      final String? accountId = _accountId;
      final PlayerProgramUpdate? shared =
          ref.read(playerProgramUpdateProvider);
      final TrainingProgram? dismissed =
          (shared != null && shared.accountId == accountId
                  ? shared.program
                  : _program)
              ?.withoutRegenerationOffer();
      setState(() {
        _dismissedDesignOffers++;
        _program = dismissed;
        _dismissingProgramDesignOffer = false;
      });
      _shareProgram(dismissed, accountId, fromCache: false);
    } on ApiException catch (error) {
      if (mounted) {
        setState(() {
          _dismissingProgramDesignOffer = false;
          _actionError = apiFailureMessage(error);
        });
      }
    }
  }

  void _showProgramChangeRequestSent() {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        _snackBar(
          content: Text(displayCopyOf(context).programChangeRequestSent),
        ),
      );
  }

  Future<void> _onSubstituteExercise(
    ProgramDay day,
    ProgramExercise exercise,
  ) async {
    if (_substituting || _pickerBusy) return;
    setState(() => _pickerBusy = true);
    ExerciseCatalogEntry? replacement;
    try {
      replacement = await _pickProgramReplacement(day, exercise);
      if (replacement == null || !mounted) return;
      if (_program?.playerControlsProgram == true) {
        await _substitutePlayerProgram(day, exercise, replacement);
      } else {
        await _requestSubstitution(day, exercise, replacement);
      }
    } on ApiException catch (error) {
      if (ProgramAuthorityRecovery.isRefusal(error) && replacement != null) {
        await _refreshAndRouteSubstitution(day, exercise, replacement, error);
      } else if (mounted) {
        _showSwapError(error);
      }
    } finally {
      if (mounted) setState(() => _pickerBusy = false);
    }
  }

  Future<void> _substitutePlayerProgram(
    ProgramDay day,
    ProgramExercise exercise,
    ExerciseCatalogEntry replacement, {
    String? authorityNotice,
  }) async {
    final int otherDays = _otherDaysWith(day, exercise.exerciseId);
    final bool? allOccurrences =
        otherDays == 0 ? false : await _chooseSubstitutionScope(otherDays);
    if (allOccurrences == null || !mounted) return;
    await _performProgramSwap(
      _ProgramSwap(
        dayName: day.dayName,
        weekOrder: day.weekOrder,
        dayOrder: day.dayOrder,
        sourceId: exercise.exerciseId,
        sourceName: exercise.exerciseName,
        replacement: replacement,
        allOccurrences: allOccurrences,
        authorityNotice: authorityNotice,
      ),
      _SwapDirection.apply,
    );
  }

  Future<void> _refreshAndRouteSubstitution(
    ProgramDay selectedDay,
    ProgramExercise selectedExercise,
    ExerciseCatalogEntry replacement,
    ApiException error,
  ) async {
    final _SubstitutionRecovery recovery = _SubstitutionRecovery(
      selectedDay: selectedDay,
      selectedExercise: selectedExercise,
      replacement: replacement,
      previousPlayerControlsProgram: _program?.playerControlsProgram ?? false,
    );
    if (mounted) setState(() => _substituting = false);
    try {
      final ProgramAuthorityRefresh result = await ProgramAuthorityRecovery(
        api: ref.read(apiClientProvider),
        cache: ref.read(workoutCacheStoreProvider),
        accountId: _accountId,
      ).refreshAfterRefusal(error);
      final TrainingProgram? refreshedProgram = result.program;
      if (mounted) {
        setState(() {
          _program = refreshedProgram;
          _fromCache = false;
        });
        _shareProgram(refreshedProgram, _accountId, fromCache: false);
      }
      if (!mounted) return;
      final ProgramAuthorityRoute route =
          ProgramAuthorityRecovery.routeAfterRefusal(
        result,
        previousPlayerControlsProgram: recovery.previousPlayerControlsProgram,
      );
      await _continueAfterAuthorityRefresh(refreshedProgram, recovery, route);
    } on ApiException catch (refreshError) {
      if (mounted) _showSwapError(refreshError);
    }
  }

  Future<void> _continueAfterAuthorityRefresh(
    TrainingProgram? program,
    _SubstitutionRecovery recovery,
    ProgramAuthorityRoute route,
  ) async {
    if (program == null || route == ProgramAuthorityRoute.unavailable) {
      _showAuthorityMessage(
          MayosCopy(ref.read(displayLanguageProvider)).programNeedsRefresh);
      return;
    }
    if (route == ProgramAuthorityRoute.inconsistent ||
        route == ProgramAuthorityRoute.unchanged) {
      _showAuthorityMessage(
          MayosCopy(ref.read(displayLanguageProvider)).programAuthorityChanged);
      return;
    }
    await _continueWithRefreshedProgram(program, recovery);
  }

  Future<void> _continueWithRefreshedProgram(
    TrainingProgram program,
    _SubstitutionRecovery recovery,
  ) async {
    final (ProgramDay, ProgramExercise)? target =
        _findRefreshedSubstitutionTarget(program, recovery);
    if (target == null) {
      _showAuthorityMessage(MayosCopy(ref.read(displayLanguageProvider))
          .programChangedChooseAgain);
      return;
    }
    await _routeSubstitutionForRefreshedProgram(
      program,
      target.$1,
      target.$2,
      recovery.replacement,
    );
  }

  (ProgramDay, ProgramExercise)? _findRefreshedSubstitutionTarget(
    TrainingProgram program,
    _SubstitutionRecovery recovery,
  ) {
    final ProgramDay? day = _findDay(program, recovery.selectedDay.dayName);
    final ProgramExercise? exercise = day == null
        ? null
        : _findExercise(day, recovery.selectedExercise.exerciseId);
    if (day == null ||
        exercise == null ||
        day.exercises.any((ProgramExercise item) =>
            item.exerciseId == recovery.replacement.id)) {
      return null;
    }
    return (day, exercise);
  }

  Future<void> _routeSubstitutionForRefreshedProgram(
    TrainingProgram program,
    ProgramDay day,
    ProgramExercise exercise,
    ExerciseCatalogEntry replacement,
  ) async {
    if (program.playerControlsProgram) {
      await _substitutePlayerProgram(
        day,
        exercise,
        replacement,
        authorityNotice: MayosCopy(ref.read(displayLanguageProvider))
            .authorityChangedDirectSwap,
      );
      return;
    }
    _showAuthorityMessage(MayosCopy(ref.read(displayLanguageProvider))
        .authorityChangedRequestCoach);
    await _requestSubstitution(day, exercise, replacement);
  }

  ProgramDay? _findDay(TrainingProgram program, String dayName) {
    for (final ProgramDay day in program.days) {
      if (day.dayName == dayName) return day;
    }
    return null;
  }

  ProgramExercise? _findExercise(ProgramDay day, String exerciseId) {
    for (final ProgramExercise exercise in day.exercises) {
      if (exercise.exerciseId == exerciseId) return exercise;
    }
    return null;
  }

  void _showAuthorityMessage(String message) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(_snackBar(content: Text(message)));
  }

  Future<void> _requestSubstitution(
    ProgramDay day,
    ProgramExercise exercise,
    ExerciseCatalogEntry replacement,
  ) async {
    final ProgramRequestDraft? draft = await showDialog<ProgramRequestDraft>(
      context: context,
      builder: (BuildContext context) => ProgramRequestDialog.forSubstitution(
        substitution: ProgramSubstitutionRequestPrefill(
          dayName: day.dayName,
          weekOrder: day.weekOrder,
          dayOrder: day.dayOrder,
          exerciseId: exercise.exerciseId,
          exerciseName: exercise.exerciseName,
          replacementExerciseId: replacement.id,
          replacementName: replacement.name,
        ),
      ),
    );
    if (draft == null || !mounted) return;
    await _submitSubstitutionRequest(draft, exercise, replacement);
  }

  Future<void> _submitSubstitutionRequest(
    ProgramRequestDraft draft,
    ProgramExercise exercise,
    ExerciseCatalogEntry replacement,
  ) async {
    setState(() {
      _substituting = true;
      _actionError = null;
    });
    try {
      await ref.read(apiClientProvider).createPlayerProgramRequest(
            kind: draft.kind,
            dayName: draft.dayName,
            weekOrder: draft.weekOrder,
            dayOrder: draft.dayOrder,
            exerciseId: draft.exerciseId,
            replacementExerciseId: draft.replacementExerciseId,
            desiredWeeklyFrequency: draft.desiredWeeklyFrequency,
            desiredSplitPreference: draft.desiredSplitPreference,
            reason: draft.reason,
          );
    } on ApiException {
      if (mounted) setState(() => _substituting = false);
      rethrow;
    }
    if (!mounted) return;
    setState(() => _substituting = false);
    _showSubstitutionRequestSent(exercise, replacement);
  }

  void _showSubstitutionRequestSent(
    ProgramExercise exercise,
    ExerciseCatalogEntry replacement,
  ) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        _snackBar(
          content: Text(
            MayosCopy(ref.read(displayLanguageProvider))
                .substitutionRequestSent(
                    exercise.exerciseName, replacement.name),
          ),
        ),
      );
  }

  Future<ExerciseCatalogEntry?> _pickProgramReplacement(
    ProgramDay day,
    ProgramExercise exercise,
  ) async {
    final String? targetMuscle = await exerciseTargetMuscle(
      ref.read(apiClientProvider),
      exercise.exerciseId,
    );
    if (!mounted) return null;
    return showDialog<ExerciseCatalogEntry>(
      context: context,
      builder: (BuildContext context) => ExercisePickerDialog(
        title: displayCopyOf(context).substituteExercise,
        targetMuscle: targetMuscle,
        replacingExerciseId: exercise.exerciseId,
        excludeExerciseIds: <String>{
          for (final ProgramExercise item in day.exercises) item.exerciseId,
        },
        suggestedSubstitutes: exercise.suggestedSubstitutes,
        emptyFilteredMessage: displayCopyOf(context).everyExerciseMatchInDay,
      ),
    );
  }

  int _otherDaysWith(ProgramDay selectedDay, String exerciseId) {
    return (_program?.days ?? const <ProgramDay>[]).where((ProgramDay day) {
      return day.dayName != selectedDay.dayName &&
          day.exercises.any(
              (ProgramExercise exercise) => exercise.exerciseId == exerciseId);
    }).length;
  }

  Future<bool?> _chooseSubstitutionScope(int otherDayCount) {
    bool allOccurrences = false;
    return showDialog<bool>(
      context: context,
      builder: (BuildContext context) => StatefulBuilder(
        builder: (BuildContext context, StateSetter setDialogState) =>
            AlertDialog(
          title: Text(displayCopyOf(context).substituteExerciseQuestion),
          content: SizedBox(
            width: kExercisePickerDialogWidth,
            child: CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              value: allOccurrences,
              title: Text(
                  displayCopyOf(context).alsoReplaceOnOtherDays(otherDayCount)),
              onChanged: (bool? value) => setDialogState(
                () => allOccurrences = value ?? false,
              ),
            ),
          ),
          actions: <Widget>[
            MayosButton(
              label: displayCopyOf(context).cancel,
              variant: MayosButtonVariant.tertiary,
              expand: false,
              onPressed: () => Navigator.of(context).pop(),
            ),
            MayosButton(
              label: displayCopyOf(context).substitute,
              expand: false,
              onPressed: () => Navigator.of(context).pop(allOccurrences),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _performProgramSwap(_ProgramSwap swap, _SwapDirection direction,
      {int? restoreVersion, int? expectedActiveVersion}) async {
    if (!mounted) return;
    setState(() {
      _substituting = true;
      _actionError = null;
    });
    try {
      final ProgramSubstitutionResult swapResult = await _requestProgramSwap(
        swap,
        direction,
        restoreVersion: restoreVersion,
        expectedActiveVersion: expectedActiveVersion,
      );
      if (!mounted) return;
      setState(() {
        _program = swapResult.program;
        _fromCache = false;
        _substituting = false;
      });
      _shareProgram(swapResult.program, _accountId, fromCache: false);
      _showSwapResult(swap, direction, swapResult);
    } on ApiException catch (error) {
      if (direction == _SwapDirection.apply &&
          error.errorCode == 'coach_controlled') {
        if (mounted) setState(() => _substituting = false);
        rethrow;
      }
      if (mounted) _showSwapError(error);
    }
  }

  Future<ProgramSubstitutionResult> _requestProgramSwap(
      _ProgramSwap swap, _SwapDirection direction,
      {int? restoreVersion, int? expectedActiveVersion}) async {
    final bool undo = direction == _SwapDirection.undo;
    final ApiClient api = ref.read(apiClientProvider);
    final WorkoutCacheStore cache = ref.read(workoutCacheStoreProvider);
    final auth = ref.read(authControllerProvider.notifier);
    final String? accountId = _accountId;
    final ProgramSubstitutionResult mutation;
    if (undo) {
      mutation = await api.undoProgramSubstitution(
        restoreVersion: restoreVersion!,
        expectedActiveVersion: expectedActiveVersion!,
      );
    } else {
      mutation = await api.substituteProgramExercise(
        dayName: swap.dayName,
        weekOrder: swap.weekOrder,
        dayOrder: swap.dayOrder,
        exerciseId: swap.sourceId,
        replacementExerciseId: swap.replacement.id,
        allOccurrences: swap.allOccurrences,
        expectedActiveVersion: _program?.version,
      );
    }
    if (accountId != null && auth.ownsAccount(accountId)) {
      unawaited(cacheActiveProgram(
        cache,
        accountId,
        mutation.program,
      ));
    }
    return mutation;
  }

  void _showSwapResult(
    _ProgramSwap swap,
    _SwapDirection direction,
    ProgramSubstitutionResult swapResult,
  ) {
    final ScaffoldMessengerState messenger = ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar();
    if (direction == _SwapDirection.undo) {
      messenger.showSnackBar(
        _snackBar(content: Text(displayCopyOf(context).substitutionUndone)),
      );
      return;
    }
    messenger.showSnackBar(
      _snackBar(
        content: Text(
          <String>[
            if (swap.authorityNotice != null) swap.authorityNotice!,
            MayosCopy(ref.read(displayLanguageProvider))
                .substitutionApplied(swap.sourceName, swap.replacement.name),
          ].join(' '),
        ),
        duration: const Duration(seconds: 10),
        action: SnackBarAction(
          label: displayCopyOf(context).undo,
          onPressed: () => unawaited(
            _performProgramSwap(
              swap,
              _SwapDirection.undo,
              restoreVersion: swapResult.previousVersion,
              expectedActiveVersion: swapResult.version,
            ),
          ),
        ),
      ),
    );
  }

  void _showSwapError(ApiException error) {
    final String message =
        displayCopyOf(context).failureMessage(mutationFailureMessage(error));
    setState(() {
      _substituting = false;
      _actionError = mutationFailureMessage(error);
    });
    ScaffoldMessenger.of(context).showSnackBar(
      _snackBar(content: Text(message)),
    );
  }

  Future<void> _editProgramDay(ProgramDay day, int? expectedVersion) async {
    if (_editingProgramDay || expectedVersion == null) return;
    await ProgramDayEditDialog.show(
      context,
      day,
      onSave: (List<ProgramEditExerciseEntry> exercises) =>
          _saveProgramDayEdit(day, expectedVersion, exercises),
    );
  }

  /// Saves from inside the edit dialog. A refused edit keeps the dialog open
  /// with the Player's changes and names the refused exercise (#787); only a
  /// changed program or lost authority closes it, because the day must reload.
  ///
  /// The dialog sits on the root navigator, so it can outlive this tab: the
  /// shell recreates its tabs when saved data is confirmed online. A save from
  /// a disposed tab closes the dialog instead of calling setState on it, which
  /// threw "Null check operator used on a null value" (Sentry MAYOS-APP-5).
  /// The new tab has already reloaded the program.
  Future<ProgramDaySaveOutcome> _saveProgramDayEdit(
    ProgramDay day,
    int expectedVersion,
    List<ProgramEditExerciseEntry> exercises,
  ) async {
    if (!mounted) return const ProgramDaySaveOutcome.close();
    setState(() {
      _editingProgramDay = true;
      _actionError = null;
    });
    try {
      final bool saved =
          await _submitProgramDayEdit(day, expectedVersion, exercises);
      if (!mounted) return const ProgramDaySaveOutcome.close();
      return saved
          ? const ProgramDaySaveOutcome.close()
          : const ProgramDaySaveOutcome.keepEditing();
    } on ApiException catch (error) {
      // _handleProgramEditFailure reads ref, which throws once disposed.
      if (!mounted) return const ProgramDaySaveOutcome.close();
      if (error.errorCode == 'program_changed' ||
          error.errorCode == 'coach_controlled') {
        await _handleProgramEditFailure(error);
        return const ProgramDaySaveOutcome.close();
      }
      return ProgramDaySaveOutcome.keepEditing(
        _programEditRefusalText(error, exercises),
      );
    } finally {
      if (mounted) setState(() => _editingProgramDay = false);
    }
  }

  String _programEditRefusalText(
    ApiException error,
    List<ProgramEditExerciseEntry> exercises,
  ) {
    final MayosCopy copy = displayCopyOf(context);
    final String reason = copy.failureMessage(mutationFailureMessage(error));
    final Object? position = error.serverDetails?['exercise_position'];
    if (position is int && position >= 0 && position < exercises.length) {
      return copy.programEditExerciseRefused(
        exercises[position].exercise.exerciseName,
        reason,
      );
    }
    return reason;
  }

  /// Returns false when the Player backs out of the volume warning.
  Future<bool> _submitProgramDayEdit(
    ProgramDay day,
    int expectedVersion,
    List<ProgramEditExerciseEntry> exercises,
  ) async {
    final api = ref.read(apiClientProvider);
    final List<Map<String, dynamic>> warnings = await api.previewProgramDay(
      dayName: day.dayName,
      weekOrder: day.weekOrder,
      dayOrder: day.dayOrder,
      expectedActiveVersion: expectedVersion,
      exercises: exercises,
    );
    if (!mounted) return false;
    if (warnings.isNotEmpty) {
      final MayosCopy copy = displayCopyOf(context);
      final bool saveAnyway = await showDialog<bool>(
            context: context,
            builder: (BuildContext context) => AlertDialog(
              title: Text(copy.programVolumeWarningTitle),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  for (final Map<String, dynamic> warning in warnings)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: Text(copy.programVolumeWarning(
                        '${warning['muscle'] ?? ''}',
                        (warning['weekly_sets'] as num?)?.toInt() ?? 0,
                        (warning['ceiling'] as num?)?.toInt() ?? 0,
                      )),
                    ),
                ],
              ),
              actions: <Widget>[
                TextButton(onPressed: () => Navigator.of(context).pop(false), child: Text(copy.cancel)),
                FilledButton(onPressed: () => Navigator.of(context).pop(true), child: Text(copy.saveProgramEditAnyway)),
              ],
            ),
          ) ??
          false;
      if (!saveAnyway || !mounted) return false;
    }
    final TrainingProgram updated = await api.editProgramDay(
              dayName: day.dayName,
              weekOrder: day.weekOrder,
              dayOrder: day.dayOrder,
              expectedActiveVersion: expectedVersion,
              exercises: exercises,
            );
    if (!mounted) return true;
    final String? accountId = _accountId;
    if (accountId != null) {
      unawaited(cacheActiveProgram(
        ref.read(workoutCacheStoreProvider),
        accountId,
        updated,
      ));
    }
    _updateProgram(updated, accountId, fromCache: false);
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(_snackBar(
        content: Text(displayCopyOf(context).programEditSaved),
      ));
    return true;
  }

  Future<void> _handleProgramEditFailure(ApiException error) async {
    if (error.errorCode != 'program_changed' &&
        error.errorCode != 'coach_controlled') {
      if (mounted) _showProgramEditError(error);
      return;
    }
    try {
      await _refreshAfterProgramEditRefusal(error);
    } on ApiException catch (refreshError) {
      if (mounted) _showProgramEditError(refreshError);
    }
  }

  Future<void> _refreshAfterProgramEditRefusal(ApiException error) async {
    final ProgramAuthorityRefresh refresh = await ProgramAuthorityRecovery(
      api: ref.read(apiClientProvider),
      cache: ref.read(workoutCacheStoreProvider),
      accountId: _accountId,
    ).refreshAfterRefusal(error);
    if (!mounted) return;
    _updateProgram(refresh.program, _accountId, fromCache: false);
    final String message = error.errorCode == 'program_changed'
        ? displayCopyOf(context).programEditChanged
        : displayCopyOf(context).programEditAuthorityChanged;
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(_snackBar(content: Text(message)));
  }

  void _showProgramEditError(ApiException error) {
    final FailureMessage failure = mutationFailureMessage(error);
    setState(() => _actionError = failure);
    ScaffoldMessenger.of(context).showSnackBar(
      _snackBar(content: Text(displayCopyOf(context).failureMessage(failure))),
    );
  }

  /// Opens the shared exercise screen with its Alternatives tab; "Swap this
  /// exercise" comes back here and runs the existing Substitute flow (#803).
  Future<void> _openExercise(ProgramDay day, ProgramExercise exercise) async {
    final ExerciseDetailResult? result = await openExerciseDetail(
      context,
      exercise.exerciseId,
      ExerciseDetailOptions(
        dayOrder: day.dayOrder,
        offer: ExerciseDetailOffer.swap,
      ),
    );
    if (result == ExerciseDetailResult.swap && mounted) {
      await _onSubstituteExercise(day, exercise);
    }
  }

  /// A message that sits above the pinned Log workout bar, never over it.
  SnackBar _snackBar({
    required Widget content,
    Duration duration = const Duration(seconds: 4),
    SnackBarAction? action,
  }) =>
      SnackBar(
        content: content,
        duration: duration,
        action: action,
        margin: const EdgeInsets.all(MayosSpacing.md) +
            EdgeInsets.only(
              bottom: _logWorkoutBarKey.currentContext?.size?.height ?? 0,
            ),
      );

  void _openDay(int week, int day, ProgramDay? next) => setState(() {
        _openedDay = (
          week: week,
          day: day,
          nextWeek: next?.weekOrder,
          nextDay: next?.dayOrder,
        );
      });

  /// Opens [week] on the next workout when it holds it, else on its first day.
  void _openWeek(TrainingProgram program, int week, ProgramDay? next) {
    final List<ProgramDay> days = _daysOfWeek(program, week);
    if (days.isEmpty) return;
    _openDay(
      week,
      next?.weekOrder == week ? next!.dayOrder : days.first.dayOrder,
      next,
    );
  }

  List<ProgramDay> _daysOfWeek(TrainingProgram program, int week) =>
      program.days.where((ProgramDay day) => day.weekOrder == week).toList()
        ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));

  ProgramDay? _dayToShow(TrainingProgram program, ProgramDay? next) {
    final opened = _openedDay;
    if (opened != null &&
        opened.nextWeek == next?.weekOrder &&
        opened.nextDay == next?.dayOrder) {
      for (final ProgramDay day in program.days) {
        if (day.weekOrder == opened.week && day.dayOrder == opened.day) {
          return day;
        }
      }
    }
    return next;
  }

  Widget _programDayHeading(TrainingProgram program, ProgramDay day) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosCopy copy = displayCopyOf(context);
    final bool onlyDay = _daysOfWeek(program, day.weekOrder).length == 1;
    final int sets = day.exercises.fold(
        0, (int total, ProgramExercise item) => total + item.targetSets);
    return Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: MayosSpacing.sm,
      runSpacing: MayosSpacing.xs,
      children: <Widget>[
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              onlyDay
                  ? day.dayName
                  : copy.dayHeading(day.dayOrder, day.dayName),
              key: const Key('program_day_heading'),
              style: MayosTypography.of(context)
                  .sectionHeading
                  .copyWith(color: c.textPrimary),
            ),
            Text(
              copy.programDayCounts(day.exercises.length, sets),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
          ],
        ),
        if (program.playerControlsProgram)
          TourTarget(
            id: 'whats_new_add_exercises',
            child: MayosButton(
              key: Key('program_edit_day_${day.dayOrder}'),
              label: copy.editDay,
              icon: Icons.edit_outlined,
              variant: MayosButtonVariant.secondary,
              expand: false,
              onPressed: _editingProgramDay || _substituting
                  ? null
                  : () => unawaited(_editProgramDay(day, program.version)),
            ),
          ),
      ],
    );
  }

  Widget _programDaySection(TrainingProgram program, ProgramDay day) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        ..._deloadBannerFor(day),
        if (day.hasWarmup)
          ProgramWarmupSection(
            count: day.warmupExercises.length,
            children: <Widget>[
              for (final WarmupExercise warmup in day.warmupExercises)
                _WarmupRow(warmup: warmup),
            ],
          ),
        for (final ProgramExercise exercise in day.exercises)
          _ExerciseRow(
            exercise: exercise,
            bestE1rmKg: _bestE1rmByExercise[exercise.exerciseId],
            showCoachNotes: program.isCoachPublished,
            onTap: () => unawaited(_openExercise(day, exercise)),
            onSubstitute: _substituting || _pickerBusy
                ? null
                : () => unawaited(_onSubstituteExercise(day, exercise)),
          ),
        if (day.hasCardio) ...<Widget>[
          _SectionLabel(displayCopyOf(context).cardio),
          _CardioRow(cardio: day.cardio!),
        ],
        if (TrainingStyleCopy.known(day.stretches)
            case final List<ProgramStretch> stretches
            when stretches.isNotEmpty) ...<Widget>[
          _SectionLabel(trainingStyleCopyOf(context).stretches),
          Padding(
            key: const ValueKey<String>('program.stretches'),
            padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
            child: Text(
              stretches
                  .map((ProgramStretch stretch) =>
                      trainingStyleCopyOf(context).muscle(stretch.muscle))
                  .join(' · '),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: MayosTheme.of(context).textSecondary),
            ),
          ),
        ],
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<int>(playerShellTabProvider, (int? previous, int next) {
      if (next == 1 && previous != 1) {
        unawaited(_refreshAssignment());
      }
    });
    ref.listen<PlayerAssignmentUpdate?>(playerAssignmentUpdateProvider,
        (_, PlayerAssignmentUpdate? update) {
      setState(() {
        _assignment = update?.assignment;
        _assignmentKnown = update != null;
      });
    });
    final PlayerProgramUpdate? programUpdate =
        ref.watch(playerProgramUpdateProvider);
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_loadError != null) {
      return _CenteredMessage(
        message: displayCopyOf(context).failureMessage(_loadError!),
        actionLabel: displayCopyOf(context).retry,
        onAction: _load,
      );
    }
    final bool hasSharedProgram =
        programUpdate != null && programUpdate.accountId == _accountId;
    final TrainingProgram? program =
        hasSharedProgram ? programUpdate.program : _program;
    final bool fromCache =
        hasSharedProgram ? programUpdate.fromCache : _fromCache;
    if (program == null) {
      if (_showPreparingProgram) {
        return RefreshIndicator(
          onRefresh: _load,
          child: ListView(
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  MayosSpacing.lg,
                  MayosSpacing.md,
                  MayosSpacing.lg,
                  0,
                ),
                child: _preparingProgramBanner(),
              ),
              SizedBox(
                height: MediaQuery.sizeOf(context).height * 0.6,
                child: _CenteredMessage(
                  message: displayCopyOf(context).noActiveProgramYet,
                  actionLabel: displayCopyOf(context).openAssistant,
                  onAction: () => context.push(chatPath),
                ),
              ),
            ],
          ),
        );
      }
      return _CenteredMessage(
        message: displayCopyOf(context).noActiveProgramYet,
        actionLabel: displayCopyOf(context).openAssistant,
        onAction: () => context.push(chatPath),
      );
    }
    final List<TrainedDay> trained = <TrainedDay>[
      if (_latestSession != null) TrainedDay.fromLatestSession(_latestSession!),
      for (final WorkoutDraft draft in ref.watch(draftSyncServiceProvider).drafts)
        TrainedDay.fromDraft(draft),
    ];
    final ProgramDay? nextWorkoutDay = selectNextDay(program, trained);
    final ProgramDay? shownDay = _dayToShow(program, nextWorkoutDay);
    final List<ProgramDay> weekDays = shownDay == null
        ? const <ProgramDay>[]
        : _daysOfWeek(program, shownDay.weekOrder);
    final bool isFinalWeek =
        program.weekCount > 1 && program.currentWeek == program.weekCount;
    final bool hybrid = program.trainingStyle == trainingStyleHybrid;
    final bool showFinalWeekMessage =
        isFinalWeek && !program.finalWeekCompleted;
    final bool showFinalWeekChoices =
        isFinalWeek && program.finalWeekCompleted && program.playerControlsProgram;
    final bool showWaitingForCoach =
        isFinalWeek && program.finalWeekCompleted && !program.playerControlsProgram;
    final MayosThemeExtension c = MayosTheme.of(context);
    // The style a Training style offer names; null for every other offer.
    final String? styleChange = switch (program.regenerationOfferReason) {
      'training_style_hybrid' => trainingStyleHybrid,
      'training_style_gym' => trainingStyleGym,
      _ => null,
    };
    final Widget programList = RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(MayosSpacing.lg, MayosSpacing.md,
            MayosSpacing.lg, MayosSpacing.xxl),
        children: <Widget>[
          for (final VolumeReview review in _volumeReviews)
            _VolumeReviewCard(
              review: review,
              busy: _decidingVolumeReview == review.reviewId,
              onAccept: () => _decideVolumeReview(review, true),
              onDismiss: () => _decideVolumeReview(review, false),
            ),
          if (_volumeReviews.isNotEmpty)
            const SizedBox(height: MayosSpacing.md),
          if (_showPreparingProgram) ...<Widget>[
            _preparingProgramBanner(),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (fromCache) ...<Widget>[
            const _SavedProgramNotice(),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (program.offerDesignRegeneration &&
              program.playerControlsProgram &&
              !fromCache) ...<Widget>[
            MayosCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    styleChange == null
                        ? displayCopyOf(context).regenerateProgramOfferTitle
                        : trainingStyleCopyOf(context).title,
                    key: const ValueKey<String>('program.design_offer'),
                    style: MayosTypography.of(context)
                        .sectionHeading
                        .copyWith(color: c.textPrimary),
                  ),
                  const SizedBox(height: MayosSpacing.xs),
                  Text(
                    switch (program.regenerationOfferReason) {
                      'focus_muscles_changed' =>
                        displayCopyOf(context).focusMusclesRegenerateOfferBody,
                      'training_experience_changed' =>
                        displayCopyOf(context).experienceRegenerateOfferBody,
                      'easier_start_finished' =>
                        displayCopyOf(context).easierStartFinishedOfferBody,
                      _ when styleChange != null =>
                        trainingStyleCopyOf(context).changed(styleChange),
                      _ => displayCopyOf(context).designV3RegenerateOfferBody,
                    },
                    style: MayosTypography.of(context)
                        .bodySecondary
                        .copyWith(color: c.textSecondary),
                  ),
                  const SizedBox(height: MayosSpacing.sm),
                  Wrap(
                    spacing: MayosSpacing.sm,
                    runSpacing: MayosSpacing.xs,
                    children: <Widget>[
                      MayosButton(
                        label: styleChange == null
                            ? displayCopyOf(context)
                                .regenerateProgramOfferAccept
                            : trainingStyleCopyOf(context).newProgram,
                        loading: _programActionBusy,
                        expand: false,
                        onPressed: _programActionBusy
                            ? null
                            : () => unawaited(_acceptProgramDesignOffer(
                                askFirst: styleChange == null)),
                      ),
                      MayosButton(
                        label: styleChange == null
                            ? displayCopyOf(context)
                                .regenerateProgramOfferDismiss
                            : trainingStyleCopyOf(context).keepThisOne,
                        variant: MayosButtonVariant.tertiary,
                        expand: false,
                        loading: _dismissingProgramDesignOffer,
                        onPressed: _programActionBusy ||
                                _dismissingProgramDesignOffer
                            ? null
                            : () => unawaited(_dismissProgramDesignOffer()),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (!fromCache && (program.cardioStep?.askStart ?? false)) ...<Widget>[
            CardioStartCard(
              onAnswer: _programActionBusy
                  ? null
                  : (String feel) => unawaited(_changeWalk(
                      (ApiClient api) => api.answerCardioStart(feel))),
            ),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (program.cardioStep?.change case final CardioStepChange change
              when !fromCache) ...<Widget>[
            CardioStepChangeCard(
              change: change,
              busy: _programActionBusy,
              onKeepOld: () => unawaited(_changeWalk(
                  (ApiClient api) => api.keepOldCardioStep(change.id))),
            ),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (_programChangeNotice?.programChangeSummary != null) ...<Widget>[
            ProgramChangeSummaryCard(
              summary: _programChangeNotice!.programChangeSummary!,
              onDismiss: _dismissingProgramChange ? null : _dismissProgramChange,
            ),
            const SizedBox(height: MayosSpacing.md),
          ],
          Row(children: <Widget>[
            Expanded(
              child: Text(
                program.programName,
                style: MayosTypography.of(context)
                    .pageHeading
                    .copyWith(color: c.textPrimary),
              ),
            ),
            if (hybrid) ...<Widget>[
              const SizedBox(width: MayosSpacing.sm),
              const _HybridLabel(),
            ],
          ]),
          const SizedBox(height: MayosSpacing.xs),
          Text(
            '${program.splitType} · ${displayCopyOf(context).programFrequency(program.weeklyFrequency)}',
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          ),
          if (hybrid) _HybridSummary(days: weekDays),
          if (program.sourceTemplateName != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              displayCopyOf(context)
                  .programFromTemplate(program.sourceTemplateName!),
              key: const Key('player_program_source_template'),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
          ],
          if (showFinalWeekMessage) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              displayCopyOf(context).programFinalWeek,
              key: const ValueKey<String>('program.final_week_message'),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
          ],
          if (program.isCoachPublished) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            _ProvenanceLabel(
              former: _assignmentKnown && _assignment == null,
            ),
          ],
          if (_actionError != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            MayosErrorText(
              displayCopyOf(context).failureMessage(_actionError!),
              style: MayosTypography.of(context).bodySecondary,
            ),
          ],
          const SizedBox(height: MayosSpacing.md),
          if (showWaitingForCoach)
            MayosCard(
              child: Text(
                displayCopyOf(context).waitingForCoachNextBlock,
                key: const ValueKey<String>('program.waiting_for_coach'),
                style: MayosTypography.of(context)
                    .bodySecondary
                    .copyWith(color: c.textSecondary),
              ),
            )
          else if (showFinalWeekChoices)
            MayosCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    displayCopyOf(context).programBlockCompleteChooseNext,
                    key: const ValueKey<String>('program.final_week_choices'),
                    style: MayosTypography.of(context)
                        .bodySecondary
                        .copyWith(color: c.textSecondary),
                  ),
                  const SizedBox(height: MayosSpacing.sm),
                  MayosButton(
                    label: displayCopyOf(context).repeatFromWeekOne,
                    loading: _programActionBusy,
                    expand: false,
                    onPressed: _programActionBusy || fromCache || program.version == null
                        ? null
                        : () => unawaited(_repeatProgramFromWeekOne(program)),
                  ),
                  const SizedBox(height: MayosSpacing.xs),
                  MayosButton(
                    label: displayCopyOf(context).generateNewProgram,
                    variant: MayosButtonVariant.tertiary,
                    loading: _programActionBusy,
                    expand: false,
                    onPressed: _programActionBusy || fromCache
                        ? null
                        : () => unawaited(_generateNewProgram()),
                  ),
                ],
              ),
            ),
          if (shownDay != null) ...<Widget>[
            if (showWaitingForCoach || showFinalWeekChoices)
              const SizedBox(height: MayosSpacing.md),
            // The Tour points at the day picker and heading, not at the whole
            // day, which can be taller than the screen.
            TourTarget(
              id: 'program',
              child: Column(
                key: ValueKey<String>(
                    'program_day_${shownDay.weekOrder}_${shownDay.dayOrder}'),
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  if (program.weekCount > 1)
                    ProgramWeekPicker(
                      weeks: program.weeks,
                      selectedWeekOrder: shownDay.weekOrder,
                      onSelected: (int week) =>
                          _openWeek(program, week, nextWorkoutDay),
                    ),
                  if (weekDays.length > 1) ...<Widget>[
                    if (program.weekCount > 1)
                      const SizedBox(height: MayosSpacing.sm),
                    TourTarget(
                      id: 'program_days',
                      child: ProgramDayButtons(
                        days: weekDays,
                        selectedDayOrder: shownDay.dayOrder,
                        nextDayOrder:
                            nextWorkoutDay?.weekOrder == shownDay.weekOrder
                                ? nextWorkoutDay?.dayOrder
                                : null,
                        doneDayOrders: doneDayOrders(
                          program,
                          shownDay.weekOrder,
                          trained,
                          ref.watch(clockProvider)(),
                        ),
                        onSelected: (int day) =>
                            _openDay(shownDay.weekOrder, day, nextWorkoutDay),
                      ),
                    ),
                  ],
                  if (program.weekCount > 1 || weekDays.length > 1)
                    const SizedBox(height: MayosSpacing.sm),
                  _programDayHeading(program, shownDay),
                ],
              ),
            ),
            const SizedBox(height: MayosSpacing.xs),
            KeyedSubtree(
              key: ValueKey<String>(
                  'program_day_section_${shownDay.weekOrder}_${shownDay.dayOrder}'),
              child: _programDaySection(program, shownDay),
            ),
          ],
          if (!showWaitingForCoach && !showFinalWeekChoices) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            if (program.playerControlsProgram)
              ProgramAuthorityLine(
                message:
                    displayCopyOf(context).wantDifferentProgramAskAssistant,
                onTap: () => context.push(chatPath),
              )
            else
              ProgramAuthorityLine(
                message: displayCopyOf(context).coachManagesProgram,
                actionLabel: assignmentCopyOf(context).requestChange,
                onTap: _requestingProgramChange ? null : _requestProgramChange,
              ),
          ],
        ],
      ),
    );
    if (shownDay == null) return programList;
    return Column(
      children: <Widget>[
        Expanded(child: programList),
        DecoratedBox(
          key: _logWorkoutBarKey,
          decoration: BoxDecoration(
            color: c.canvas,
            border: Border(top: BorderSide(color: c.border)),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: MayosSpacing.lg,
              vertical: MayosSpacing.xs,
            ),
            child: MayosButton(
              label: displayCopyOf(context).logWorkout,
              icon: Icons.edit_note,
              onPressed: () {
                // Runs the Resume/Discard guard and creates the workout before
                // routing to the logger (#123).
                startWorkoutFromDay(
                  context,
                  ref,
                  day: shownDay,
                  programVersion: program.version,
                  programWeekCount: program.weekCount,
                  asksCardioFeel: program.cardioStep != null,
                );
              },
            ),
          ),
        ),
      ],
    );
  }
}

class _DesignOfferWeakPointsDialog extends StatefulWidget {
  const _DesignOfferWeakPointsDialog({required this.female, this.existing});

  final bool female;
  final List<Map<String, String>>? existing;

  @override
  State<_DesignOfferWeakPointsDialog> createState() =>
      _DesignOfferWeakPointsDialogState();
}

class _DesignOfferWeakPointsDialogState
    extends State<_DesignOfferWeakPointsDialog> {
  static const List<String> _muscles = <String>[
    'chest', 'upper_chest', 'lats', 'shoulders', 'side_delts', 'rear_delts', 'traps', 'biceps',
    'triceps', 'forearms', 'quads', 'hamstrings', 'glutes', 'adductors',
    'calves', 'abs',
  ];
  late final List<String> _selected = widget.existing?.map(
        (Map<String, String> point) => point['muscle'] ?? '',
      ).where((String muscle) => muscle.isNotEmpty).toList() ??
      (widget.female ? <String>['glutes'] : <String>[]);

  @override
  Widget build(BuildContext context) {
    final MayosCopy copy = MayosCopy(Localizations.localeOf(context).languageCode);
    return AlertDialog(
      title: Text(displayCopyOf(context).weakPointStepTitle),
      content: SingleChildScrollView(
        child: Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs,
          children: <Widget>[
            for (final String muscle in _muscles)
              FilterChip(
                key: ValueKey<String>('design_offer_weak_point_$muscle'),
                label: Text(copy.weakPointMuscle(muscle)),
                selected: _selected.contains(muscle),
                onSelected: (bool value) => setState(() {
                  if (value && _selected.length < 2) _selected.add(muscle);
                  if (!value) _selected.remove(muscle);
                }),
              ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop((
            skipped: true,
            weakPoints: <Map<String, String>>[],
          )),
          child: Text(displayCopyOf(context).skipWeakPoints)),
        FilledButton(
          onPressed: () => Navigator.of(context).pop((
            skipped: false,
            weakPoints: _selected.map((String muscle) => <String, String>{
              'muscle': muscle,
              'source': widget.existing?.firstWhere(
                    (Map<String, String> point) => point['muscle'] == muscle,
                    orElse: () => <String, String>{},
                  )['source'] ??
                  (muscle == 'glutes' && widget.female &&
                          widget.existing == null
                      ? 'default'
                      : 'named'),
            }).toList(growable: false),
          )),
          child: Text(displayCopyOf(context).regenerateProgramOfferAccept),
        ),
      ],
    );
  }
}

/// A centered message with an optional action, used for the load-failure and
/// no-program states.
class _CenteredMessage extends StatelessWidget {
  const _CenteredMessage({
    required this.message,
    this.actionLabel,
    this.onAction,
  });

  final String message;
  final String? actionLabel;
  final VoidCallback? onAction;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(
              message,
              textAlign: TextAlign.center,
              style: MayosTypography.of(context).body.copyWith(color: c.textPrimary),
            ),
            if (actionLabel != null) ...<Widget>[
              const SizedBox(height: MayosSpacing.lg),
              MayosButton(
                label: actionLabel!,
                expand: false,
                onPressed: onAction,
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _ProvenanceLabel extends StatelessWidget {
  const _ProvenanceLabel({required this.former});

  final bool former;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Row(
      children: <Widget>[
        Icon(
          former ? Icons.person_off_outlined : Icons.verified_user_outlined,
          size: 16,
          color: former ? c.textMuted : c.textSecondary,
        ),
        const SizedBox(width: MayosSpacing.xxs),
        Text(
          former
              ? displayCopyOf(context).formerCoach
              : displayCopyOf(context).publishedByCoach,
          style: MayosTypography.of(context).caption.copyWith(
            color: former ? c.textMuted : c.textSecondary,
          ),
        ),
      ],
    );
  }
}

/// One tappable working-set row: exercise name, prescription, and warm-up/rest,
/// opening the read-only exercise detail.
class _ExerciseRow extends StatelessWidget {
  const _ExerciseRow({
    required this.exercise,
    required this.bestE1rmKg,
    required this.showCoachNotes,
    required this.onTap,
    required this.onSubstitute,
  });

  final ProgramExercise exercise;
  final double? bestE1rmKg;
  final bool showCoachNotes;
  final VoidCallback onTap;
  final VoidCallback? onSubstitute;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return InkWell(
      onTap: exercise.isCoachExercise ? null : onTap,
      borderRadius: MayosRadii.smallRadius,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: MayosSpacing.sm),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    exercise.exerciseName,
                    style: MayosTypography.of(context).exerciseTitle.copyWith(
                      color: c.textPrimary,
                    ),
                  ),
                  if (exercise.focusExtra != null)
                    FocusExtraTag(extra: exercise.focusExtra!),
                  if (exercise.isCoachExercise)
                    _CoachExerciseDetails(exercise: exercise),
                  const SizedBox(height: 2),
                  Wrap(
                    spacing: MayosSpacing.xs,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: <Widget>[
                      Directionality(
                        textDirection: TextDirection.ltr,
                        child: Text(
                          <String>[
                            exercise.prescriptionFor(
                              amrapLabel: displayCopyOf(context).amrapLabel,
                            ),
                            if (exercise.load != null)
                              displayCopyOf(context).programLoadLine(
                                exercise.load!.kind,
                                exercise.load!.value,
                                estimatedKg: exercise.load!
                                    .suggestedWeightKg(bestE1rmKg),
                              ),
                          ].join(' · '),
                          style: MayosTypography.of(context)
                              .bodySecondary
                              .copyWith(color: c.textSecondary),
                        ),
                      ),
                      Text(
                        <String>[
                          if (exercise.hasWarmupSets)
                            displayCopyOf(context)
                                .warmupSetCount(exercise.warmupSets),
                          displayCopyOf(context)
                              .restTime(exercise.restSecondsOrDefault),
                        ].join(' · '),
                        style: MayosTypography.of(context)
                            .caption
                            .copyWith(color: c.textMuted),
                      ),
                    ],
                  ),
                  if (exercise.suggestedSubstitutes.isNotEmpty) ...<Widget>[
                    const SizedBox(height: 2),
                    Text(
                      displayCopyOf(context).suggestedSubstitutesFor(exercise
                          .suggestedSubstitutes
                          .map((SuggestedSubstitute item) => item.exerciseName)
                          .join(', ')),
                      style:
                          MayosTypography.of(context).caption.copyWith(color: c.textMuted),
                    ),
                  ],
                  if (exercise.tempo != null && exercise.tempo!.isNotEmpty) ...<Widget>[
                    const SizedBox(height: 2),
                    Text(
                      workoutCopyOf(context).tempoCue(exercise.tempo!),
                      style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
                    ),
                  ],
                  if (showCoachNotes && exercise.hasNotes) ...<Widget>[
                    const SizedBox(height: 2),
                    Text(
                      exercise.notes!,
                      style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: MayosSpacing.xs),
            PopupMenuButton<String>(
              tooltip: displayCopyOf(context)
                  .moreActionsForExercise(exercise.exerciseName),
              enabled: onSubstitute != null,
              onSelected: (String value) {
                if (value == 'substitute') onSubstitute?.call();
              },
              itemBuilder: (BuildContext context) => <PopupMenuEntry<String>>[
                PopupMenuItem<String>(
                  value: 'substitute',
                  height: kMayosMinTapTarget,
                  child: Text(displayCopyOf(context).substituteExercise),
                ),
              ],
              icon: Icon(Icons.more_vert, color: c.textMuted),
            ),
          ],
        ),
      ),
    );
  }
}

class _CoachExerciseDetails extends StatelessWidget {
  const _CoachExerciseDetails({required this.exercise});

  final ProgramExercise exercise;

  @override
  Widget build(BuildContext context) => Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (exercise.note?.trim().isNotEmpty == true) ...<Widget>[
            const SizedBox(height: MayosSpacing.xxs),
            Text(
              exercise.note!,
              style: MayosTypography.of(context).bodySecondary.copyWith(
                color: MayosTheme.of(context).textSecondary,
              ),
            ),
          ],
          if (exercise.videoUrl?.trim().isNotEmpty == true)
            _CoachExerciseVideoLink(
              exerciseId: exercise.exerciseId,
              videoUrl: exercise.videoUrl!,
            ),
        ],
      );
}

class _CoachExerciseVideoLink extends ConsumerWidget {
  const _CoachExerciseVideoLink({
    required this.exerciseId,
    required this.videoUrl,
  });

  final String exerciseId;
  final String videoUrl;

  @override
  Widget build(BuildContext context, WidgetRef ref) => TextButton.icon(
        key: Key('coach_exercise_video_$exerciseId'),
        onPressed: () => _openVideo(context, ref),
        icon: const Icon(Icons.open_in_new, size: 16),
        label: Text(displayCopyOf(context).watchExerciseVideo),
      );

  Future<void> _openVideo(BuildContext context, WidgetRef ref) async {
    final bool opened =
        await ref.read(externalUrlLauncherProvider)(videoUrl);
    if (!opened && context.mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(displayCopyOf(context).unavailableLink)),
      );
    }
  }
}

class _WarmupRow extends StatelessWidget {
  const _WarmupRow({required this.warmup});

  final WarmupExercise warmup;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    // ExpansionTile centres its children, so a shrink-wrapping row must be
    // explicitly aligned to the leading edge and sit flush with the section label and the
    // working-set rows.
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
              warmup.exerciseName,
              style: MayosTypography.of(context).body.copyWith(color: c.textPrimary),
            ),
            const SizedBox(height: 2),
            Text(
              displayCopyOf(context).warmupPrescription(
                warmup.sets,
                warmup.reps,
                warmup.restSeconds,
              ),
              style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
            ),
            if (warmup.hasNotes) ...<Widget>[
              const SizedBox(height: 2),
              Text(
                warmup.notes!,
                style: MayosTypography.of(context).bodySecondary
                    .copyWith(color: c.textSecondary),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _CardioRow extends StatelessWidget {
  const _CardioRow({required this.cardio});

  final ProgramCardio cardio;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Icon(Icons.directions_run, size: 16, color: c.textMuted),
          const SizedBox(width: MayosSpacing.xs),
          Expanded(
            child: FirstStrongDirection(
              text: cardio.display(displayCopyOf(context)),
              child: Text(
                cardio.display(displayCopyOf(context)),
                style: MayosTypography.of(context).bodySecondary
                    .copyWith(color: c.textSecondary),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _VolumeReviewCard extends StatelessWidget {
  const _VolumeReviewCard({
    required this.review,
    required this.busy,
    required this.onAccept,
    required this.onDismiss,
  });

  final VolumeReview review;
  final bool busy;
  final VoidCallback onAccept;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final copy = displayCopyOf(context);
    return MayosCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(copy.volumeReview,
              style: MayosTypography.of(context).sectionHeading),
          for (final VolumeReviewMuscle item in review.muscles) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            Text(item.setDelta == 0
                ? copy.primaryMuscleLabel(item.muscle)
                : '${copy.primaryMuscleLabel(item.muscle)} · ${copy.volumeReviewChange(item.setDelta)}',
                style: MayosTypography.of(context).exerciseTitle),
            const SizedBox(height: MayosSpacing.xxs),
            FirstStrongDirection(
              text: copy.volumeReviewReason(
                  item.verdict, copy.primaryMuscleLabel(item.muscle)),
              child: Text(
                  copy.volumeReviewReason(
                      item.verdict, copy.primaryMuscleLabel(item.muscle)),
                  style: MayosTypography.of(context).bodySecondary),
            ),
          ],
          for (final VolumeReviewWaitingMuscle item in review.waiting) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            Text(copy.primaryMuscleLabel(item.muscle),
                style: MayosTypography.of(context).exerciseTitle),
            const SizedBox(height: MayosSpacing.xxs),
            FirstStrongDirection(
              text: copy.volumeReviewWaiting(
                  copy.primaryMuscleLabel(item.muscle), item.checkOn),
              child: Text(
                  copy.volumeReviewWaiting(
                      copy.primaryMuscleLabel(item.muscle), item.checkOn),
                  style: MayosTypography.of(context).bodySecondary),
            ),
          ],
          const SizedBox(height: MayosSpacing.md),
          Wrap(
            spacing: MayosSpacing.sm,
            runSpacing: MayosSpacing.xs,
            children: <Widget>[
              if (review.status == 'pending')
                TextButton(onPressed: busy ? null : onAccept, child: Text(copy.acceptVolumeReview)),
              TextButton(onPressed: busy ? null : onDismiss, child: Text(copy.dismissVolumeReview)),
            ],
          ),
        ],
      ),
    );
  }
}

class _SavedProgramNotice extends StatelessWidget {
  const _SavedProgramNotice();

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.md, vertical: MayosSpacing.sm),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: c.border),
      ),
      child: Row(
        children: <Widget>[
          Icon(Icons.history, size: 18, color: c.textSecondary),
          const SizedBox(width: MayosSpacing.xs),
          Expanded(
            child: Text(
              displayCopyOf(context).savedProgramBanner,
              style: MayosTypography.of(context).bodySecondary.copyWith(
                color: c.textSecondary,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding:
          const EdgeInsets.only(top: MayosSpacing.md, bottom: MayosSpacing.xxs),
      child: Align(
        alignment: AlignmentDirectional.centerStart,
        child: Text(
          text,
          style: MayosTypography.of(context).caption.copyWith(
            color: c.textMuted,
            letterSpacing: 0.6,
          ),
        ),
      ),
    );
  }
}

class _HybridLabel extends StatelessWidget {
  const _HybridLabel();

  @override
  Widget build(BuildContext context) {
    final Color color = MayosTheme.of(context).textPrimary;
    return Container(
      key: const ValueKey<String>('program.hybrid'),
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.sm, vertical: MayosSpacing.xs),
      decoration: ShapeDecoration(
          shape: StadiumBorder(side: BorderSide(color: color))),
      child: Text(trainingStyleCopyOf(context).style(trainingStyleHybrid),
          style:
              MayosTypography.of(context).bodySecondary.copyWith(color: color)),
    );
  }
}

/// What Hybrid adds to this week: its cardio days and the stretches (#1380).
class _HybridSummary extends StatelessWidget {
  const _HybridSummary({required this.days});

  final List<ProgramDay> days;

  @override
  Widget build(BuildContext context) {
    final TrainingStyleCopy copy = trainingStyleCopyOf(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final int cardioDays = days.where((ProgramDay day) => day.hasCardio).length;
    final List<(String, String)> facts = <(String, String)>[
      if (cardioDays > 0)
        (displayCopyOf(context).cardio, copy.cardioDaysAWeek(cardioDays)),
      if (days.any((ProgramDay day) =>
          TrainingStyleCopy.known(day.stretches).isNotEmpty))
        (copy.stretches, copy.afterEachWorkout),
    ];
    if (facts.isEmpty) return const SizedBox.shrink();
    return Padding(
      key: const ValueKey<String>('program.hybrid_summary'),
      padding: const EdgeInsets.only(top: MayosSpacing.sm),
      child: MayosCard(
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            for (final (String label, String value) in facts)
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(label,
                        style: type.bodySecondary
                            .copyWith(color: colors.textSecondary)),
                    Text(value,
                        style: type.body.copyWith(color: colors.textPrimary)),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}
