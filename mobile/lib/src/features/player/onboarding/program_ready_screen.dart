import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/api_client.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/program_ready_copy.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/ui/mayos_scaffold.dart';
import '../../../providers.dart';
import '../../../router.dart';
import '../dashboard/home_planning.dart';

/// What setup hands to [ProgramReadyScreen].
class ProgramReadyArguments {
  const ProgramReadyArguments({
    required this.programName,
    required this.weeklyFrequency,
    required this.xpAwarded,
    this.openChat = false,
  });

  final String programName;
  final int weeklyFrequency;

  /// 0 hides the XP card.
  final int xpAwarded;

  /// Chat holds the first injury follow-up question, so it opens next (#1038).
  final bool openChat;
}

/// "Your program is ready": the week, the first XP and the way to the first
/// workout, shown once when setup ends (#1359).
class ProgramReadyScreen extends ConsumerStatefulWidget {
  const ProgramReadyScreen({required this.arguments, super.key});

  final ProgramReadyArguments arguments;

  @override
  ConsumerState<ProgramReadyScreen> createState() => _ProgramReadyScreenState();
}

class _ProgramReadyScreenState extends ConsumerState<ProgramReadyScreen> {
  /// The week is a preview of what Home and Program show, so a slow or missing
  /// answer leaves it out and never holds the Player here.
  static const Duration _wait = Duration(seconds: 5);

  String? _name;
  List<ProgramDay> _days = const <ProgramDay>[];
  TrainingSchedule? _schedule;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    Future<void>.microtask(_load);
  }

  Future<void> _load() async {
    final ApiClient api = ref.read(apiClientProvider);
    Future<T?> optional<T>(Future<T?> read) =>
        read.timeout(_wait).then<T?>((T? value) => value,
            onError: (Object _) => null);
    final Future<PlayerProfile?> profile = optional(api.profile());
    final Future<TrainingProgram?> program = optional(api.activeProgram());
    final Future<TrainingSchedule?> schedule = optional(api.trainingSchedule());
    final String? name = (await profile)?.preferredName;
    final TrainingProgram? active = await program;
    final TrainingSchedule? saved = await schedule;
    if (!mounted) return;
    setState(() {
      _name = name;
      _schedule = saved;
      _days = _firstWeek(active);
      _loading = false;
    });
  }

  static List<ProgramDay> _firstWeek(TrainingProgram? program) {
    if (program == null || program.days.isEmpty) return const <ProgramDay>[];
    final int week = program.days
        .map((ProgramDay day) => day.weekOrder)
        .reduce((int a, int b) => a < b ? a : b);
    return program.days
        .where((ProgramDay day) => day.weekOrder == week)
        .toList()
      ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));
  }

  /// The weekdays of the next [count] workouts, today first; empty without a
  /// weekly schedule.
  List<int> _weekdays(DateTime now, int count) {
    if (_schedule?.current?.weekdays.isEmpty ?? true) return const <int>[];
    final List<int> weekdays = <int>[];
    for (int offset = 0; offset < 31 && weekdays.length < count; offset++) {
      final DateTime date = DateTime(now.year, now.month, now.day + offset);
      if (isTrainingDay(_schedule, date)) weekdays.add(date.weekday);
    }
    return weekdays;
  }

  void _continue() =>
      context.go(widget.arguments.openChat ? chatPath : homePath);

  @override
  Widget build(BuildContext context) {
    final ProgramReadyCopy copy =
        ProgramReadyCopy(displayCopyOf(context).languageCode);
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    final DateTime now = ref.watch(clockProvider)();
    final List<int> weekdays = _weekdays(now, _days.length);
    final int? first = weekdays.isEmpty ? null : weekdays.first;
    final bool today = first == now.weekday;
    return MayosScaffold(
      key: const Key('program_ready_screen'),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : ListView(
              padding: const EdgeInsets.all(MayosSpacing.lg),
              children: <Widget>[
                Text(copy.title(_name),
                    style: type.display
                        .copyWith(fontSize: 30, color: colors.textPrimary)),
                const SizedBox(height: MayosSpacing.xs),
                Text(
                  copy.subtitle(widget.arguments.programName,
                      widget.arguments.weeklyFrequency),
                  style: type.body.copyWith(color: colors.textSecondary),
                ),
                if (_days.isNotEmpty) ...<Widget>[
                  const SizedBox(height: MayosSpacing.lg),
                  MayosCard(
                    child: Column(
                      children: <Widget>[
                        for (int i = 0; i < _days.length; i++) ...<Widget>[
                          if (i > 0) Divider(height: 1, color: colors.border),
                          Padding(
                            padding: const EdgeInsets.symmetric(
                                vertical: MayosSpacing.md),
                            child: Row(
                              children: <Widget>[
                                Expanded(
                                  child: Text(_days[i].dayName,
                                      style: type.body.copyWith(
                                          color: colors.textPrimary)),
                                ),
                                if (i < weekdays.length)
                                  Text(
                                    displayCopyOf(context)
                                        .weekdayShort(weekdays[i]),
                                    style: type.bodySecondary.copyWith(
                                        color: colors.textSecondary),
                                  ),
                              ],
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
                if (widget.arguments.xpAwarded > 0) ...<Widget>[
                  const SizedBox(height: MayosSpacing.lg),
                  _XpCard(xp: widget.arguments.xpAwarded, copy: copy),
                ],
              ],
            ),
      bottomBar: _loading
          ? null
          : SafeArea(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(MayosSpacing.lg,
                    MayosSpacing.sm, MayosSpacing.lg, MayosSpacing.md),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    if (_days.isNotEmpty && first != null) ...<Widget>[
                      Text(
                        copy.firstWorkout(_days.first.dayName,
                            weekday: today ? null : first),
                        textAlign: TextAlign.center,
                        style: type.body.copyWith(color: colors.textPrimary),
                      ),
                      const SizedBox(height: MayosSpacing.sm),
                    ],
                    MayosButton(
                      key: const Key('program_ready_continue'),
                      label: widget.arguments.openChat
                          ? displayCopyOf(context).continueAction
                          : today
                              ? copy.seeToday
                              : copy.seeFirst,
                      onPressed: _continue,
                    ),
                  ],
                ),
              ),
            ),
    );
  }
}

class _XpCard extends StatelessWidget {
  const _XpCard({required this.xp, required this.copy});

  final int xp;
  final ProgramReadyCopy copy;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final MayosTypography type = MayosTypography.of(context);
    return Container(
      key: const Key('program_ready_xp'),
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        color: colors.surface,
        border: Border.all(color: colors.accent),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Row(
        children: <Widget>[
          CircleAvatar(
            radius: 38,
            backgroundColor: colors.accent,
            child: Text(
              '+$xp\nXP',
              textAlign: TextAlign.center,
              textDirection: TextDirection.ltr,
              style: type.exerciseTitle.copyWith(color: Colors.white),
            ),
          ),
          const SizedBox(width: MayosSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(copy.earned(xp),
                    style: type.sectionHeading
                        .copyWith(color: colors.textPrimary)),
                Text(copy.earnMore,
                    style: type.bodySecondary
                        .copyWith(color: colors.textSecondary)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
