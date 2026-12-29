import 'package:flutter/material.dart';

import '../../../core/display_language/meal_offer_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import 'nutrition_tile.dart';
import '../../../core/display_language/loading_lines_copy.dart';
import '../../../core/ui/mayos_loading_lines.dart';

enum MealOfferStage {
  /// Asking the Player.
  asking,

  /// The Player said yes and the new meals are being made.
  building,

  /// No better day fits this Player, so the meals did not change.
  kept,
}

/// Offers new meals to a Player whose saved meals miss a newer rule (#1159).
class MealOfferCard extends StatelessWidget {
  const MealOfferCard({
    required this.stage,
    required this.copy,
    required this.onAnswer,
    required this.onClose,
    super.key,
  });

  final MealOfferStage stage;
  final MealOfferCopy copy;
  final ValueChanged<bool> onAnswer;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    final TextStyle? small = text.bodySmall
        ?.copyWith(color: MayosTheme.of(context).textSecondary);
    return NutritionCard(
      child: Column(
        key: const Key('meal_offer_card'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: switch (stage) {
          MealOfferStage.asking => <Widget>[
              Text(copy.title, style: text.titleMedium),
              const SizedBox(height: MayosSpacing.xs),
              Text(copy.question),
              const SizedBox(height: MayosSpacing.xs),
              Text(copy.swapsChange, style: small),
              const SizedBox(height: MayosSpacing.sm),
              FilledButton(
                  key: const Key('meal_offer_accept'),
                  onPressed: () => onAnswer(true),
                  child: Text(copy.accept, textAlign: TextAlign.center)),
              TextButton(
                  key: const Key('meal_offer_keep'),
                  onPressed: () => onAnswer(false),
                  child: Text(copy.keep, textAlign: TextAlign.center)),
            ],
          MealOfferStage.building => <Widget>[
              Text(copy.title, style: text.titleMedium),
              const SizedBox(height: MayosSpacing.xs),
              MayosLoadingLines(LoadingLinesCopy(copy.language).mealOffer),
              const SizedBox(height: MayosSpacing.sm),
              const LinearProgressIndicator(),
              const SizedBox(height: MayosSpacing.sm),
              Text(copy.buildingNote, style: small),
            ],
          MealOfferStage.kept => <Widget>[
              Text(copy.kept),
              TextButton(
                  key: const Key('meal_offer_ok'),
                  onPressed: onClose,
                  child: Text(copy.ok)),
            ],
        },
      ),
    );
  }
}
