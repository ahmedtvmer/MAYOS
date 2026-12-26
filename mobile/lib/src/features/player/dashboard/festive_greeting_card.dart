import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/display_language/catalog.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/festive_copy.dart';
import '../../../core/festive_look.dart';
import '../../../core/theme/mayos_colors.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/festive_art.dart';
import '../../../core/ui/mayos_card.dart';
import 'home_question_store.dart';

/// The New Year greeting on Home (#1273), closed once per occasion. It stays away while Home shows a health or missed-training card,
/// where a cheerful line about lifting would be wrong.
class FestiveGreetingCard extends ConsumerWidget {
  const FestiveGreetingCard({super.key, required this.trainedIn2027});

  /// Whether the Player's latest workout is already in the new year.
  final bool trainedIn2027;

  static const Key cardKey = ValueKey<String>('home.festiveGreeting');

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final FestiveSeason? season = watchFestiveSeason(ref);
    if (season == null ||
        ref
            .watch(festiveLookProvider)
            .closedOccasions
            .contains(season.occasionId) ||
        ref.watch(trainingPausedVisibleProvider) ||
        ref.watch(needsAttentionVisibleProvider)) {
      return const SizedBox.shrink();
    }
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosCopy copy = displayCopyOf(context);
    final Color gold =
        c.isDark ? MayosPalette.festiveGold : MayosPalette.festiveGoldText;
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        key: cardKey,
        borderColor: gold,
        padding: const EdgeInsetsDirectional.fromSTEB(14, 10, 4, 10),
        child: Row(
          children: <Widget>[
            Festive2027(
              height: 30,
              numberColor: c.textPrimary,
              plateColor: gold,
              holeColor: c.surface,
            ),
            const SizedBox(width: MayosSpacing.sm),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    copy.festiveCardTitle,
                    style: MayosTypography.of(context).body.copyWith(
                          fontWeight: FontWeight.w700,
                          color: c.textPrimary,
                        ),
                  ),
                  Text(
                    copy.festiveCardLine(trainedIn2027: trainedIn2027),
                    style: MayosTypography.of(context)
                        .bodySecondary
                        .copyWith(color: c.textSecondary),
                  ),
                ],
              ),
            ),
            IconButton(
              tooltip: copy.festiveCardClose,
              onPressed: () =>
                  ref.read(festiveLookProvider.notifier).closeGreeting(season),
              icon: Icon(Icons.close, size: 20, color: c.textSecondary),
            ),
          ],
        ),
      ),
    );
  }
}
