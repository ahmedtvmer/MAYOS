import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/active_program.dart';
import '../../../core/api_client.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/local_reminders.dart';
import '../../../core/models.dart';
import '../../../providers.dart';
import '../workout/active_workout_prompt.dart';

/// Guards the 20-minute nudge start against double-taps (#1196).
final StateProvider<bool> nudgeShortInFlightProvider = StateProvider<bool>(
  (ref) => false,
);

/// Runs a kind-push button once the app opens on it (#983):
/// `nudge=short` starts the 20-minute session (#984), `nudge=tomorrow` moves
/// today's session to tomorrow, and `voice=` answers the Strict trial.
/// Returns the action id that ran (`'tomorrow'`, `'short'`, `'strict'`,
/// `'gentle'`), or null if cancelled or unavailable; failures are told, never
/// thrown.
Future<String?> runNudgeAction(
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
        ? <(String, String)>[
            ('short', copy('20 min', '20 دقيقة')),
            ('tomorrow', copy('Tomorrow', 'بكرة')),
          ]
        : <(String, String)>[
            ('strict', copy('Keep Strict', 'كمّل حازم')),
            ('gentle', copy('Gentle', 'الهادي')),
          ];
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
    if (picked == null || !context.mounted) return null;
    return nudge == 'choose'
        ? runNudgeAction(context, ref, nudge: picked)
        : runNudgeAction(context, ref, voice: picked);
  }
  try {
    if (nudge == 'tomorrow') {
      final StateController<int> scheduleRevision =
          ref.read(trainingScheduleRevisionProvider.notifier);
      final StateController<int> nutritionRevision =
          ref.read(playerNutritionRevisionProvider.notifier);
      final bool remindersSupported =
          ref.read(localReminderSchedulerProvider).isSupported;
      final LocalReminderSync reminderSync =
          ref.read(localReminderSyncProvider);
      await api.moveWorkoutToTomorrow();
      if (scheduleRevision.mounted) {
        scheduleRevision.state++;
      }
      if (nutritionRevision.mounted) {
        nutritionRevision.state++;
      }
      if (remindersSupported) {
        unawaited(reminderSync.sync());
      }
      tell(copy('Moved to tomorrow. Today doesn\'t count against you.',
          'اتأجل لبكرة. النهارده مش هيتحسب عليك.'));
      return 'tomorrow';
    } else if (nudge == 'short') {
      final StateController<bool> inFlight =
          ref.read(nudgeShortInFlightProvider.notifier);
      if (inFlight.state) return null;
      inFlight.state = true;
      try {
        final String? accountId =
            ref.read(authControllerProvider).session?.account.accountId;
        if (accountId == null) {
          tell(copy('Couldn\'t do that now. Try again from Home.',
              'معرفناش نعملها دلوقتي. جرّب تاني من الرئيسية.'));
          return null;
        }
        final ActiveProgram active = await loadActiveProgram(
          api: api,
          cache: ref.read(workoutCacheStoreProvider),
          accountId: accountId,
        );
        if (!context.mounted) return null;
        final TrainingProgram? program = active.program;
        if (program == null) {
          tell(copy(
            'No program yet. Build one in Program first.',
            'لسه مفيش برنامج. اعمل برنامجك من تبويب البرنامج الأول.',
          ));
          return null;
        }
        ProgramDay? day;
        for (final ProgramDay candidate in program.days) {
          if (candidate.dayOrder == program.nextDayOrder &&
              candidate.weekOrder == program.currentWeek) {
            day = candidate;
            break;
          }
        }
        if (day == null) {
          tell(copy(
            'Couldn\'t find today\'s workout. Try starting from Home.',
            'ملقيناش تمرين النهارده. جرّب تبدأه من الرئيسية.',
          ));
          return null;
        }
        await startWorkoutFromDay(
          context,
          ref,
          day: day,
          programVersion: program.version,
          programWeekCount: program.weekCount,
          short: true,
        );
        return 'short';
      } finally {
        if (inFlight.mounted) {
          inFlight.state = false;
        }
      }
    } else if (voice == 'strict' || voice == 'gentle') {
      await api.choosePushVoice(voice!);
      ref.read(pushStatusCacheProvider.notifier).state = null;
      tell(voice == 'strict'
          ? copy('Strict it is. 💪', 'تمام، الحازم. 💪')
          : copy('Back to Gentle.', 'رجعنا للهادي.'));
      return voice;
    }
    return null;
  } on ApiException catch (error) {
    tell(error.statusCode == 409
        ? copy('Today\'s workout is already logged 💪', 'تمرين النهارده متسجل 💪')
        : copy('Couldn\'t do that now. Try again from Home.',
            'معرفناش نعملها دلوقتي. جرّب تاني من الرئيسية.'));
    return null;
  } on Object {
    tell(copy('Couldn\'t do that now. Try again from Home.',
        'معرفناش نعملها دلوقتي. جرّب تاني من الرئيسية.'));
    return null;
  }
}
