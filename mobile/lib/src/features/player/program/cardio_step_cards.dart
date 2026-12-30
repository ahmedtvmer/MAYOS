import 'package:flutter/material.dart';

import '../../../core/display_language/feature_copy_context.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';

/// Asks how a brisk walk feels, which sets the first Cardio step (#1337).
class CardioStartCard extends StatelessWidget {
  const CardioStartCard({required this.onAnswer, super.key});

  /// Null while an answer is being saved.
  final ValueChanged<String>? onAnswer;

  @override
  Widget build(BuildContext context) {
    final WorkoutCopy copy = workoutCopyOf(context);
    return MayosCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          CardioCardHeading(copy.cardioStartQuestion, copy.cardioStartReason),
          for (final List<String> row in const <List<String>>[
            <String>['easy', 'ok'],
            <String>['hard', 'not_sure'],
          ]) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            Row(
              children: <Widget>[
                for (final String feel in row) ...<Widget>[
                  if (feel != row.first) const SizedBox(width: MayosSpacing.sm),
                  Expanded(
                    child: MayosButton(
                      key: ValueKey<String>('program.cardio_start.$feel'),
                      label: copy.cardioStartAnswer(feel),
                      variant: MayosButtonVariant.secondary,
                      onPressed:
                          onAnswer == null ? null : () => onAnswer!(feel),
                    ),
                  ),
                ],
              ],
            ),
          ],
        ],
      ),
    );
  }
}

/// Says that MAYOS changed the walk and why, with a way back (#1337).
class CardioStepChangeCard extends StatelessWidget {
  const CardioStepChangeCard({
    required this.change,
    required this.busy,
    required this.onKeepOld,
    super.key,
  });

  final CardioStepChange change;
  final bool busy;
  final VoidCallback onKeepOld;

  @override
  Widget build(BuildContext context) {
    final WorkoutCopy copy = workoutCopyOf(context);
    return MayosCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          CardioCardHeading(
            copy.cardioStepTitle(harder: change.isHarder),
            copy.cardioStepReason(change.reason),
          ),
          const SizedBox(height: MayosSpacing.sm),
          CardioWalkComparison(
            beforeLabel: copy.cardioStepBefore,
            before: change.before,
            afterLabel: copy.cardioStepNow,
            after: change.now,
          ),
          const SizedBox(height: MayosSpacing.sm),
          MayosButton(
            key: const ValueKey<String>('program.cardio_step.keep_old'),
            label: copy.cardioStepKeepOld,
            variant: MayosButtonVariant.secondary,
            loading: busy,
            onPressed: busy ? null : onKeepOld,
          ),
        ],
      ),
    );
  }
}

/// Two walks side by side, with the new one standing out.
class CardioWalkComparison extends StatelessWidget {
  const CardioWalkComparison({
    required this.beforeLabel,
    required this.before,
    required this.afterLabel,
    required this.after,
    super.key,
  });

  final String beforeLabel;
  final CardioWalk before;
  final String afterLabel;
  final CardioWalk after;

  @override
  Widget build(BuildContext context) => Row(
        children: <Widget>[
          Expanded(
            child: _Walk(label: beforeLabel, walk: before, current: false),
          ),
          const SizedBox(width: MayosSpacing.sm),
          Expanded(
            child: _Walk(label: afterLabel, walk: after, current: true),
          ),
        ],
      );
}

class CardioCardHeading extends StatelessWidget {
  const CardioCardHeading(this.title, this.body, {super.key});

  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Text(title,
            style: type.sectionHeading.copyWith(color: colors.textPrimary)),
        const SizedBox(height: MayosSpacing.xs),
        Text(body,
            style: type.bodySecondary.copyWith(color: colors.textSecondary)),
      ],
    );
  }
}

class _Walk extends StatelessWidget {
  const _Walk({required this.label, required this.walk, required this.current});

  final String label;
  final CardioWalk walk;
  final bool current;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    final TextStyle value = type.body.copyWith(
      color: colors.textPrimary,
      fontWeight: current ? FontWeight.w600 : null,
    );
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: MayosRadii.mediumRadius,
        border: Border.all(color: current ? colors.textPrimary : colors.border),
      ),
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.sm),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(label,
                style: type.bodySecondary.copyWith(color: colors.textSecondary)),
            Text(copy.cardioSpeedValue(walk.speedKmh), style: value),
            Text(copy.cardioInclineValue(walk.inclinePct), style: value),
          ],
        ),
      ),
    );
  }
}
