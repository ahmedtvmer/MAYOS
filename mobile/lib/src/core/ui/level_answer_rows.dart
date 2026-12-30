import 'package:flutter/material.dart';

import '../theme/mayos_spacing.dart';
import '../theme/mayos_theme.dart';
import '../theme/mayos_typography.dart';

/// Label and value rows on the level cards (#1289). A value that doesn't fit
/// beside its label moves to the next line.
class LevelAnswerRows extends StatelessWidget {
  const LevelAnswerRows({super.key, required this.rows});

  final List<(String, String)> rows;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextStyle style = MayosTypography.of(context).bodySecondary;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        for (final (String label, String value) in rows)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xxs),
            child: MergeSemantics(
              child: Wrap(
                alignment: WrapAlignment.spaceBetween,
                spacing: MayosSpacing.md,
                children: <Widget>[
                  Text(label, style: style.copyWith(color: c.textSecondary)),
                  Text(value, style: style.copyWith(color: c.textPrimary)),
                ],
              ),
            ),
          ),
      ],
    );
  }
}
