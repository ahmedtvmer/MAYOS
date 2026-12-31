import 'package:flutter/material.dart';

import '../../../core/display_language/training_style_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import 'logger_card_widgets.dart';

/// The one or two stretches that finish a Hybrid workout, after the cardio
/// (#1339). Nothing is logged, and Skip hides the card for this workout.
class StretchFinisherCard extends StatelessWidget {
  const StretchFinisherCard({
    required this.stretches,
    required this.onSkip,
    super.key,
  });

  final List<ProgramStretch> stretches;
  final VoidCallback onSkip;

  @override
  Widget build(BuildContext context) {
    final List<ProgramStretch> shown = TrainingStyleCopy.known(stretches);
    if (shown.isEmpty) return const SizedBox.shrink();
    final TrainingStyleCopy copy = trainingStyleCopyOf(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final TextStyle secondary =
        type.bodySecondary.copyWith(color: colors.textSecondary);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        key: const ValueKey<String>('logger.stretches'),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(copy.finishTitle,
                style: type.exerciseTitle.copyWith(color: colors.textPrimary)),
            const SizedBox(height: MayosSpacing.xxs),
            Text(copy.finishBody(shown.length), style: secondary),
            for (final ProgramStretch stretch in shown) ...<Widget>[
              const SizedBox(height: MayosSpacing.md),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  ExerciseCatalogThumbnail(imagePath: stretch.imagePath),
                  const SizedBox(width: MayosSpacing.sm),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(copy.name(stretch.muscle),
                            style: type.body.copyWith(
                                color: colors.textPrimary,
                                fontWeight: FontWeight.w600)),
                        Text(copy.hold(stretch),
                            style: type.bodySecondary.copyWith(
                                color: colors.textPrimary,
                                fontWeight: FontWeight.w600)),
                        Text(copy.steps(stretch.muscle), style: secondary),
                      ],
                    ),
                  ),
                ],
              ),
            ],
            const SizedBox(height: MayosSpacing.md),
            Text(copy.stopIfItHurts, style: secondary),
            const SizedBox(height: MayosSpacing.xs),
            MayosButton(
              key: const ValueKey<String>('logger.stretches.skip'),
              label: copy.skip,
              variant: MayosButtonVariant.secondary,
              onPressed: onSkip,
            ),
          ],
        ),
      ),
    );
  }
}
