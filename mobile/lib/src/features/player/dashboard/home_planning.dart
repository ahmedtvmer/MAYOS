import '../../../core/models.dart';
import '../../../core/display_language/catalog.dart';
import '../../../core/training_status_projection.dart';

/// Pure planning rules for the Home "next session" block (#53).
///
/// Kept free of widgets and providers so the mapping can be unit-tested.
///
/// The device wall clock is the source of "today"; the schedule's timezone is
/// informational only, because the app carries no IANA timezone database to
/// convert the device's wall clock into a different zone. When the device and
/// schedule zones match (the common case) this is exact.

/// The editorial greeting for the hour, without inventing a name. No account
/// field exposes a display/preferred name, so Home greets neutrally.
String greetingFor(DateTime now) => MayosCopy('en').greetingFor(now);

/// The identity and performed date of one logged workout, used to derive the
/// next program day from data the app already has: the latest committed session
/// from the ledger and any queued/committed local drafts. No weekday→program-day
/// mapping is invented: ordered program days are not tied to weekdays.
class TrainedDay {
  const TrainedDay({
    this.dayOrder,
    this.weekOrder,
    this.programVersion,
    this.dayName,
    required this.performedDate,
    required this.updatedAt,
  });

  /// The ledger `day_order` when the source carries one (drafts do; the
  /// committed-session read does not, so [dayName] is used instead).
  final int? dayOrder;
  final int? weekOrder;
  final int? programVersion;

  /// The day name written at commit (`split_name` / draft `day_name`).
  final String? dayName;

  final String performedDate;
  final String updatedAt;

  /// Builds the trained-day view from an existing workout draft.
  factory TrainedDay.fromDraft(WorkoutDraft draft) => TrainedDay(
        dayOrder: draft.dayOrder,
        weekOrder: draft.weekOrder,
        programVersion: draft.programVersion,
        dayName: draft.dayName,
        performedDate: draft.performedDate,
        updatedAt: draft.updatedAt,
      );

  /// Builds the trained-day view from the server's latest committed session.
  factory TrainedDay.fromLatestSession(LatestSession session) => TrainedDay(
        dayOrder: session.dayOrder,
        weekOrder: session.weekOrder,
        programVersion: session.programVersion,
        dayName: session.splitName,
        performedDate: session.sessionDate,
        // The ledger exposes no update timestamp; the performed date is the only
        // tiebreak available, and a same-day draft wins with its own.
        updatedAt: session.sessionDate,
      );
}

/// Whether [date] is a training day under [schedule] (#1196).
///
/// Without a weekly schedule, returns true so Home keeps its existing
/// behaviour. With a schedule, a date is a training day when:
/// - no workout was moved away from it (no pause with `movedTo != null`
///   covering it),
/// - it is not a `movedTo` day covered by another pause (e.g. a busy week), and
/// - it is either in the weekly training days or a `movedTo` target day.
///
/// An ordinary pause on a normal weekly day keeps today's Home behaviour.
bool isTrainingDay(TrainingSchedule? schedule, DateTime date) {
  final List<int> weekdays = _sortedWeekdays(schedule);
  if (weekdays.isEmpty) {
    return true;
  }
  final String iso = _isoDate(date);
  final List<ScheduledPause> pauses = schedule!.pauses;
  final bool movedAway = pauses.any(
    (ScheduledPause pause) =>
        pause.movedTo != null &&
        iso.compareTo(pause.startsOn) >= 0 &&
        iso.compareTo(pause.endsOn) <= 0,
  );
  if (movedAway) {
    return false;
  }
  final bool isMovedTo =
      pauses.any((ScheduledPause pause) => pause.movedTo == iso);
  if (isMovedTo) {
    final bool coveredByPause = pauses.any(
      (ScheduledPause pause) =>
          iso.compareTo(pause.startsOn) >= 0 &&
          iso.compareTo(pause.endsOn) <= 0,
    );
    return !coveredByPause;
  }
  return weekdays.contains(date.weekday);
}

/// The move Tomorrow made on [date], or null (#1320).
ScheduledPause? workoutMovedFrom(TrainingSchedule? schedule, DateTime date) {
  final String iso = _isoDate(date);
  for (final ScheduledPause pause in schedule?.pauses ?? const <ScheduledPause>[]) {
    if (pause.movedTo != null && pause.startsOn == iso && pause.endsOn == iso) {
      return pause;
    }
  }
  return null;
}

/// [schedule] without the moves the Player trained on anyway (#1320).
///
/// The server cancels such a move when the workout arrives; this gives the
/// same answer while a workout logged offline still waits on the phone.
TrainingSchedule? withoutTrainedMoves(
  TrainingSchedule? schedule,
  Iterable<TrainedDay> trained,
) {
  if (schedule == null) return null;
  final Set<String> dates = <String>{
    for (final TrainedDay day in trained) day.performedDate,
  };
  bool cancelled(ScheduledPause pause) =>
      pause.movedTo != null &&
      pause.startsOn == pause.endsOn &&
      dates.contains(pause.startsOn);
  if (!schedule.pauses.any(cancelled)) return schedule;
  return TrainingSchedule(
    current: schedule.current,
    versions: schedule.versions,
    pauses: <ScheduledPause>[
      for (final ScheduledPause pause in schedule.pauses)
        if (!cancelled(pause)) pause,
    ],
  );
}

/// The weekday (1=Mon..7=Sun) of the first training day on or after [from],
/// accounting for moved workouts, or null without a weekly schedule.
int? nextTrainingWeekday(TrainingSchedule? schedule, DateTime from) {
  final List<int> sorted = _sortedWeekdays(schedule);
  if (sorted.isEmpty) {
    return null;
  }
  for (int offset = 0; offset < 31; offset++) {
    final DateTime candidate = DateTime(from.year, from.month, from.day + offset);
    if (isTrainingDay(schedule, candidate)) {
      return candidate.weekday;
    }
  }
  return nextScheduledWeekday(sorted, from);
}

String _isoDate(DateTime date) {
  final String year = date.year.toString().padLeft(4, '0');
  final String month = date.month.toString().padLeft(2, '0');
  final String day = date.day.toString().padLeft(2, '0');
  return '$year-$month-$day';
}

/// The next expected training weekday (1=Mon..7=Sun) at or after [now]'s
/// weekday, wrapping to the following week. [weekdays] must be non-empty and
/// sorted ascending.
int nextScheduledWeekday(List<int> weekdays, DateTime now) {
  final int today = now.weekday;
  for (final int day in weekdays) {
    if (day >= today) {
      return day;
    }
  }
  return weekdays.first;
}

/// The label for the next-session block: a bare "Next session" without a weekly
/// schedule, or "Next session · Tue" once a schedule exists.
///
/// The label is independent of which program day is next.
String nextSessionLabel(TrainingSchedule? schedule, DateTime now,
    {bool isArabic = false}) {
  final int? next = nextTrainingWeekday(schedule, now);
  return MayosCopy(isArabic ? 'ar' : 'en').nextSessionLabel(next);
}

/// The ordered program day after the one most recently trained, wrapping to
/// Day 1 after the last day.
///
/// The last trained day is the latest of [trained] (the server's committed
/// session and local drafts) by performed date. It is matched to the program by
/// `day_order` when present, else by day name (case-insensitive). When nothing
/// matches — a program change, or no history at all — Day 1 is the honest
/// starting point. Days are ordered by `day_order`, not by weekday.
ProgramDay? selectNextDay(
  TrainingProgram program,
  Iterable<TrainedDay> trained,
) {
  if (program.days.isEmpty) {
    return null;
  }
  if (program.weekCount > 1) {
    return _nextLocallyKnownWeekDay(program, trained);
  }
  final List<ProgramDay> ordered = List<ProgramDay>.of(program.days)
    ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));
  final TrainedDay? last = latestTrainedDay(trained);
  if (last == null) {
    return ordered.first;
  }
  final int index = _indexOfTrainedDay(ordered, last);
  if (index < 0) {
    // The last trained day is no longer part of the program; restart at Day 1.
    return ordered.first;
  }
  return ordered[(index + 1) % ordered.length];
}

/// The `day_order`s of [weekOrder] the Player already trained (#1360).
///
/// A one-week program repeats, so only workouts of [now]'s Saturday-to-Friday
/// week count. [trained] adds workouts the server's list does not have yet.
Set<int> doneDayOrders(
  TrainingProgram program,
  int weekOrder,
  Iterable<TrainedDay> trained,
  DateTime now,
) {
  if (program.weekCount > 1) {
    return <int>{
      for (final ProgramDay day in program.days)
        if (day.weekOrder == weekOrder &&
            (weekOrder < program.currentWeek ||
                (weekOrder == program.currentWeek &&
                    day.dayOrder < program.nextDayOrder)))
          day.dayOrder,
      for (final TrainedProgramDay day in program.trainedDays)
        if (day.weekOrder == weekOrder) day.dayOrder,
      for (final TrainedDay day in trained)
        if ((day.programVersion == null ||
                day.programVersion == program.version) &&
            (day.weekOrder ?? 1) == weekOrder &&
            day.dayOrder != null)
          day.dayOrder!,
    };
  }
  final DateTime start = saturdayWeekStart(now);
  final String first = _isoDate(start);
  final String nextWeek =
      _isoDate(DateTime(start.year, start.month, start.day + 7));
  bool thisWeek(String? date) =>
      date != null &&
      date.compareTo(first) >= 0 &&
      date.compareTo(nextWeek) < 0;
  return <int>{
    for (final TrainedProgramDay day in program.trainedDays)
      if (thisWeek(day.performedDate)) day.dayOrder,
    for (final TrainedDay session in trained)
      if (thisWeek(session.performedDate))
        for (final ProgramDay day in program.days)
          if (day.dayOrder == session.dayOrder &&
              (session.dayName == null || session.dayName == day.dayName))
            day.dayOrder,
  };
}

ProgramDay? _nextLocallyKnownWeekDay(
  TrainingProgram program,
  Iterable<TrainedDay> trained,
) {
  final List<TrainedDay> sessions = trained.toList(growable: false);
  final List<ProgramDay> days = program.days
      .where((ProgramDay day) => day.weekOrder == program.currentWeek)
      .toList()
    ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));
  if (days.isEmpty) return null;
  final Set<int> completed = <int>{
    for (final ProgramDay day in days)
      if (day.dayOrder < program.nextDayOrder) day.dayOrder,
  };
  completed.addAll(
    sessions.where((TrainedDay session) {
      return (session.programVersion == null ||
              session.programVersion == program.version) &&
          (session.weekOrder ?? 1) == program.currentWeek &&
          session.dayOrder != null;
    }).map((TrainedDay session) => session.dayOrder!),
  );
  for (final ProgramDay day in days) {
    if (!completed.contains(day.dayOrder)) return day;
  }

  final List<int> weekOrders = program.weeks.isNotEmpty
      ? program.weeks.map((ProgramWeek week) => week.weekOrder).toList()
      : program.days.map((ProgramDay day) => day.weekOrder).toSet().toList();
  weekOrders.sort();
  int? nextWeekOrder;
  for (final int weekOrder in weekOrders) {
    if (weekOrder > program.currentWeek) {
      nextWeekOrder = weekOrder;
      break;
    }
  }
  if (nextWeekOrder != null) {
    final List<ProgramDay> nextWeekDays = program.days
        .where((ProgramDay day) => day.weekOrder == nextWeekOrder)
        .toList()
      ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));
    if (nextWeekDays.isNotEmpty) return nextWeekDays.first;
  }

  final int lastWeekOrder = weekOrders.isEmpty ? program.currentWeek : weekOrders.last;
  final List<ProgramDay> lastWeekDays = program.days
      .where((ProgramDay day) => day.weekOrder == lastWeekOrder)
      .toList()
    ..sort((ProgramDay a, ProgramDay b) => a.dayOrder.compareTo(b.dayOrder));
  if (lastWeekDays.isEmpty) return days.first;
  final List<TrainedDay> lastWeekSessions = sessions.where((TrainedDay session) {
    return (session.programVersion == null ||
            session.programVersion == program.version) &&
        (session.weekOrder ?? 1) == lastWeekOrder &&
        session.dayOrder != null;
  }).toList();
  final int? latestOrder = lastTrainedDayOrder(lastWeekSessions);
  final int index = lastWeekDays.indexWhere(
    (ProgramDay day) => day.dayOrder == latestOrder,
  );
  return index < 0 ? lastWeekDays.first : lastWeekDays[(index + 1) % lastWeekDays.length];
}

int _indexOfTrainedDay(List<ProgramDay> ordered, TrainedDay trained) {
  final int? order = trained.dayOrder;
  if (order != null) {
    final int byOrder =
        ordered.indexWhere((ProgramDay day) => day.dayOrder == order);
    if (byOrder >= 0) {
      return byOrder;
    }
  }
  final String? name = trained.dayName;
  if (name != null && name.trim().isNotEmpty) {
    final String needle = name.trim().toLowerCase();
    return ordered.indexWhere(
        (ProgramDay day) => day.dayName.trim().toLowerCase() == needle);
  }
  return -1;
}

/// The most recently performed trained day, or null when [trained] is empty.
/// Later performed dates win; equal dates fall back to the later `updatedAt`, so
/// a same-day double session still progresses.
TrainedDay? latestTrainedDay(Iterable<TrainedDay> trained) {
  TrainedDay? latest;
  for (final TrainedDay day in trained) {
    if (latest == null || _isAfter(day, latest)) {
      latest = day;
    }
  }
  return latest;
}

/// The `day_order` of the most recently performed trained day, or null when
/// [trained] is empty or the latest source carries no order.
int? lastTrainedDayOrder(Iterable<TrainedDay> trained) =>
    latestTrainedDay(trained)?.dayOrder;

bool _isAfter(TrainedDay candidate, TrainedDay current) {
  final int byDate = candidate.performedDate.compareTo(current.performedDate);
  if (byDate != 0) {
    return byDate > 0;
  }
  return candidate.updatedAt.compareTo(current.updatedAt) > 0;
}

List<int> _sortedWeekdays(TrainingSchedule? schedule) {
  final List<int>? raw = schedule?.current?.weekdays;
  if (raw == null || raw.isEmpty) {
    return const <int>[];
  }
  return List<int>.of(raw)..sort();
}

/// The schedule's training weekdays (1=Mon..7=Sun), sorted; empty without a
/// schedule. Home treats a scheduled week that leaves today out as a rest day
/// (#790).
List<int> scheduledWeekdays(TrainingSchedule? schedule) =>
    _sortedWeekdays(schedule);
