import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../providers.dart';
import '../../../router.dart';
import 'home_question_store.dart';

/// "Training paused" on doctor's orders (#1038): on Home as a card and in
/// Settings as the Training status row. "My doctor cleared me" ends the pause
/// and opens chat, where the assistant asks which movements hurt.
///
/// Shows nothing while training is not paused or the status fails to load.
class TrainingPausedCard extends ConsumerStatefulWidget {
  const TrainingPausedCard({super.key, this.settingsRow = false});

  static const Key cardKey = ValueKey<String>('training_paused');
  static const Key clearedButtonKey = ValueKey<String>('training_paused.cleared');

  /// The Settings "Training status" row instead of the Home card.
  final bool settingsRow;

  @override
  ConsumerState<TrainingPausedCard> createState() => _TrainingPausedCardState();
}

class _TrainingPausedCardState extends ConsumerState<TrainingPausedCard> {
  bool _paused = false;
  bool _resuming = false;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      final TrainingPauseStatus status =
          await ref.read(apiClientProvider).injuryFollowupStatus();
      if (mounted) {
        setState(() => _paused = status.trainingPaused);
        if (!widget.settingsRow) {
          ref.read(trainingPausedVisibleProvider.notifier).state =
              status.trainingPaused;
        }
      }
    } on Object {
      // Home and Settings stay usable without the card.
    }
  }

  Future<void> _cleared() async {
    final bool ar = displayCopyOf(context).isArabic;
    final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(context);
    setState(() => _resuming = true);
    try {
      final TrainingPauseStatus status = await ref
          .read(apiClientProvider)
          .resumeTrainingFromDoctorPause(language: ar ? 'ar' : 'en');
      if (!mounted) return;
      setState(() {
        _paused = status.trainingPaused;
        _resuming = false;
      });
      if (!widget.settingsRow) {
        ref.read(trainingPausedVisibleProvider.notifier).state =
            status.trainingPaused;
      }
      context.go(chatPath);
    } on Object {
      if (!mounted) return;
      setState(() => _resuming = false);
      messenger?.showSnackBar(SnackBar(
          content: Text(ar
              ? 'معرفناش نرجّع التمرين دلوقتي. جرّب تاني.'
              : "Couldn't turn training back on now. Try again.")));
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!_paused) return const SizedBox.shrink();
    final bool ar = displayCopyOf(context).isArabic;
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final Widget button = MayosButton(
      key: TrainingPausedCard.clearedButtonKey,
      label: ar ? 'الدكتور سمحلي' : 'My doctor cleared me',
      loading: _resuming,
      onPressed: _resuming ? null : _cleared,
    );
    return Padding(
      padding: EdgeInsets.only(
          bottom: widget.settingsRow ? MayosSpacing.xl : MayosSpacing.md),
      child: MayosCard(
        key: TrainingPausedCard.cardKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(
                widget.settingsRow
                    ? (ar ? 'حالة التمرين: متوقف' : 'Training status: paused')
                    : (ar ? 'التمرين متوقف' : 'Training paused'),
                style: type.label.copyWith(color: c.textSecondary)),
            const SizedBox(height: MayosSpacing.xs),
            Text(ar
                ? 'امشي على كلام الدكتور. برنامجك وتذكيراتك متوقفين لحد ما يسمحلك.'
                : 'Follow your doctor. Your program and reminders are paused until you are cleared.'),
            const SizedBox(height: MayosSpacing.sm),
            button,
          ],
        ),
      ),
    );
  }
}
