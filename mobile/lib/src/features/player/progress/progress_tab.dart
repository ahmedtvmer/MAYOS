import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/feature_copy_context.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/api_client.dart';
import '../../../core/refetch_on_reconnect.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/effort.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_section_header.dart';
import '../../../core/ui/mayos_segmented_control.dart';
import '../../../core/ui/first_strong_direction.dart';
import '../../../core/workout_equipment.dart';
import '../../../core/weight_limits.dart';
import '../../../providers.dart';
import '../tour/tab_guide_controller.dart';
import '../tour/tour_targets.dart';
import '../../../router.dart';
import '../exercise/exercise_detail_screen.dart';
import 'body_composition_section.dart';
import 'progress_chart.dart';

/// The player Progress tab (#48).
///
/// Every figure is derived from the persisted training ledger:
/// * **Strength** charts the per-session estimated 1RM (kg) from
///   `GET /dashboard/exercises/{id}/history` for an exercise the player has
///   actually logged (`GET /dashboard/exercises`).
/// * **Volume** charts weighted working sets per muscle over a real 7/28/90 day
///   window from `GET /dashboard/volume?days=N`.
///
/// There is no Overview tab: no endpoint provides a real session/PR summary
/// (and no fabricated percentage or readiness value is ever shown).
class ProgressTab extends ConsumerStatefulWidget {
  const ProgressTab({super.key});

  @override
  ConsumerState<ProgressTab> createState() => _ProgressTabState();
}

class _ProgressTabState extends ConsumerState<ProgressTab>
    with RefetchOnReconnect<ProgressTab> {
  @override
  Future<void> refreshAfterReconnect() => _load(quiet: true);

  static const List<int> _volumePeriods = <int>[7, 28, 90];

  bool _loading = true;
  FailureMessage? _loadError;

  /// A non-fatal refresh failure: the last loaded data stays visible with a
  /// quiet notice (honest offline behaviour) instead of blanking the screen.
  FailureMessage? _notice;

  List<LoggedExercise> _exercises = const <LoggedExercise>[];
  String? _selectedExerciseId;
  ExerciseHistory? _history;
  FailureMessage? _historyError;
  bool _historyLoading = false;

  Map<String, double> _volume = const <String, double>{};
  FailureMessage? _volumeError;
  bool _volumeLoading = false;
  int _volumeDays = 7;

  WeightTrendResult? _weightTrend;
  FailureMessage? _weightError;
  bool _weightLoading = true;
  bool _weightSaving = false;
  String? _weightNotice;

  List<CheckpointReviewListItem> _checkpointReviews =
      const <CheckpointReviewListItem>[];
  FailureMessage? _checkpointError;
  bool _checkpointLoading = true;

  int? _selectedPoint;
  String _section = 'strength';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _loadCheckpoints() async {
    setState(() {
      _checkpointLoading = true;
      _checkpointError = null;
    });
    try {
      final List<CheckpointReviewListItem> reviews =
          await ref.read(apiClientProvider).checkpointReviews();
      if (!mounted) return;
      ref.read(pendingCheckpointReviewProvider.notifier).state = reviews
          .where((CheckpointReviewListItem review) => !review.opened)
          .map((CheckpointReviewListItem review) => review.checkpoint)
          .firstOrNull;
      setState(() {
        _checkpointReviews = reviews;
        _checkpointLoading = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _checkpointError = apiFailureMessage(error);
        _checkpointLoading = false;
      });
    }
  }

  /// [quiet] refreshes loaded progress in place, without the spinner (#894).
  Future<void> _load({bool quiet = false}) async {
    setState(() {
      _loading = !quiet || _exercises.isEmpty;
      _loadError = null;
      _notice = null;
    });
    // Read providers before any await: the tab can close while this loads, and
    // `ref` must not be used after that (Sentry MAYOS-APP-1, build +5).
    final ApiClient api = ref.read(apiClientProvider);
    await Future.wait<void>(<Future<void>>[
      _loadCheckpoints(),
      _loadWeightTrend(),
    ]);
    if (!mounted) return;
    final List<LoggedExercise> exercises;
    try {
      exercises = await api.loggedExercises();
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        if (_exercises.isNotEmpty) {
          _notice = apiFailureMessage(error);
        } else {
          _loadError = apiFailureMessage(error);
        }
      });
      return;
    }
    if (!mounted) return;
    final String? selected = exercises.any(
      (LoggedExercise e) => e.id == _selectedExerciseId,
    )
        ? _selectedExerciseId
        : (exercises.isEmpty ? null : exercises.first.id);
    setState(() {
      _exercises = exercises;
      _selectedExerciseId = selected;
      _selectedPoint = null;
      _loading = false;
    });
    await Future.wait<void>(<Future<void>>[
      if (selected != null) _loadHistory(selected),
      _loadVolume(_volumeDays),
    ]);
  }

  Future<void> _loadHistory(String exerciseId) async {
    setState(() {
      _historyLoading = true;
      _historyError = null;
      _selectedPoint = null;
    });
    try {
      final ExerciseHistory history =
          await ref.read(apiClientProvider).exerciseHistory(exerciseId);
      if (!mounted || _selectedExerciseId != exerciseId) return;
      setState(() {
        _history = history;
        _historyLoading = false;
      });
    } on ApiException catch (error) {
      if (!mounted || _selectedExerciseId != exerciseId) return;
      setState(() {
        _historyError = apiFailureMessage(error);
        _historyLoading = false;
      });
    }
  }

  Future<void> _loadVolume(int days) async {
    setState(() {
      _volumeLoading = true;
      _volumeError = null;
    });
    try {
      final Map<String, double> volume =
          await ref.read(apiClientProvider).volume(days: days);
      if (!mounted || _volumeDays != days) return;
      setState(() {
        _volume = volume;
        _volumeLoading = false;
      });
    } on ApiException catch (error) {
      if (!mounted || _volumeDays != days) return;
      setState(() {
        _volumeError = apiFailureMessage(error);
        _volumeLoading = false;
      });
    }
  }

  Future<void> _loadWeightTrend() async {
    setState(() {
      _weightLoading = true;
      _weightError = null;
    });
    try {
      final WeightTrendResult trend =
          await ref.read(apiClientProvider).weightTrend(weeks: 26);
      if (!mounted) return;
      setState(() {
        _weightTrend = trend;
        _weightLoading = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _weightError = apiFailureMessage(error);
        _weightLoading = false;
      });
    }
  }

  Future<void> _addWeightEntry() async {
    final double? initial = _weightTrend?.points.isNotEmpty == true
        ? _weightTrend!.points.last.weightKg
        : null;
    final double? weight = await showDialog<double>(
      context: context,
      builder: (BuildContext context) => _WeightEntryDialog(
        copy: displayCopyOf(context),
        initialWeight: initial,
      ),
    );
    if (weight == null || !mounted) return;
    setState(() {
      _weightSaving = true;
      _weightNotice = null;
      _weightError = null;
    });
    try {
      final WeightEntryResult entry =
          await ref.read(apiClientProvider).recordWeight(weightKg: weight);
      await _loadWeightTrend();
      if (!mounted) return;
      setState(() {
        _weightSaving = false;
        _weightNotice = displayCopyOf(context).weightEntrySaved(entry.entryDate);
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _weightSaving = false;
        _weightError = mutationFailureMessage(error);
      });
    }
  }

  void _selectExercise(String exerciseId) {
    setState(() {
      _selectedExerciseId = exerciseId;
      _history = null;
    });
    _loadHistory(exerciseId);
  }

  void _selectPeriod(int days) {
    if (days == _volumeDays) return;
    setState(() => _volumeDays = days);
    _loadVolume(days);
  }

  void _goToProgram() {
    ref.read(playerShellTabProvider.notifier).state =
        PlayerShellTab.program.index;
  }

  @override
  Widget build(BuildContext context) {
    // A first-visit guide opens the section its next spot is in (#1359).
    ref.listen<String?>(guideProgressSectionProvider, (_, String? section) {
      if (section == null) return;
      setState(() => _section = section);
      ref.read(guideProgressSectionProvider.notifier).state = null;
    });
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_loadError != null) {
      return _ErrorView(
        message: displayCopyOf(context).failureMessage(_loadError!),
        onRetry: _load,
      );
    }
    final MayosThemeExtension c = MayosTheme.of(context);
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(MayosSpacing.lg, MayosSpacing.md,
            MayosSpacing.lg, MayosSpacing.xxl),
        children: <Widget>[
          TourTarget(
            id: 'progress',
            child: Text(
              displayCopyOf(context).progress,
              style: MayosTypography.of(context).display.copyWith(
                fontSize: 34,
                color: c.textPrimary,
              ),
            ),
          ),
          const SizedBox(height: MayosSpacing.lg),
          MayosSectionHeader(title: displayCopyOf(context).checkpoints),
          if (_checkpointLoading)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: MayosSpacing.md),
              child: Center(child: CircularProgressIndicator()),
            )
          else if (_checkpointError != null)
            _InlineError(
              message: displayCopyOf(context).failureMessage(_checkpointError!),
              onRetry: _loadCheckpoints,
            )
          else if (_checkpointReviews.isEmpty)
            Text(
              displayCopyOf(context).noCheckpointsYet,
              style: MayosTypography.of(context).bodySecondary
                  .copyWith(color: c.textSecondary),
            )
          else
            for (final CheckpointReviewListItem review in _checkpointReviews)
              ListTile(
                key: ValueKey<String>(
                    'progress.checkpoint.${review.checkpoint}'),
                contentPadding: EdgeInsets.zero,
                title: Text(
                  '${displayCopyOf(context).checkpointLabel} ${review.checkpoint}',
                  textDirection: TextDirection.ltr,
                  textAlign: TextAlign.end,
                ),
                subtitle: Text(
                  '${review.periodStart} – ${review.periodEnd}',
                  textDirection: TextDirection.ltr,
                  textAlign: TextAlign.end,
                ),
                trailing: const Icon(Icons.chevron_right),
                onTap: () =>
                    context.push('$checkpointReviewPath/${review.checkpoint}'),
              ),
          const SizedBox(height: MayosSpacing.lg),
          if (_notice != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            _InlineNotice(
                message: displayCopyOf(context).failureMessage(_notice!)),
          ],
          const SizedBox(height: MayosSpacing.lg),
          MayosSegmentedControl<String>(
            segments: <MayosSegment<String>>[
              MayosSegment<String>(
                  value: 'strength', label: displayCopyOf(context).strength),
              MayosSegment<String>(
                  value: 'volume', label: displayCopyOf(context).volume),
              MayosSegment<String>(
                  value: 'weight', label: displayCopyOf(context).bodyWeight),
            ],
            selected: _section,
            onChanged: (String value) => setState(() => _section = value),
          ),
          const SizedBox(height: MayosSpacing.xl),
          if (_section == 'weight') ...<Widget>[
            _WeightSection(
              trend: _weightTrend,
              loading: _weightLoading,
              saving: _weightSaving,
              error: _weightError == null
                  ? null
                  : displayCopyOf(context).failureMessage(_weightError!),
              notice: _weightNotice,
              onAddWeight: _addWeightEntry,
              onRetry: _loadWeightTrend,
            ),
            const SizedBox(height: MayosSpacing.xl),
            // Confirmed body composition tests and their trend (#901).
            const BodyCompositionSection(),
          ]
          else if (_section == 'volume')
            _VolumeSection(
              volume: _volume,
              days: _volumeDays,
              periods: _volumePeriods,
              loading: _volumeLoading,
              error: _volumeError == null
                  ? null
                  : displayCopyOf(context).failureMessage(_volumeError!),
              onPeriod: _selectPeriod,
              onRetry: () => _loadVolume(_volumeDays),
            )
          else
            TourTarget(
              id: 'guide_charts',
              child: _exercises.isEmpty
                ? _NoHistoryState(onGoToProgram: _goToProgram)
                : _StrengthSection(
                    exercises: _exercises,
                    selectedId: _selectedExerciseId,
                    history: _history,
                    loading: _historyLoading,
                    error: _historyError == null
                        ? null
                        : displayCopyOf(context)
                            .failureMessage(_historyError!),
                    selectedPoint: _selectedPoint,
                    onSelectExercise: _selectExercise,
                    onSelectPoint: (int index) =>
                        setState(() => _selectedPoint = index),
                    onRetry: () {
                      final String? id = _selectedExerciseId;
                      if (id != null) _loadHistory(id);
                    },
                  ),
            ),
        ],
      ),
    );
  }
}

class _WeightSection extends StatelessWidget {
  const _WeightSection({
    required this.trend,
    required this.loading,
    required this.saving,
    required this.error,
    required this.notice,
    required this.onAddWeight,
    required this.onRetry,
  });

  final WeightTrendResult? trend;
  final bool loading;
  final bool saving;
  final String? error;
  final String? notice;
  final VoidCallback onAddWeight;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosCopy copy = displayCopyOf(context);
    final MayosThemeExtension c = MayosTheme.of(context);
    final List<WeightTrendPoint> points =
        trend?.points ?? const <WeightTrendPoint>[];
    final double? target = trend?.targetWeightKg;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosSectionHeader(title: copy.bodyWeight),
        if (loading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: MayosSpacing.xl),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (error != null)
          _InlineError(message: error!, onRetry: onRetry)
        else if (points.isEmpty)
          Padding(
            padding: const EdgeInsets.only(bottom: MayosSpacing.md),
            child: Text(
              copy.weightHistoryEmpty,
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
          )
        else ...<Widget>[
          if (target != null) ...<Widget>[
            Text(
              copy.targetWeightLabel(_formatWeight(target)),
              key: const Key('progress.weight_target'),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
            const SizedBox(height: MayosSpacing.xs),
          ],
          MayosCard(
            padding: const EdgeInsets.fromLTRB(
                MayosSpacing.xs, MayosSpacing.md, MayosSpacing.sm, MayosSpacing.xs),
            child: ProgressLineChart(
              key: const Key('progress.weight_chart'),
              points: <ProgressChartPoint>[
                for (final WeightTrendPoint point in points)
                  ProgressChartPoint(date: point.date, value: point.weightKg),
              ],
              metricLabel: copy.bodyWeight,
              unit: 'kg',
              label: copy.bodyWeight,
              copy: copy,
              referenceValue: target,
              referenceLabel: target == null ? null : copy.targetWeight,
            ),
          ),
        ],
        if (notice != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          Text(notice!, style: MayosTypography.of(context).bodySecondary),
        ],
        const SizedBox(height: MayosSpacing.md),
        TourTarget(
          id: 'guide_weight',
          child: OutlinedButton.icon(
            key: const Key('progress.add_weight'),
            onPressed: saving ? null : onAddWeight,
            icon: const Icon(Icons.monitor_weight_outlined),
            label: Text(copy.addWeightEntry),
          ),
        ),
      ],
    );
  }
}

class _WeightEntryDialog extends StatefulWidget {
  const _WeightEntryDialog({required this.copy, this.initialWeight});

  final MayosCopy copy;
  final double? initialWeight;

  @override
  State<_WeightEntryDialog> createState() => _WeightEntryDialogState();
}

class _WeightEntryDialogState extends State<_WeightEntryDialog> {
  late final TextEditingController _controller = TextEditingController(
    text: widget.initialWeight == null ? '' : _formatWeight(widget.initialWeight!),
  );
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    final double? value = double.tryParse(_controller.text.trim());
    if (value == null ||
        value < minimumPlayerWeightKg ||
        value > maximumPlayerWeightKg) {
      setState(() => _error = widget.copy.weightRange(
            _formatWeight(minimumPlayerWeightKg),
            _formatWeight(maximumPlayerWeightKg),
          ));
      return;
    }
    Navigator.of(context).pop(value);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.copy.weightEntryTitle),
        content: TextField(
          key: const Key('progress.weight_entry_field'),
          controller: _controller,
          autofocus: true,
          textDirection: TextDirection.ltr,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: InputDecoration(
            labelText: widget.copy.weightKg,
            errorText: _error,
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(widget.copy.cancel),
          ),
          FilledButton(
            key: const Key('progress.weight_entry_submit'),
            onPressed: _submit,
            child: Text(widget.copy.save),
          ),
        ],
      );
}

String _formatWeight(double value) =>
    value == value.roundToDouble() ? value.toInt().toString() : value.toString();

class _StrengthSection extends StatelessWidget {
  const _StrengthSection({
    required this.exercises,
    required this.selectedId,
    required this.history,
    required this.loading,
    required this.error,
    required this.selectedPoint,
    required this.onSelectExercise,
    required this.onSelectPoint,
    required this.onRetry,
  });

  final List<LoggedExercise> exercises;
  final String? selectedId;
  final ExerciseHistory? history;
  final bool loading;
  final String? error;
  final int? selectedPoint;
  final ValueChanged<String> onSelectExercise;
  final ValueChanged<int> onSelectPoint;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    LoggedExercise? selected;
    for (final LoggedExercise exercise in exercises) {
      if (exercise.id == selectedId) {
        selected = exercise;
        break;
      }
    }
    final String name =
        selected?.name ?? displayCopyOf(context).exerciseFallbackName;
    final List<ExerciseHistoryPoint> points =
        history?.history ?? const <ExerciseHistoryPoint>[];
    // The latest session is shown until another point is tapped, so the
    // details box is always there and a tap never moves the page.
    final int? shownPoint = points.isEmpty
        ? null
        : (selectedPoint != null && selectedPoint! < points.length
            ? selectedPoint
            : points.length - 1);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        _ExerciseSelector(
          exercises: exercises,
          selectedId: selectedId,
          onSelected: onSelectExercise,
        ),
        const SizedBox(height: MayosSpacing.xl),
        MayosSectionHeader(
          title: displayCopyOf(context).estimatedOneRepMax,
          subtitle: '$name · kg · ${displayCopyOf(context).allLoggedSessions}',
        ),
        if (loading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: MayosSpacing.xl),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (error != null)
          _InlineError(message: error!, onRetry: onRetry)
        else if (points.isEmpty)
          Text(
            displayCopyOf(context).noSetsForExercise(name),
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          )
        else ...<Widget>[
          _StrengthChart(
            exerciseName: name,
            points: points,
            selectedIndex: shownPoint,
            onSelectPoint: onSelectPoint,
          ),
          if (points.length < 2) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            Text(
              displayCopyOf(context).oneSessionTrendNeedsMore,
              style: MayosTypography.of(context).bodySecondary
                  .copyWith(color: c.textSecondary),
            ),
          ],
          if (shownPoint != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.md),
            _PointCallout(
              point: points[shownPoint],
              equipment: history?.equipment,
            ),
          ],
          const SizedBox(height: MayosSpacing.xl),
          MayosSectionHeader(title: displayCopyOf(context).recentSessions),
          for (final ExerciseHistoryPoint point in points.reversed)
            _SessionRow(point: point, equipment: history?.equipment),
          const SizedBox(height: MayosSpacing.md),
          MayosButton(
            label: displayCopyOf(context).viewExercise,
            icon: Icons.arrow_forward,
            variant: MayosButtonVariant.secondary,
            expand: false,
            onPressed: selectedId == null
                ? null
                : () => unawaited(openExerciseDetail(
                      context,
                      selectedId!,
                      const ExerciseDetailOptions(initialTab: 'history'),
                    )),
          ),
        ],
      ],
    );
  }
}

class _ExerciseSelector extends StatelessWidget {
  const _ExerciseSelector({
    required this.exercises,
    required this.selectedId,
    required this.onSelected,
  });

  final List<LoggedExercise> exercises;
  final String? selectedId;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return MayosCard(
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.md, vertical: MayosSpacing.xs),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          value: selectedId,
          isExpanded: true,
          borderRadius: BorderRadius.circular(MayosRadii.medium),
          dropdownColor: c.surfaceElevated,
          icon: Icon(Icons.expand_more, color: c.textSecondary),
          style: MayosTypography.of(context).body.copyWith(color: c.textPrimary),
          onChanged: (String? value) {
            if (value != null) onSelected(value);
          },
          items: <DropdownMenuItem<String>>[
            for (final LoggedExercise exercise in exercises)
              DropdownMenuItem<String>(
                value: exercise.id,
                child: Text(
                  exercise.name,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _StrengthChart extends StatelessWidget {
  const _StrengthChart({
    required this.exerciseName,
    required this.points,
    required this.selectedIndex,
    required this.onSelectPoint,
  });

  final String exerciseName;
  final List<ExerciseHistoryPoint> points;
  final int? selectedIndex;
  final ValueChanged<int> onSelectPoint;

  @override
  Widget build(BuildContext context) {
    return MayosCard(
      padding: const EdgeInsets.fromLTRB(
          MayosSpacing.xs, MayosSpacing.md, MayosSpacing.sm, MayosSpacing.xs),
      child: ProgressLineChart(
        key: const Key('progress.chart'),
        points: <ProgressChartPoint>[
          for (final ExerciseHistoryPoint point in points)
            ProgressChartPoint(date: point.date, value: point.e1rm),
        ],
        metricLabel: displayCopyOf(context).estimatedOneRepMax,
        unit: 'kg',
        label: exerciseName,
        copy: displayCopyOf(context),
        selectedIndex: selectedIndex,
        onPointSelected: onSelectPoint,
      ),
    );
  }
}

class _PointCallout extends StatelessWidget {
  const _PointCallout({required this.point, required this.equipment});

  final ExerciseHistoryPoint point;
  final String? equipment;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      key: const Key('progress.callout'),
      width: double.infinity,
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        color: c.accentSubtle,
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: c.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(
            '${displayCopyOf(context).session} · ${displayCopyOf(context).isArabic ? '\u2066${shortDate(point.date, isArabic: true)}\u2069' : shortDate(point.date)}',
            textAlign: displayCopyOf(context).isArabic
                ? TextAlign.start
                : TextAlign.end,
            style: MayosTypography.of(context).caption.copyWith(color: c.textSecondary),
          ),
          const SizedBox(height: MayosSpacing.xxs),
          FirstStrongDirection(
            text: _progressPointValue(
              context,
              point,
              equipment: equipment,
              includeRepsUnit: true,
            ),
            child: Text(
              _progressPointValue(
                context,
                point,
                equipment: equipment,
                includeRepsUnit: true,
              ),
              style:
                  MayosTypography.of(context).numericSmall.copyWith(color: c.textPrimary),
            ),
          ),
          if (zeroLoadLabelKind(point.weightKg, equipment) == null) ...<Widget>[
            const SizedBox(height: 2),
            Directionality(
              textDirection: TextDirection.ltr,
              child: Text(
                '${displayCopyOf(context).estimatedOneRepMaxShort} ${_formatValue(point.e1rm)} kg',
                style: MayosTypography.of(context).bodySecondary
                    .copyWith(color: c.textSecondary),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _SessionRow extends StatelessWidget {
  const _SessionRow({required this.point, required this.equipment});

  final ExerciseHistoryPoint point;
  final String? equipment;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.sm),
      child: Row(
        children: <Widget>[
          SizedBox(
            width: 64,
            child: Text(
              shortDate(point.date, isArabic: displayCopyOf(context).isArabic),
              textDirection: TextDirection.ltr,
              textAlign: TextAlign.end,
              style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
            ),
          ),
          Expanded(
            child: FirstStrongDirection(
              text: _progressPointValue(
                context,
                point,
                equipment: equipment,
                includeRepsUnit: false,
              ),
              child: Text(
                _progressPointValue(
                  context,
                  point,
                  equipment: equipment,
                  includeRepsUnit: false,
                ),
                style: MayosTypography.of(context).body.copyWith(color: c.textPrimary),
              ),
            ),
          ),
          if (zeroLoadLabelKind(point.weightKg, equipment) == null) ...<Widget>[
            const SizedBox(width: MayosSpacing.xs),
            Directionality(
              textDirection: TextDirection.ltr,
              child: Text(
                '${displayCopyOf(context).estimatedOneRepMaxShort} ${_formatValue(point.e1rm)}',
                style: MayosTypography.of(context).caption.copyWith(color: c.textSecondary),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _VolumeSection extends StatelessWidget {
  const _VolumeSection({
    required this.volume,
    required this.days,
    required this.periods,
    required this.loading,
    required this.error,
    required this.onPeriod,
    required this.onRetry,
  });

  final Map<String, double> volume;
  final int days;
  final List<int> periods;
  final bool loading;
  final String? error;
  final ValueChanged<int> onPeriod;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final List<MapEntry<String, double>> muscles = volume.entries
        .where((MapEntry<String, double> entry) => entry.value > 0)
        .toList(growable: false)
      ..sort((MapEntry<String, double> a, MapEntry<String, double> b) =>
          b.value.compareTo(a.value));
    final double total =
        volume.values.fold<double>(0, (double a, double b) => a + b);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        MayosSegmentedControl<int>(
          segments: <MayosSegment<int>>[
            for (final int period in periods)
              MayosSegment<int>(
                  value: period,
                  label: displayCopyOf(context).dayCount(period)),
          ],
          selected: days,
          onChanged: onPeriod,
        ),
        const SizedBox(height: MayosSpacing.xl),
        MayosSectionHeader(
          title: displayCopyOf(context).countedSets,
          subtitle: displayCopyOf(context).lastDaysCountedSetsPerMuscle(days),
        ),
        if (loading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: MayosSpacing.xl),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (error != null)
          _InlineError(message: error!, onRetry: onRetry)
        else if (muscles.isEmpty)
          Text(
            displayCopyOf(context).countedSetsLogged(days),
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          )
        else ...<Widget>[
          Text(
            displayCopyOf(context)
                .countedSetsMetric(total, roundNearInteger: true),
            textDirection: TextDirection.ltr,
            style: MayosTypography.of(context).numericSmall.copyWith(color: c.textPrimary),
          ),
          const SizedBox(height: MayosSpacing.xxs),
          Text(
            displayCopyOf(context).countedSetsExplanation,
            style: MayosTypography.of(context).caption.copyWith(color: c.textMuted),
          ),
          const SizedBox(height: MayosSpacing.md),
          for (final MapEntry<String, double> entry in muscles)
            _MuscleVolumeBar(
              muscle: entry.key,
              value: entry.value,
              fraction: entry.value / muscles.first.value,
            ),
        ],
      ],
    );
  }
}

class _MuscleVolumeBar extends StatelessWidget {
  const _MuscleVolumeBar({
    required this.muscle,
    required this.value,
    required this.fraction,
  });

  final String muscle;
  final double value;
  final double fraction;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  muscle,
                  style: MayosTypography.of(context).bodySecondary
                      .copyWith(color: c.textPrimary),
                ),
              ),
              const SizedBox(width: MayosSpacing.xs),
              Directionality(
                textDirection: TextDirection.ltr,
                child: Text(
                  _formatValue(value),
                  style: MayosTypography.of(context).numericSmall
                      .copyWith(color: c.textSecondary),
                ),
              ),
            ],
          ),
          const SizedBox(height: MayosSpacing.xs),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: SizedBox(
              height: 6,
              child: FractionallySizedBox(
                alignment: AlignmentDirectional.centerStart,
                widthFactor: fraction.clamp(0.0, 1.0),
                child: DecoratedBox(
                  decoration: BoxDecoration(color: c.chartPrimary),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _NoHistoryState extends StatelessWidget {
  const _NoHistoryState({required this.onGoToProgram});

  final VoidCallback onGoToProgram;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text(
          displayCopyOf(context).noTrainingHistory,
          style: MayosTypography.of(context).sectionHeading.copyWith(color: c.textPrimary),
        ),
        const SizedBox(height: MayosSpacing.xs),
        Text(
          displayCopyOf(context).logToSeeHistory,
          style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
        ),
        const SizedBox(height: MayosSpacing.md),
        MayosButton(
          label: displayCopyOf(context).goToProgram,
          icon: Icons.article_outlined,
          variant: MayosButtonVariant.secondary,
          expand: false,
          onPressed: onGoToProgram,
        ),
      ],
    );
  }
}

class _InlineError extends StatelessWidget {
  const _InlineError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text(
          message,
          style: MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
        ),
        const SizedBox(height: MayosSpacing.sm),
        MayosButton(
          label: displayCopyOf(context).retry,
          variant: MayosButtonVariant.tertiary,
          expand: false,
          onPressed: onRetry,
        ),
      ],
    );
  }
}

class _InlineNotice extends StatelessWidget {
  const _InlineNotice({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Icon(Icons.info_outline, size: 16, color: c.textSecondary),
        const SizedBox(width: MayosSpacing.xs),
        Expanded(
          child: Text(
            message,
            style:
                MayosTypography.of(context).bodySecondary.copyWith(color: c.textSecondary),
          ),
        ),
      ],
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView({required this.message, required this.onRetry});

  final String message;
  final Future<void> Function() onRetry;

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
            const SizedBox(height: MayosSpacing.md),
            MayosButton(
              label: displayCopyOf(context).retry,
              variant: MayosButtonVariant.secondary,
              expand: false,
              onPressed: onRetry,
            ),
          ],
        ),
      ),
    );
  }
}

String _progressPointValue(
  BuildContext context,
  ExerciseHistoryPoint point, {
  required String? equipment,
  required bool includeRepsUnit,
}) {
  final copy = displayCopyOf(context);
  final WorkoutEquipmentKind? labelKind =
      zeroLoadLabelKind(point.weightKg, equipment);
  final String measured = copy.repetitionValue(
    labelKind == null
        ? _formatValue(point.weightKg)
        : workoutCopyOf(context).zeroLoadWeightLabel(labelKind),
    '${point.reps}',
    includeRepsUnit: includeRepsUnit,
    weightUnit: exerciseWeightUnit(point.weightKg, equipment),
  );
  final String rir = rirLabel(point.rpe);
  return copy.isArabic
      ? '$measured @ RIR \u2066$rir\u2069'
      : '$measured @ RIR $rir';
}

String _formatValue(double value) {
  if ((value - value.roundToDouble()).abs() < 0.05) {
    return value.round().toString();
  }
  return value.toStringAsFixed(1);
}
