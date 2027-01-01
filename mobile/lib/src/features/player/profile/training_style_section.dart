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
    required this.trainingDays,
    required this.playerControlsProgram,
    required this.onStyle,
    required this.onCardioDays,
    super.key,
  });

  final String style;
  final int cardioDays;

  /// Fat loss keeps cardio on every training day, so there are no days to pick.
  final bool fatLoss;
  final int trainingDays;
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
                        ? (fatLoss ? copy.hybridBodyFatLoss : copy.hybridBody)
                        : copy.gymBody),
                  ),
              ]),
            ),
            if (style == trainingStyleHybrid) ...<Widget>[
              const Divider(),
              const SizedBox(height: MayosSpacing.xs),
              if (fatLoss) ...<Widget>[
                Text(copy.fatLossCardio(trainingDays),
                    style: type.body.copyWith(color: colors.textPrimary)),
                body(copy.fatLossCardioBody),
              ] else ...<Widget>[
                Text(copy.cardioDays,
                    style: type.body.copyWith(color: colors.textPrimary)),
                body(copy.cardioDaysBody),
                const SizedBox(height: MayosSpacing.xs),
                _CardioDaysPicker(
                    selected: cardioDays, onSelected: onCardioDays),
              ],
            ],
          ],
        ],
      ),
    );
  }
}

class _CardioDaysPicker extends StatelessWidget {
  const _CardioDaysPicker({required this.selected, required this.onSelected});

  final int selected;
  final ValueChanged<int>? onSelected;

  @override
  Widget build(BuildContext context) =>
      Wrap(spacing: MayosSpacing.sm, children: <Widget>[
        for (final int days in hybridCardioDayChoices)
          ChoiceChip(
            key: ValueKey<String>('training_style.days.$days'),
            label: Text('$days'),
            selected: days == selected,
            onSelected: onSelected == null ? null : (_) => onSelected!(days),
          ),
      ]);
}

/// The answer to the one-time offer. [cardioDays] is null for Gym and for a fat
/// loss goal, which keeps cardio on every training day.
typedef TrainingStyleChoice = ({String style, int? cardioDays});

/// Asks once, before a new program, whether to try Hybrid (#1339) and on how
/// many cardio days (#1380). Returns null when the Player closed the question.
Future<TrainingStyleChoice?> showTrainingStyleOffer(BuildContext context,
    {required bool fatLoss}) {
  int cardioDays = defaultHybridCardioDays;
  return showDialog<TrainingStyleChoice>(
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
              if (!fatLoss) ...<Widget>[
                Text(copy.cardioDays, style: type.body),
                const SizedBox(height: MayosSpacing.xs),
                StatefulBuilder(
                  builder: (BuildContext _, StateSetter setDays) =>
                      _CardioDaysPicker(
                    selected: cardioDays,
                    onSelected: (int days) =>
                        setDays(() => cardioDays = days),
                  ),
                ),
                const SizedBox(height: MayosSpacing.md),
              ],
              MayosButton(
                key: const ValueKey<String>('training_style_offer.hybrid'),
                label: copy.tryHybrid,
                onPressed: () =>
                    Navigator.of(dialogContext).pop((
                  style: trainingStyleHybrid,
                  cardioDays: fatLoss ? null : cardioDays,
                )),
              ),
              const SizedBox(height: MayosSpacing.sm),
              MayosButton(
                key: const ValueKey<String>('training_style_offer.gym'),
                label: copy.stayWithGym,
                variant: MayosButtonVariant.secondary,
                onPressed: () =>
                    Navigator.of(dialogContext)
                        .pop((style: trainingStyleGym, cardioDays: null)),
              ),
              const SizedBox(height: MayosSpacing.sm),
              Text(copy.changeLater,
                  style: type.bodySecondary.copyWith(color: secondary)),
            ],
          ),
        );
      });
}
