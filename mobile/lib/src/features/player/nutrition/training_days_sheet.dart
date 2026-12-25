import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/device_timezone.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/day_type_copy.dart';
import '../../../core/display_language/profile_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';

/// Tracks whether the automatic "Which days do you train?" prompt has already
/// been opened in this app session, so a failed mark-seen call never re-opens it.
final StateProvider<bool> trainingDaysPromptShownInSessionProvider =
    StateProvider<bool>((ref) => false);

/// Shows the "Which days do you train?" modal sheet (#1155).
/// Returns `true` when the Player saved a schedule.
Future<bool?> showTrainingDaysSheet(BuildContext context) =>
    showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (_) => const TrainingDaysSheet(),
    );

class TrainingDaysSheet extends ConsumerStatefulWidget {
  const TrainingDaysSheet({super.key});

  @override
  ConsumerState<TrainingDaysSheet> createState() => _TrainingDaysSheetState();
}

class _TrainingDaysSheetState extends ConsumerState<TrainingDaysSheet> {
  final Set<int> _selected = <int>{};
  bool _saving = false;
  String? _error;

  Future<void> _save() async {
    if (_saving || _selected.isEmpty) return;
    final Future<String> timezoneFuture = ref.read(deviceTimezoneProvider);
    final ApiClient api = ref.read(apiClientProvider);
    final StateController<int> scheduleRevision =
        ref.read(trainingScheduleRevisionProvider.notifier);
    final StateController<int> nutritionRevision =
        ref.read(playerNutritionRevisionProvider.notifier);
    final List<int> weekdays = _selected.toList()..sort();
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final String timezone = await timezoneFuture;
      await api.setTrainingSchedule(
        weekdays: weekdays,
        timezone: timezone,
      );
      if (scheduleRevision.mounted) {
        scheduleRevision.state++;
      }
      if (!mounted) {
        if (nutritionRevision.mounted) {
          nutritionRevision.state++;
        }
        return;
      }
      Navigator.of(context).pop(true);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _error = displayCopyOf(context).failureMessage(apiFailureMessage(error));
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final DayTypeCopy copy = DayTypeCopy(language);
    final ProfileCopy profileCopy = ProfileCopy(language);
    final ThemeData theme = Theme.of(context);
    final MayosThemeExtension c = MayosTheme.of(context);

    return Directionality(
      textDirection: copy.arabic ? TextDirection.rtl : TextDirection.ltr,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
            MayosSpacing.md,
            MayosSpacing.md,
            MayosSpacing.md,
            MayosSpacing.lg,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Row(
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        copy.sheetTitle,
                        style: theme.textTheme.titleLarge,
                      ),
                    ),
                    IconButton(
                      key: const Key('training_days_close'),
                      tooltip: copy.close,
                      onPressed: _saving
                          ? null
                          : () => Navigator.of(context).pop(false),
                      icon: const Icon(Icons.close),
                    ),
                  ],
                ),
                const SizedBox(height: MayosSpacing.xs),
                Text(
                  copy.sheetLead,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: c.textPrimary,
                  ),
                ),
                const SizedBox(height: MayosSpacing.md),
                LayoutBuilder(
                  builder: (BuildContext context, BoxConstraints constraints) {
                    const double spacing = MayosSpacing.xs;
                    final double chipWidth =
                        (constraints.maxWidth - spacing * 2) / 3;
                    return Wrap(
                      spacing: spacing,
                      runSpacing: spacing,
                      children: <Widget>[
                        for (final int day
                            in DayTypeCopy.saturdayFirstWeekdays)
                          SizedBox(
                            width: chipWidth,
                            child: _WeekdayChip(
                              key: Key('training_day_chip_$day'),
                              label: profileCopy.weekday(day),
                              selected: _selected.contains(day),
                              enabled: !_saving,
                              onTap: _saving
                                  ? null
                                  : () => setState(() {
                                        if (_selected.contains(day)) {
                                          _selected.remove(day);
                                        } else {
                                          _selected.add(day);
                                        }
                                      }),
                            ),
                          ),
                      ],
                    );
                  },
                ),
                const SizedBox(height: MayosSpacing.md),
                Text(
                  copy.sheetFoot,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: c.textSecondary,
                  ),
                ),
                if (_error != null) ...<Widget>[
                  const SizedBox(height: MayosSpacing.sm),
                  Text(
                    _error!,
                    key: const Key('training_days_error'),
                    style: TextStyle(color: theme.colorScheme.error),
                  ),
                ],
                const SizedBox(height: MayosSpacing.lg),
                FilledButton(
                  key: const Key('training_days_save'),
                  onPressed: _saving || _selected.isEmpty ? null : _save,
                  child: _saving
                      ? SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: c.onAccent,
                            semanticsLabel: copy.saveDays(_selected.length),
                          ),
                        )
                      : Text(copy.saveDays(_selected.length)),
                ),
                const SizedBox(height: MayosSpacing.xs),
                TextButton(
                  key: const Key('training_days_later'),
                  onPressed: _saving
                      ? null
                      : () => Navigator.of(context).pop(false),
                  child: Text(copy.later),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _WeekdayChip extends StatelessWidget {
  const _WeekdayChip({
    required this.label,
    required this.selected,
    required this.enabled,
    required this.onTap,
    super.key,
  });

  final String label;
  final bool selected;
  final bool enabled;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final Color foreground = selected
        ? c.onAccent
        : (enabled ? c.textPrimary : c.textDisabled);

    return Semantics(
      button: true,
      selected: selected,
      enabled: enabled,
      label: label,
      onTap: onTap,
      excludeSemantics: true,
      child: Material(
        color: selected ? c.accent : c.surfaceElevated,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(
            color: selected ? c.accent : c.border,
          ),
        ),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(12),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48),
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: MayosSpacing.xs,
                vertical: MayosSpacing.sm,
              ),
              child: Center(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      if (selected) ...<Widget>[
                        Icon(Icons.check, size: 16, color: foreground),
                        const SizedBox(width: 4),
                      ],
                      Text(
                        label,
                        maxLines: 1,
                        style: Theme.of(context).textTheme.labelLarge?.copyWith(
                          color: foreground,
                          fontWeight: selected
                              ? FontWeight.w600
                              : FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
