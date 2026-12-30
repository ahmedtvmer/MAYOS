import 'package:flutter/material.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';

/// The tag on a Focus extra (#550); a tap opens why it is on this day.
///
/// Not a Material chip: a chip keeps its label on one line, and measures its
/// height at a wider width than the label gets, so a long label is cut off.
class FocusExtraTag extends StatelessWidget {
  const FocusExtraTag({super.key, required this.extra});

  final FocusExtra extra;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final BorderRadius radius = BorderRadius.circular(10);
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: Semantics(
        button: true,
        container: true,
        child: InkWell(
          key: const Key('focus_extra_tag'),
          onTap: () => _showReason(context),
          borderRadius: radius,
          child: ConstrainedBox(
            constraints: const BoxConstraints(
              minWidth: kMayosMinTapTarget,
              minHeight: kMayosMinTapTarget,
            ),
            child: Center(
              widthFactor: 1,
              heightFactor: 1,
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xxs),
                child: Ink(
                  key: const Key('focus_extra_tag_box'),
                  padding: const EdgeInsets.symmetric(
                    horizontal: MayosSpacing.sm,
                    vertical: MayosSpacing.xs,
                  ),
                  decoration: BoxDecoration(
                    color: c.isDark ? c.surface : c.secondarySurface,
                    borderRadius: radius,
                    border: Border.all(color: c.textMuted),
                  ),
                  child: Text(
                    displayCopyOf(context).focusExtraTag(
                      extra.muscle,
                      isWeeklySession: extra.isWeeklySession,
                    ),
                    style: MayosTypography.of(context)
                        .caption
                        .copyWith(color: c.textSecondary),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  void _showReason(BuildContext context) {
    final String language = displayCopyOf(context).languageCode;
    showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        content: Text(
          extra.reason.resolve(language),
          key: const Key('focus_extra_reason'),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: Text(
              MaterialLocalizations.of(dialogContext).closeButtonLabel,
            ),
          ),
        ],
      ),
    );
  }
}
