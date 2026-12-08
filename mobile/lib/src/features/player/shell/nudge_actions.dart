import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/active_program.dart';
import '../../../core/display_language/controller.dart';
import '../../../providers.dart';
import '../../../router.dart';

/// Runs a kind-push button once the app opens on it (#983):
/// `nudge=short` starts the 20-minute session (#984), `nudge=tomorrow` moves
/// today's session to tomorrow, and `voice=` answers the Strict trial.
/// Returns once the action ran; failures are told, never thrown.
Future<void> runNudgeAction(
  BuildContext context,
  WidgetRef ref, {
  String? nudge,
  String? voice,
}) async {
  final bool ar = ref.read(displayLanguageProvider).startsWith('ar');
  String copy(String en, String arabic) => ar ? arabic : en;
  final ScaffoldMessengerState? messenger = ScaffoldMessenger.maybeOf(context);
  void tell(String text) =>
      messenger?.showSnackBar(SnackBar(content: Text(text)));
  final ApiClient api = ref.read(apiClientProvider);
  // A tap on the message itself (iPhone web push has no buttons): offer the
  // same choices here.
  if (nudge == 'choose' || voice == 'ask') {
    final List<(String, String)> options = nudge == 'choose'
        ? <(String, String)>[('short', copy('20 min', '20 دقيقة')), ('tomorrow', copy('Tomorrow', 'بكرة'))]
        : <(String, String)>[('strict', copy('Keep Strict', 'كمّل حازم')), ('gentle', copy('Gentle', 'الهادي'))];
    final String? picked = await showModalBottomSheet<String>(
      context: context,
      builder: (BuildContext sheet) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Text(
                nudge == 'choose'
                    ? copy('Busy day? 🙂', 'يومك زحمة؟ 🙂')
                    : copy('Two weeks of Strict', 'أسبوعين بالأسلوب الحازم'),
                style: Theme.of(sheet).textTheme.titleMedium,
              ),
              const SizedBox(height: 12),
              for (final (String id, String label) in options)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: OutlinedButton(
                    key: ValueKey<String>('nudge_choice.$id'),
                    onPressed: () => Navigator.of(sheet).pop(id),
                    child: Text(label),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
    if (picked == null || !context.mounted) return;
    return nudge == 'choose'
        ? runNudgeAction(context, ref, nudge: picked)
        : runNudgeAction(context, ref, voice: picked);
  }
  try {
    if (nudge == 'tomorrow') {
      await api.moveWorkoutToTomorrow();
      tell(copy('Moved to tomorrow. Today doesn\'t count against you.',
          'اتأجل لبكرة. النهارده مش هيتحسب عليك.'));
    } else if (nudge == 'short') {
      final String? accountId =
          ref.read(authControllerProvider).session?.account.accountId;
      if (accountId == null) return;
      final ActiveProgram active = await loadActiveProgram(
        api: api,
        cache: ref.read(workoutCacheStoreProvider),
        accountId: accountId,
      );
      final int? day = active.program?.nextDayOrder;
      if (day == null || !context.mounted) return;
      context.push('$logWorkoutPath/$day?short=1');
    } else if (voice == 'strict' || voice == 'gentle') {
      await api.choosePushVoice(voice!);
      ref.read(pushStatusCacheProvider.notifier).state = null;
      tell(voice == 'strict'
          ? copy('Strict it is. 💪', 'تمام، الحازم. 💪')
          : copy('Back to Gentle.', 'رجعنا للهادي.'));
    }
  } on ApiException catch (error) {
    tell(error.statusCode == 409
        ? copy('Today\'s workout is already logged 💪', 'تمرين النهارده متسجل 💪')
        : copy('Couldn\'t do that now. Try again from Home.',
            'معرفناش نعملها دلوقتي. جرّب تاني من الرئيسية.'));
  }
}
