import 'package:flutter/material.dart';

import '../../../core/display_language/day_type_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../tour/tour_targets.dart';

/// Two-segment Training day / Rest day switch for today's Planned meals (#1155).
class DayTypeSwitch extends StatelessWidget {
  const DayTypeSwitch({
    required this.dayType,
    required this.dayTypeChanged,
    required this.isCoachPlan,
    required this.hasTrainingSchedule,
    required this.busy,
    required this.copy,
    required this.onSelect,
    required this.onUndo,
    required this.onOpenComparison,
    required this.onOpenTrainingDays,
    this.hintsButton,
    super.key,
  });

  final String dayType;
  final bool dayTypeChanged;
  final bool isCoachPlan;
  final bool? hasTrainingSchedule;
  final bool busy;
  final DayTypeCopy copy;
  final Widget? hintsButton;
  final ValueChanged<String> onSelect;
  final VoidCallback onUndo;
  final VoidCallback onOpenComparison;
  final VoidCallback onOpenTrainingDays;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final MayosThemeExtension c = MayosTheme.of(context);
    final bool isTraining = dayType == 'training_day';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Row(
          children: <Widget>[
            Expanded(
              child: Text(
                copy.todayLabel,
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: c.textSecondary,
                ),
              ),
            ),
            if (hintsButton != null) hintsButton!,
          ],
        ),
        const SizedBox(height: MayosSpacing.xs),
        TourTarget(
          id: 'nutrition_day_switch',
          child: Semantics(
            container: true,
            label: copy.todayLabel,
            child: Container(
              key: const Key('nutrition_day_type_switch'),
              padding: const EdgeInsets.all(4),
              decoration: BoxDecoration(
                color: c.surfaceSunken,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: c.border),
              ),
              child: Row(
                children: <Widget>[
                  Expanded(
                    child: _SegmentButton(
                      key: const Key('day_type_segment_training'),
                      label: copy.trainingDay,
                      selected: isTraining,
                      enabled: !busy,
                      onTap: isTraining || busy
                          ? null
                          : () => onSelect('training_day'),
                    ),
                  ),
                  const SizedBox(width: 4),
                  Expanded(
                    child: _SegmentButton(
                      key: const Key('day_type_segment_rest'),
                      label: copy.restDay,
                      selected: !isTraining,
                      enabled: !busy,
                      onTap: !isTraining || busy
                          ? null
                          : () => onSelect('rest_day'),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (!isCoachPlan) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          Text(
            isTraining ? copy.trainingLine : copy.restLine,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: c.textSecondary,
            ),
          ),
          const SizedBox(height: MayosSpacing.xs),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: Semantics(
              button: true,
              label: copy.whatIsTheDifference,
              onTap: onOpenComparison,
              excludeSemantics: true,
              child: InkWell(
                key: const Key('day_type_comparison_link'),
                borderRadius: BorderRadius.circular(6),
                onTap: onOpenComparison,
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Text(
                    copy.whatIsTheDifference,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: c.textPrimary,
                      decoration: TextDecoration.underline,
                      decorationColor: c.textPrimary,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
        if (dayTypeChanged) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          Container(
            key: const Key('day_type_changed_note'),
            padding: const EdgeInsets.all(MayosSpacing.md),
            decoration: BoxDecoration(
              color: c.selectedSurface,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: <Widget>[
                Expanded(
                  child: Text(
                    copy.changedNote(
                      isTrainingDay: isTraining,
                      isCoachPlan: isCoachPlan,
                    ),
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: c.textPrimary,
                    ),
                  ),
                ),
                const SizedBox(width: MayosSpacing.sm),
                TextButton.icon(
                  key: const Key('day_type_undo'),
                  onPressed: busy ? null : onUndo,
                  style: TextButton.styleFrom(
                    foregroundColor: c.textPrimary,
                    minimumSize: const Size(44, 44),
                    padding: const EdgeInsets.symmetric(
                      horizontal: MayosSpacing.sm,
                      vertical: MayosSpacing.xs,
                    ),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  icon: const Icon(Icons.undo, size: 18),
                  label: Text(
                    copy.undo,
                    style: theme.textTheme.labelLarge?.copyWith(
                      fontWeight: FontWeight.bold,
                      color: c.textPrimary,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ] else if (hasTrainingSchedule == false) ...<Widget>[
          const SizedBox(height: MayosSpacing.sm),
          Container(
            key: const Key('day_type_no_days_note'),
            padding: const EdgeInsets.all(MayosSpacing.md),
            decoration: BoxDecoration(
              color: c.selectedSurface,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  copy.noDaysNote,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: c.textPrimary,
                  ),
                ),
                const SizedBox(height: MayosSpacing.sm),
                Semantics(
                  button: true,
                  label: copy.setMyTrainingDays,
                  onTap: onOpenTrainingDays,
                  excludeSemantics: true,
                  child: InkWell(
                    key: const Key('day_type_set_days_button'),
                    borderRadius: BorderRadius.circular(6),
                    onTap: onOpenTrainingDays,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 4),
                      child: Text(
                        copy.setMyTrainingDays,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          fontWeight: FontWeight.w600,
                          color: c.textPrimary,
                          decoration: TextDecoration.underline,
                          decorationColor: c.textPrimary,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

class _SegmentButton extends StatelessWidget {
  const _SegmentButton({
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
        color: selected ? c.accent : Colors.transparent,
        borderRadius: BorderRadius.circular(8),
        child: InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(8),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 44),
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: MayosSpacing.sm,
                vertical: MayosSpacing.xs,
              ),
              child: Center(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      if (selected) ...<Widget>[
                        Icon(Icons.check, size: 16, color: foreground),
                        const SizedBox(width: 6),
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
