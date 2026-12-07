import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/display_language/copy_context.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../providers.dart';
import '../../../router.dart';

/// Home's "Needs attention" cards: self-coach slip alerts for a lifter
/// without a Coach (#741, ADR 123).
///
/// Each card offers one next step and "Ask the assistant"; nothing changes the
/// program or targets from here. Dismissing hides a card until that slip gets
/// worse. The server sends nothing while a Coach is assigned, so the card
/// shows only for self-coached lifters. A failed load shows nothing.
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
      if (mounted) setState(() => _alerts = alerts);
    } on Object {
      // Home stays usable without the card.
    }
  }

  Future<void> _dismiss(String kind) async {
    final List<Map<String, dynamic>> before = _alerts;
    setState(() => _alerts = <Map<String, dynamic>>[
          for (final Map<String, dynamic> alert in _alerts)
            if (alert['kind'] != kind) alert,
        ]);
    try {
      await ref.read(apiClientProvider).dismissSelfAlert(kind);
    } on Object {
      if (mounted) setState(() => _alerts = before);
    }
  }

  void _openTab(PlayerShellTab tab) =>
      ref.read(playerShellTabProvider.notifier).state = tab.index;

  @override
  Widget build(BuildContext context) {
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
            Text(ar ? 'يحتاج انتباهك' : 'Needs attention',
                style: type.label.copyWith(color: c.textSecondary)),
            for (final Map<String, dynamic> alert in _alerts)
              _AlertRow(
                key: ValueKey<String>('needs_attention.${alert['kind']}'),
                copy: SlipAlertCopy.of(alert, arabic: ar),
                onPrimary: () => _primary(context, alert['kind'] as String?),
                onAsk: () => context.go(chatPath),
                onDismiss: () => _dismiss(alert['kind'] as String),
                dismissLabel: ar ? 'إخفاء' : 'Dismiss',
                askLabel: ar ? 'اسأل المساعد' : 'Ask the assistant',
              ),
          ],
        ),
      ),
    );
  }

  void _primary(BuildContext context, String? kind) {
    switch (kind) {
      case 'missed_days':
        context.go(profilePath);
      case 'regression':
      case 'stall':
        _openTab(PlayerShellTab.program);
      case 'nutrition':
        _openTab(PlayerShellTab.nutrition);
      default:
        context.go(chatPath);
    }
  }
}

class _AlertRow extends StatelessWidget {
  const _AlertRow({
    super.key,
    required this.copy,
    required this.onPrimary,
    required this.onAsk,
    required this.onDismiss,
    required this.dismissLabel,
    required this.askLabel,
  });

  final SlipAlertCopy copy;
  final VoidCallback onPrimary;
  final VoidCallback onAsk;
  final VoidCallback onDismiss;
  final String dismissLabel;
  final String askLabel;

  @override
  Widget build(BuildContext context) {
    final MayosTypography type = MayosTypography.of(context);
    return Padding(
      padding: const EdgeInsets.only(top: MayosSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(child: Text(copy.title, style: type.exerciseTitle)),
              IconButton(
                key: const ValueKey<String>('needs_attention.dismiss'),
                tooltip: dismissLabel,
                constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                icon: const Icon(Icons.close),
                onPressed: onDismiss,
              ),
            ],
          ),
          Text(copy.sentence, style: type.body),
          const SizedBox(height: MayosSpacing.sm),
          Wrap(
            spacing: MayosSpacing.sm,
            runSpacing: MayosSpacing.xs,
            children: <Widget>[
              if (copy.action != null)
                MayosButton(label: copy.action!, onPressed: onPrimary, expand: false),
              MayosButton(
                label: askLabel,
                onPressed: onAsk,
                variant: MayosButtonVariant.secondary,
                expand: false,
              ),
            ],
          ),
        ],
      ),
    );
  }
}

/// Blunt Egyptian copy for one slip alert, in AR and EN (owner choice,
/// 2026-11-29). It names the slip and the next step; it never comments on the
/// body, only on the log, the trend or the training.
class SlipAlertCopy {
  const SlipAlertCopy({required this.title, required this.sentence, this.action});

  final String title;
  final String sentence;

  /// The one concrete next step; null when "Ask the assistant" is the step.
  final String? action;

  static SlipAlertCopy of(Map<String, dynamic> alert, {required bool arabic}) {
    final Map<String, dynamic> d =
        Map<String, dynamic>.from(alert['details'] as Map? ?? const <String, dynamic>{});
    String n(String key) {
      final Object? value = d[key];
      if (value is num) return value == value.roundToDouble() ? value.toInt().toString() : value.toString();
      return '$value';
    }

    switch (alert['kind']) {
      case 'missed_days':
        return arabic
            ? SlipAlertCopy(title: 'فين يا عم؟',
                sentence: '${n('days')} أيام ورا بعض من غير تمرين.. كده مش هينفع خالص.',
                action: 'غيّر أيام تدريبك')
            : SlipAlertCopy(title: 'Where have you been?',
                sentence: "${n('days')} planned days skipped in a row. This isn't how results happen.",
                action: 'Shift your training days');
      case 'regression':
        final String lift = '${d['exercise_name'] ?? (arabic ? 'التمرين' : 'Your lift')}';
        return arabic
            ? SlipAlertCopy(title: '$lift رجع لورا',
                sentence: 'أضعف من أحسن رقم ليك بـ ${n('drop_percent')}%.. في حاجة غلط بتعملها.',
                action: 'استبدل التمرين')
            : SlipAlertCopy(title: '$lift went backwards',
                sentence: "${n('drop_percent')}% weaker than your best. Something you're doing isn't working.",
                action: 'Swap the lift');
      case 'stall':
        return arabic
            ? SlipAlertCopy(title: 'نفس الأرقام تاني',
                sentence: '${n('sessions')} حصص ومفيش جديد.. إنت بتروح وخلاص.',
                action: 'استبدل التمرين')
            : SlipAlertCopy(title: 'Same numbers again',
                sentence: "${n('sessions')} sessions and nothing new. You're just going through the motions.",
                action: 'Swap the lift');
      case 'nutrition':
        final bool offTarget = d['reason'] == 'off_target';
        if (arabic) {
          return offTarget
              ? SlipAlertCopy(title: '${n('days')} أيام بعيد عن الخطة',
                  sentence: 'إنت عارف المفروض تاكل إيه.. وده مش هو.',
                  action: 'راجع أهدافك')
              : SlipAlertCopy(title: '${n('days')} أيام من غير تسجيل؟',
                  sentence: 'ناسي ولا بتهرب؟ مش هتستخبى من اللي أكلته.',
                  action: 'سجّل اليوم');
        }
        return offTarget
            ? SlipAlertCopy(title: '${n('days')} days off your plan',
                sentence: "You know what you should be eating. This isn't it.",
                action: 'Review targets')
            : SlipAlertCopy(title: '${n('days')} days without logging?',
                sentence: "Forgot, or avoiding it? Skipping the log won't hide what you ate.",
                action: 'Log today');
      default:
        return arabic
            ? SlipAlertCopy(title: 'في الاتجاه الغلط',
                sentence: 'بعدت ${n('kg_further')} كجم عن هدفك.. أسبوعين تهاون.')
            : SlipAlertCopy(title: 'Wrong direction',
                sentence: '${n('kg_further')} kg further from your goal. Two weeks of slacking.');
    }
  }
}
