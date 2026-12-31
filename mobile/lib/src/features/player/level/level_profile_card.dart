import 'package:flutter/material.dart';

import '../../../core/api_client.dart';
import '../../../core/app_failure.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/level_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/level_answer_rows.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_choice_card.dart';
import '../../../core/ui/mayos_error_text.dart';

/// The Player's level on Profile, with the check and an easier level (#1289).
class LevelProfileCard extends StatelessWidget {
  const LevelProfileCard({
    super.key,
    required this.level,
    required this.bodyweightOnly,
    required this.onCheck,
    required this.onChooseEasier,
  });

  final PlayerLevel level;
  final bool bodyweightOnly;
  final VoidCallback? onCheck;
  final VoidCallback? onChooseEasier;

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return MayosCard(
      key: const Key('profile_level_card'),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          MergeSemantics(
            child: Semantics(
              header: true,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(copy.yourLevel,
                      style:
                          type.bodySecondary.copyWith(color: c.textSecondary)),
                  Text(copy.level(level.level),
                      style: type.pageHeading.copyWith(color: c.textPrimary)),
                ],
              ),
            ),
          ),
          if (level.liftsCouldRaise) ...<Widget>[
            const SizedBox(height: MayosSpacing.xxs),
            Text(copy.addLiftsLine,
                style: type.bodySecondary.copyWith(color: c.textSecondary)),
          ],
          const SizedBox(height: MayosSpacing.sm),
          LevelAnswerRows(
            rows: copy.profileRows(level, bodyweightOnly: bodyweightOnly),
          ),
          const SizedBox(height: MayosSpacing.md),
          MayosButton(
            key: const Key('profile_level_check'),
            label: copy.checkYourLevel,
            onPressed: onCheck,
          ),
          if (level.easierLevels.isNotEmpty) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            MayosButton(
              key: const Key('profile_level_easier'),
              label: copy.chooseEasierLevel,
              variant: MayosButtonVariant.secondary,
              onPressed: onChooseEasier,
            ),
          ],
        ],
      ),
    );
  }
}

/// Lets the Player pick a level below their own. Resolves to the saved level,
/// or null when they cancel.
Future<PlayerLevel?> showEasierLevelPicker(
  BuildContext context, {
  required PlayerLevel level,
  required bool playerControlsProgram,
  required Future<PlayerLevel> Function(String level) onSave,
}) =>
    showModalBottomSheet<PlayerLevel>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (BuildContext context) => _EasierLevelSheet(
        level: level,
        playerControlsProgram: playerControlsProgram,
        onSave: onSave,
      ),
    );

class _EasierLevelSheet extends StatefulWidget {
  const _EasierLevelSheet({
    required this.level,
    required this.playerControlsProgram,
    required this.onSave,
  });

  final PlayerLevel level;
  final bool playerControlsProgram;
  final Future<PlayerLevel> Function(String level) onSave;

  @override
  State<_EasierLevelSheet> createState() => _EasierLevelSheetState();
}

class _EasierLevelSheetState extends State<_EasierLevelSheet> {
  String? _selected;
  bool _saving = false;
  FailureMessage? _failure;

  Future<void> _save(String level) async {
    setState(() {
      _saving = true;
      _failure = null;
    });
    try {
      final PlayerLevel saved = await widget.onSave(level);
      if (mounted) Navigator.of(context).pop(saved);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _failure = mutationFailureMessage(error);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final LevelCopy copy = LevelCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final TextStyle quiet = type.bodySecondary.copyWith(color: c.textSecondary);
    final String? selected = _selected;
    return SingleChildScrollView(
      padding: const EdgeInsets.all(MayosSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Semantics(
            header: true,
            child: Text(copy.chooseEasierLevel,
                style: type.pageHeading
                    .copyWith(color: c.textPrimary, fontSize: 24)),
          ),
          const SizedBox(height: MayosSpacing.xxs),
          Text(copy.levelNow(widget.level.level), style: quiet),
          const SizedBox(height: MayosSpacing.md),
          for (final String level in widget.level.easierLevels) ...<Widget>[
            MayosChoiceCard(
              key: Key('easier_level_$level'),
              title: copy.level(level),
              subtitle: copy.easierLevelDetail(level),
              selected: level == selected,
              onTap: _saving ? null : () => setState(() => _selected = level),
            ),
            const SizedBox(height: MayosSpacing.sm),
          ],
          Text(
            widget.playerControlsProgram
                ? copy.easierLevelRebuild
                : copy.coachControlsProgram,
            style: quiet,
          ),
          const SizedBox(height: MayosSpacing.xs),
          Text(copy.easierLevelMoveUp, style: quiet),
          if (_failure != null) ...<Widget>[
            const SizedBox(height: MayosSpacing.sm),
            MayosErrorText(
              displayCopyOf(context).failureMessage(_failure!),
              style: type.bodySecondary,
            ),
          ],
          const SizedBox(height: MayosSpacing.lg),
          MayosButton(
            key: const Key('easier_level_save'),
            label: copy.saveLevel,
            loading: _saving,
            onPressed:
                _saving || selected == null ? null : () => _save(selected),
          ),
          const SizedBox(height: MayosSpacing.xs),
          MayosButton(
            key: const Key('easier_level_cancel'),
            label: copy.cancel,
            variant: MayosButtonVariant.tertiary,
            onPressed: _saving ? null : () => Navigator.of(context).pop(),
          ),
        ],
      ),
    );
  }
}
