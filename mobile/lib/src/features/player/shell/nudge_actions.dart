import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/active_program.dart';
import '../../../core/api_client.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/move_workout_copy.dart';
import '../../../core/local_reminders.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_theme.dart';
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
  final MoveWorkoutCopy moveCopy = MoveWorkoutCopy(isArabic: ar);
  final DateTime today = ref.read(clockProvider)();
  // A tap on the message itself (iPhone web push has no buttons): offer the
  // same choices here.
  if (nudge == 'choose' || voice == 'ask') {
    final List<(String, String)> options = nudge == 'choose'
        ? <(String, String)>[
            ('short', copy('20 min', '20 دقيقة')),
            ('tomorrow', moveCopy.moveTo(MoveWorkoutCopy.dayAfter(today))),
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
              if (nudge == 'choose')
                Text(
                  moveCopy.todayIs(today),
                  style: Theme.of(sheet).textTheme.bodyMedium?.copyWith(
                      color: MayosTheme.of(sheet).textSecondary),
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
      final MayosThemeExtension colors = MayosTheme.of(context);
      final ProviderContainer container =
          ProviderScope.containerOf(context, listen: false);
      final String? accountId =
          ref.read(authControllerProvider).session?.account.accountId;
      final ScheduledPause? move = await api.moveWorkoutToTomorrow();
      if (scheduleRevision.mounted) {
        scheduleRevision.state++;
      }
      if (nutritionRevision.mounted) {
        nutritionRevision.state++;
      }
      if (remindersSupported) {
        unawaited(reminderSync.sync());
      }
      // The server names the days: it moved the Player's own "today".
      final DateTime from =
          DateTime.tryParse(move?.startsOn ?? '') ?? today;
      final DateTime to = DateTime.tryParse(move?.movedTo ?? '') ??
          MoveWorkoutCopy.dayAfter(from);
      messenger
        ?..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(
          key: const ValueKey<String>('moved_workout.message'),
          content: Text(moveCopy.moved(from, to)),
          duration: const Duration(seconds: 10),
          persist: false,
          action: SnackBarAction(
            label: moveCopy.undo,
            textColor: colors.isDark ? colors.textPrimary : colors.surface,
            onPressed: () => unawaited(_undoMove(
              container,
              messenger,
              moveCopy,
              accountId: accountId,
            )),
          ),
        ));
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

/// Undo on Home's rest-day card (#1320): today's move is taken back.
Future<void> undoMovedWorkout(BuildContext context) {
  final ProviderContainer container =
      ProviderScope.containerOf(context, listen: false);
  return _undoMove(
    container,
    ScaffoldMessenger.maybeOf(context),
    MoveWorkoutCopy(
        isArabic: container.read(displayLanguageProvider).startsWith('ar')),
    accountId: container.read(authControllerProvider).session?.account.accountId,
  );
}

/// Works from the app's container, because the message with Undo can outlive
/// the screen that showed it. Another account signed in since then keeps its
/// own schedule. Failures are told, never thrown.
Future<void> _undoMove(
  ProviderContainer container,
  ScaffoldMessengerState? messenger,
  MoveWorkoutCopy copy, {
  required String? accountId,
}) async {
  void tell(String text) {
    if (messenger == null || !messenger.mounted) return;
    messenger
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(text)));
  }

  try {
    if (container.read(authControllerProvider).session?.account.accountId !=
        accountId) {
      return;
    }
    final DateTime today = container.read(clockProvider)();
    final bool undone =
        await container.read(apiClientProvider).undoMoveToTomorrow();
    container.read(trainingScheduleRevisionProvider.notifier).state++;
    container.read(playerNutritionRevisionProvider.notifier).state++;
    if (container.read(localReminderSchedulerProvider).isSupported) {
      unawaited(container.read(localReminderSyncProvider).sync());
    }
    tell(undone ? copy.back(today) : copy.nothingToUndo);
  } on Object {
    tell(copy.undoFailed);
  }
}
