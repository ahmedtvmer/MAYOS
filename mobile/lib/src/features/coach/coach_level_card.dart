import 'package:flutter/material.dart';

import '../../core/display_language/copy_context.dart';
import '../../core/display_language/level_copy.dart';
import '../../core/models.dart';
import '../../core/theme/mayos_spacing.dart';
import '../../core/theme/mayos_theme.dart';
import '../../core/theme/mayos_typography.dart';
import '../../core/ui/level_answer_rows.dart';
import '../../core/ui/mayos_card.dart';
import '../../core/ui/mayos_section_header.dart';

/// The Player's level and the answers behind it, for their Coach (#1289).
class CoachLevelCard extends StatelessWidget {
  const CoachLevelCard({super.key, required this.level});

  final PlayerLevel level;

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final List<(String, String)> rows = copy.coachRows(level);
    final String? source = switch (level.source) {
      'training_years' => copy.coachNoCheck,
      'chosen' => copy.coachChosen,
      _ => null,
    };
    return MayosCard(
      key: const Key('coach_level_card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          MayosSectionHeader(
            title: copy.coachTitle,
            padding: const EdgeInsets.only(bottom: MayosSpacing.xxs),
          ),
          Text(
            copy.level(level.level),
            style: type.sectionHeading.copyWith(color: c.textPrimary),
          ),
          if (source != null)
            Text(source,
                style: type.bodySecondary.copyWith(color: c.textSecondary)),
          if (rows.isNotEmpty) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            LevelAnswerRows(rows: rows),
          ],
          const SizedBox(height: MayosSpacing.xs),
          Text(copy.coachProgramNote,
              style: type.caption.copyWith(color: c.textMuted)),
        ],
      ),
    );
  }
}
