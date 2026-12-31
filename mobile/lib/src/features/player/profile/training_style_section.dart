import 'package:flutter/material.dart';

import '../../../core/display_language/training_style_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';

const int defaultHybridCardioDays = 2;
const List<int> hybridCardioDayChoices = <int>[2, 3];

/// Gym or Hybrid, with the cardio days Hybrid adds (#1339). Save profile
/// saves it with the rest of the Training profile.
class TrainingStyleSection extends StatelessWidget {
  const TrainingStyleSection({
    required this.style,
    required this.cardioDays,
    required this.fatLoss,
    required this.playerControlsProgram,
    required this.onStyle,
    required this.onCardioDays,
    super.key,
  });

  final String style;
  final int cardioDays;

  /// Fat loss keeps cardio on every training day, so there are no days to pick.
  final bool fatLoss;
  final bool playerControlsProgram;

  /// Null while the profile is being saved.
  final ValueChanged<String>? onStyle;
  final ValueChanged<int>? onCardioDays;

  @override
  Widget build(BuildContext context) {
    final TrainingStyleCopy copy = trainingStyleCopyOf(context);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    Text body(String text) => Text(text,
        style: type.bodySecondary.copyWith(color: colors.textSecondary));
    return MayosCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Text(copy.title,
              style: type.sectionHeading.copyWith(color: colors.textPrimary)),
          const SizedBox(height: MayosSpacing.xs),
          if (!playerControlsProgram)
            body(copy.coachChooses)
          else ...<Widget>[
            RadioGroup<String>(
              groupValue: style,
              onChanged: (String? value) {
                if (value != null) onStyle?.call(value);
              },
              child: Column(children: <Widget>[
                for (final String option in const <String>[
                  trainingStyleGym,
                  trainingStyleHybrid,
                ])
                  RadioListTile<String>(
                    key: ValueKey<String>('training_style.$option'),
                    contentPadding: EdgeInsets.zero,
                    value: option,
                    enabled: onStyle != null,
                    title: Text(copy.style(option),
                        style: type.body.copyWith(color: colors.textPrimary)),
                    subtitle: body(option == trainingStyleHybrid
                        ? copy.hybridBody
                        : copy.gymBody),
                  ),
              ]),
            ),
            if (style == trainingStyleHybrid) ...<Widget>[
              const Divider(),
              const SizedBox(height: MayosSpacing.xs),
              if (fatLoss)
                body(copy.fatLossCardio)
              else ...<Widget>[
                Text(copy.cardioDays,
                    style: type.body.copyWith(color: colors.textPrimary)),
                body(copy.cardioDaysBody),
                const SizedBox(height: MayosSpacing.xs),
                Wrap(spacing: MayosSpacing.sm, children: <Widget>[
                  for (final int days in hybridCardioDayChoices)
                    ChoiceChip(
                      key: ValueKey<String>('training_style.days.$days'),
                      label: Text('$days'),
                      selected: days == cardioDays,
                      onSelected: onCardioDays == null
                          ? null
                          : (_) => onCardioDays!(days),
                    ),
                ]),
              ],
            ],
          ],
        ],
      ),
    );
  }
}

/// Asks once, before a new program, whether to try Hybrid (#1339). Returns the
/// style, or null when the Player closed the question.
Future<String?> showTrainingStyleOffer(BuildContext context,
        {required bool fatLoss}) =>
    showDialog<String>(
      context: context,
      builder: (BuildContext dialogContext) {
        final TrainingStyleCopy copy = trainingStyleCopyOf(dialogContext);
        final MayosTypography type = MayosTypography.of(dialogContext);
        final Color secondary = MayosTheme.of(dialogContext).textSecondary;
        return AlertDialog(
          title: Text(copy.offerTitle),
          scrollable: true,
          content: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(copy.offerBody(fatLoss: fatLoss)),
              const SizedBox(height: MayosSpacing.md),
              MayosButton(
                key: const ValueKey<String>('training_style_offer.hybrid'),
                label: copy.tryHybrid,
                onPressed: () =>
                    Navigator.of(dialogContext).pop(trainingStyleHybrid),
              ),
              const SizedBox(height: MayosSpacing.sm),
              MayosButton(
                key: const ValueKey<String>('training_style_offer.gym'),
                label: copy.stayWithGym,
                variant: MayosButtonVariant.secondary,
                onPressed: () =>
                    Navigator.of(dialogContext).pop(trainingStyleGym),
              ),
              const SizedBox(height: MayosSpacing.sm),
              Text(copy.changeLater,
                  style: type.bodySecondary.copyWith(color: secondary)),
            ],
          ),
        );
      },
    );
