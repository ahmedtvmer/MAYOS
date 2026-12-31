import 'package:flutter/material.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/level_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_card.dart';
import '../onboarding/intake_picture.dart';
import '../onboarding/onboarding_widgets.dart' show OnboardingStepBody;

/// The level, why, and what it changes (#1289). The Player never sees a
/// cut-off or how far away one is.
class LevelResultView extends StatelessWidget {
  const LevelResultView({
    super.key,
    required this.result,
    required this.answers,
    this.female = false,
    this.bodyweightOnly = false,
    this.playerControlsProgram = true,
  });

  final LevelResult result;
  final Map<String, Object?> answers;
  final bool female;
  final bool bodyweightOnly;
  final bool playerControlsProgram;

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final TextStyle quiet = type.bodySecondary.copyWith(color: c.textMuted);
    return OnboardingStepBody(
      children: <Widget>[
        IntakePicture(fieldName: 'level_result', female: female, height: 130),
        const SizedBox(height: MayosSpacing.md),
        MergeSemantics(
          key: const Key('level_result'),
          child: Semantics(
            header: true,
            child: Column(
              children: <Widget>[
                Text(
                  copy.yourLevel,
                  textAlign: TextAlign.center,
                  style: type.body.copyWith(color: c.textSecondary),
                ),
                FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(
                    copy.level(result.level),
                    style: type.pageHeading
                        .copyWith(color: c.textPrimary, fontSize: 40),
                  ),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: MayosSpacing.lg),
        _Heading(copy.why),
        const SizedBox(height: MayosSpacing.xs),
        Text(
          copy.reason(
            result,
            answers,
            bodyweightOnly: bodyweightOnly,
            playerControlsProgram: playerControlsProgram,
          ),
          style: type.body.copyWith(color: c.textPrimary, fontSize: 16),
        ),
        const SizedBox(height: MayosSpacing.lg),
        if (playerControlsProgram) ...<Widget>[
          MayosCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                _Heading(copy.benefitsTitle(result)),
                for (final String line in copy.benefits(result)) ...<Widget>[
                  const SizedBox(height: MayosSpacing.sm),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Icon(Icons.check, size: 20, color: c.success),
                      const SizedBox(width: MayosSpacing.xs),
                      Expanded(
                        child: Text(line,
                            style: type.body.copyWith(color: c.textPrimary)),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: MayosSpacing.md),
          Text(copy.resultFooter(result), style: quiet),
        ] else
          Text(copy.coachControlsProgram, style: quiet),
      ],
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Semantics(
        header: true,
        child: Text(
          text,
          style: MayosTypography.of(context)
              .sectionHeading
              .copyWith(color: MayosTheme.of(context).textPrimary),
        ),
      );
}
