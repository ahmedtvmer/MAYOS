import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/move_workout_copy.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../shell/nudge_actions.dart';
import 'home_question_store.dart';

/// Home's "Needs attention" cards: self-coach slip alerts for a lifter
/// without a Coach (#741, ADR 123).
///
/// Each card offers one way forward and "Not now"; only Tomorrow and Busy
/// week change anything (the schedule). "Not now" hides a card until that
/// slip gets worse. Slips show only for self-coached lifters; the notes about
/// quieter nudges and the Strict trial show for everyone. A failed load shows
/// nothing.
class NeedsAttentionCard extends ConsumerStatefulWidget {
  const NeedsAttentionCard({super.key});

  static const Key cardKey = ValueKey<String>('needs_attention');

  @override
  ConsumerState<NeedsAttentionCard> createState() => _NeedsAttentionCardState();
}

class _NeedsAttentionCardState extends ConsumerState<NeedsAttentionCard> {
  List<Map<String, dynamic>> _alerts = const <Map<String, dynamic>>[];

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    try {
      final List<Map<String, dynamic>> alerts =
          await ref.read(apiClientProvider).selfAlerts();
      if (mounted) {
        setState(() => _alerts = alerts);
        ref.read(needsAttentionVisibleProvider.notifier).state =
            alerts.isNotEmpty;
      }
    } on Object {
      // Home stays usable without the card.
    }
  }

  Future<void> _dismiss(String kind) async {
    final List<Map<String, dynamic>> before = _alerts;
    final List<Map<String, dynamic>> after = <Map<String, dynamic>>[
      for (final Map<String, dynamic> alert in _alerts)
        if (alert['kind'] != kind) alert,
    ];
    setState(() => _alerts = after);
    ref.read(needsAttentionVisibleProvider.notifier).state = after.isNotEmpty;
    try {
      await ref.read(apiClientProvider).dismissSelfAlert(kind);
    } on Object {
      if (mounted) {
        setState(() => _alerts = before);
        ref.read(needsAttentionVisibleProvider.notifier).state =
            before.isNotEmpty;
      }
    }
  }

  void _openTab(PlayerShellTab tab) =>
      ref.read(playerShellTabProvider.notifier).state = tab.index;

  @override
  Widget build(BuildContext context) {
    ref.listen<int>(trainingScheduleRevisionProvider, (_, __) {
      unawaited(_load());
    });
    if (_alerts.isEmpty) return const SizedBox.shrink();
    final bool ar = displayCopyOf(context).isArabic;
    final MayosThemeExtension c = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        key: NeedsAttentionCard.cardKey,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(ar ? 'محتاج انتباهك' : 'Needs attention',
                style: type.label.copyWith(color: c.textSecondary)),
            for (final Map<String, dynamic> alert in _alerts)
              _AlertRow(
                key: ValueKey<String>('needs_attention.${alert['kind']}'),
                copy: SlipAlertCopy.of(alert,
                    arabic: ar, today: ref.watch(clockProvider)()),
                onAction: (String id) => _act(context, alert['kind'] as String, id),
                onDismiss: () => _dismiss(alert['kind'] as String),
                dismissLabel: ar ? 'مش دلوقتي' : 'Not now',
              ),
          ],
        ),
      ),
    );
  }

  /// One way forward (#983). Tomorrow and Busy week change the schedule, so
  /// the card goes once they are done; the rest only open a screen.
  Future<void> _act(BuildContext context, String kind, String id) async {
    switch (id) {
      case 'short':
        await runNudgeAction(context, ref, nudge: 'short');
      case 'tomorrow':
        final String? ran = await runNudgeAction(context, ref, nudge: 'tomorrow');
        if (ran == 'tomorrow') {
          await _dismiss(kind);
        }
      case 'pause_week':
        final bool ar = displayCopyOf(context).isArabic;
        final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(context);
        try {
          await ref.read(apiClientProvider).pauseThisWeek();
          messenger?.showSnackBar(SnackBar(content: Text(ar
              ? 'الأسبوع ده متوقف. الستريك محفوظ.'
              : 'This week is paused. Your streak is safe.')));
          await _dismiss(kind);
        } on Object {
          messenger?.showSnackBar(SnackBar(content: Text(ar
              ? 'معرفناش نوقف الأسبوع دلوقتي. جرّب تاني.'
              : "Couldn't pause the week now. Try again.")));
        }
      case 'program':
        _openTab(PlayerShellTab.program);
      case 'nutrition':
        _openTab(PlayerShellTab.nutrition);
      case 'settings':
        await _dismiss(kind);
        if (context.mounted) unawaited(context.push(settingsPath));
      default:
        if (kind == 'regression') {
          // Ask the coach (#1048): a ready question in the composer, and the
          // card is gone when the Player comes back to Home. A failed dismiss
          // still opens the chat; the card may return on the next load.
          final Map<String, dynamic>? alert = _alertOf(kind);
          ref.read(chatComposerPrefillProvider.notifier).state =
              regressionQuestion(alert ?? const <String, dynamic>{},
                  arabic: displayCopyOf(context).isArabic);
          unawaited(_dismiss(kind));
        }
        context.go(chatPath);
    }
  }

  Map<String, dynamic>? _alertOf(String kind) {
    for (final Map<String, dynamic> alert in _alerts) {
      if (alert['kind'] == kind) return alert;
    }
    return null;
  }
}

/// The question Ask the coach types for a "felt heavier today" card (#1048).
String regressionQuestion(Map<String, dynamic> alert, {required bool arabic}) {
  final Object? details = alert['details'];
  final Object? name = details is Map ? details['exercise_name'] : null;
  final String? lift =
      name is String && name.trim().isNotEmpty ? name.trim() : null;
  if (arabic) {
    return '${lift ?? 'التمرين'} كان تقيل النهارده. أغيّر حاجة في التمرين الجاي؟';
  }
  return 'My ${lift ?? 'lift'} felt heavier today. '
      'Should I change anything for my next session?';
}

class _AlertRow extends StatelessWidget {
  const _AlertRow({
    super.key,
    required this.copy,
    required this.onAction,
    required this.onDismiss,
    required this.dismissLabel,
  });

  final SlipAlertCopy copy;
  final void Function(String id) onAction;
  final VoidCallback onDismiss;
  final String dismissLabel;

  @override
  Widget build(BuildContext context) {
    final MayosTypography type = MayosTypography.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: MayosSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(copy.title, style: type.exerciseTitle),
          Text(copy.sentence, style: type.body),
          const SizedBox(height: MayosSpacing.sm),
          Wrap(
            spacing: MayosSpacing.sm,
            runSpacing: MayosSpacing.xs,
            children: <Widget>[
              for (int index = 0; index < copy.actions.length; index++)
                MayosButton(
                  key: ValueKey<String>('needs_attention.action.${copy.actions[index].id}'),
                  label: copy.actions[index].label,
                  onPressed: () => onAction(copy.actions[index].id),
                  // Grey, never red (#983): no filled red button here.
                  variant: MayosButtonVariant.secondary,
                  expand: false,
                ),
              MayosButton(
                key: const ValueKey<String>('needs_attention.dismiss'),
                label: dismissLabel,
                onPressed: onDismiss,
                variant: MayosButtonVariant.tertiary,
                expand: false,
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Kind copy for one Needs attention card (#983, samples approved
/// 2026-12-04): no blame, no count of missed days, one way forward. Grey,
/// never red. It never comments on the body, only on the log or the training.
class SlipAlertCopy {
  const SlipAlertCopy({required this.title, required this.sentence, this.actions = const <SlipAction>[]});

  final String title;
  final String sentence;

  /// The ways forward, first one primary; "Not now" is always added.
  final List<SlipAction> actions;

  static SlipAlertCopy of(
    Map<String, dynamic> alert, {
    required bool arabic,
    required DateTime today,
  }) {
    final MoveWorkoutCopy move = MoveWorkoutCopy(isArabic: arabic);
    final Map<String, dynamic> d =
        Map<String, dynamic>.from(alert['details'] as Map? ?? const <String, dynamic>{});
    final String lift = '${d['exercise_name'] ?? (arabic ? 'التمرين' : 'Your lift')}';
    SlipAction act(String id, String en, String ar) => SlipAction(id, arabic ? ar : en);
    switch (alert['kind']) {
      case 'missed_days':
        return SlipAlertCopy(
          title: arabic ? 'أيام زحمة؟ 🙂' : 'Busy few days? 🙂',
          sentence: move.busyDays(today),
          actions: <SlipAction>[
            act('short', '20 min', '20 دقيقة'),
            SlipAction('tomorrow', move.moveTo(MoveWorkoutCopy.dayAfter(today))),
            act('pause_week', 'Busy week?', 'أسبوع زحمة؟'),
          ],
        );
      case 'regression':
        return SlipAlertCopy(
          title: arabic ? '$lift كان تقيل النهارده' : '$lift felt heavier today',
          sentence: arabic ? 'يوم وحش عادي، بيحصل لأي حد.' : 'One off day is normal.',
          actions: <SlipAction>[act('chat', 'Ask the coach', 'اسأل الكوتش')],
        );
      case 'stall':
        return SlipAlertCopy(
          title: arabic ? '$lift ثابت بقاله فترة' : '$lift has held steady for a while',
          sentence: arabic ? 'تغيير صغير ممكن يحرّكه.' : 'A small change can restart it.',
          actions: <SlipAction>[act('program', 'See options', 'شوف الاختيارات')],
        );
      case 'nutrition':
        if (d['reason'] == 'off_target') {
          return SlipAlertCopy(
            title: arabic ? 'أكل الأسبوع ده' : "This week's food",
            sentence: arabic ? 'أكل الأسبوع ده بعد شوية عن أهدافك.' : "This week's food ran a bit off your targets.",
            actions: <SlipAction>[act('nutrition', 'Review targets', 'راجع أهدافك')],
          );
        }
        return SlipAlertCopy(
          title: arabic ? 'سجل الأكل' : 'Your Food log',
          sentence: arabic ? 'سجّل أكل النهارده في ضغطتين، ولو بالتقريب.' : "Two taps to log today's food, even a rough guess.",
          actions: <SlipAction>[act('nutrition', 'Log food', 'سجّل الأكل')],
        );
      case 'quieter':
        return SlipAlertCopy(
          title: arabic ? 'هنقلل الإشعارات' : "We'll go quieter",
          sentence: arabic ? 'هنقلل الإشعارات. ترجّعها وقت ما تحب.' : "We'll go quieter. Turn it back up anytime.",
          actions: <SlipAction>[act('settings', 'Reminders settings', 'إعدادات التذكيرات')],
        );
      case 'voice_returned':
        return SlipAlertCopy(
          title: arabic ? 'رجعنا للهادي' : 'Back to Gentle',
          sentence: arabic
              ? 'الأسبوعين بالأسلوب الحازم خلصوا، فالتذكيرات رجعت هادية. تقدر تغيّره من الإعدادات.'
              : 'Your two weeks of Strict ended, so reminders are Gentle again. Change it anytime in Settings.',
          actions: <SlipAction>[act('settings', 'Settings', 'الإعدادات')],
        );
      default:
        return SlipAlertCopy(
          title: arabic ? 'وزنك' : 'Your weight',
          sentence: arabic ? 'وزنك ماشي عكس هدفك.' : 'Your weight is moving the other way from your goal.',
          actions: <SlipAction>[act('chat', 'Talk it through', 'نتكلم فيها')],
        );
    }
  }
}

/// One way forward on a card: [id] says what it does, [label] what it reads.
class SlipAction {
  const SlipAction(this.id, this.label);

  final String id;
  final String label;
}
