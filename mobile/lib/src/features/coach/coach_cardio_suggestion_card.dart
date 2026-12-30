import 'package:flutter/material.dart';

import '../../core/display_language/coach_copy.dart';
import '../../core/display_language/feature_copy_context.dart';
import '../../core/models.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../core/ui/mayos_button.dart';
import '../../core/ui/mayos_card.dart';
import '../player/program/cardio_step_cards.dart';

/// Offers the Coach a different fat-loss walk for this Player (#1337).
class CoachCardioSuggestionCard extends StatelessWidget {
  const CoachCardioSuggestionCard({
    required this.playerUsername,
    required this.suggestion,
    required this.onDecide,
    super.key,
  });

  final String playerUsername;
  final CoachCardioSuggestion suggestion;

  /// Gets true for "Use this walk"; null while an answer is being saved.
  final ValueChanged<bool>? onDecide;

  @override
  Widget build(BuildContext context) {
    final CoachCopy copy = coachCopyOf(context);
    final ValueChanged<bool>? decide = onDecide;
    return MayosCard(
      key: const Key('coach_cardio_suggestion'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          CardioCardHeading(
            copy.cardioSuggestionTitle(playerUsername,
                harder: suggestion.isHarder),
            copy.cardioSuggestionReason(suggestion.reason),
          ),
          const SizedBox(height: MayosSpacing.sm),
          CardioWalkComparison(
            beforeLabel: copy.cardioSuggestionNow,
            before: suggestion.before,
            afterLabel: copy.cardioSuggestionNew,
            after: suggestion.now,
          ),
          const SizedBox(height: MayosSpacing.sm),
          Row(
            children: <Widget>[
              Expanded(
                child: MayosButton(
                  key: const Key('coach_cardio_suggestion_later'),
                  label: copy.cardioSuggestionLater,
                  variant: MayosButtonVariant.secondary,
                  onPressed: decide == null ? null : () => decide(false),
                ),
              ),
              const SizedBox(width: MayosSpacing.sm),
              Expanded(
                child: MayosButton(
                  key: const Key('coach_cardio_suggestion_use'),
                  label: copy.cardioSuggestionUse,
                  onPressed: decide == null ? null : () => decide(true),
                ),
              ),
            ],
          ),
          const SizedBox(height: MayosSpacing.sm),
          Text(
            copy.cardioSuggestionNote,
            style: MayosTypography.of(context)
                .caption
                .copyWith(color: MayosTheme.of(context).textSecondary),
          ),
        ],
      ),
    );
  }
}
