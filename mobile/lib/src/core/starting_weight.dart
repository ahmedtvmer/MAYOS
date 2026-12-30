import 'package:flutter/foundation.dart' show immutable;

import 'active_workout.dart';
import 'baselines.dart';
import 'models.dart';

/// Help with the first weight on an exercise the Player never logged (#1290).
///
/// Everything here is worked out on the device from the Active workout: its
/// program payload, its frozen baselines and its ticked rows. Nothing is
/// stored and nothing is written into a cell, so an edit or an untick is
/// reflected at once and it all works offline.

/// Weight steps by Equipment value, matched the way the server's
/// `EQUIPMENT_INCREMENTS` is (agent/progression_engine.py).
/// `tests/fixtures/equipment_steps.json` checks both copies, and lists every
/// Equipment value in the Exercise library.
const Map<String, double> _equipmentStepsKg = <String, double>{
  'dumbbell': 2,
  'kettlebell': 4,
};
const double _defaultStepKg = 2.5;

/// The weight of an empty bar: a barbell loaded to this or more never gets a
/// suggestion below it.
const double _emptyBarKg = 20;

/// With no effort logged, a step above this share of the weight is too big.
const double _largestUnratedStep = 0.15;

double equipmentStepKg(String? equipment) {
  final String normalized = (equipment ?? '').toLowerCase();
  for (final MapEntry<String, double> entry in _equipmentStepsKg.entries) {
    if (normalized.contains(entry.key)) return entry.value;
  }
  return _defaultStepKg;
}

/// Equipment values that never get the help: there is no weight to choose, or
/// (weighted, assisted) the kg is not the load the Player lifts. A cable
/// exercise with a rope handle is `cable`, so `rope` is only jump ropes,
/// battle ropes and climbing.
const Set<String> _noStartingWeightEquipment = <String>{
  'assisted',
  'band',
  'body weight',
  'bosu ball',
  'elliptical machine',
  'resistance band',
  'roller',
  'rope',
  'skierg machine',
  'stability ball',
  'stationary bike',
  'stepmill machine',
  'tire',
  'upper body ergometer',
  'weighted',
  'wheel roller',
};

/// Whether more kg makes the exercise harder, so a weight can be suggested.
/// On an assisted machine more kg is easier; its equipment is a plain machine,
/// so only the name tells.
bool isWeightBasedExercise({
  required String? equipment,
  required String exerciseName,
}) {
  final String normalized = (equipment ?? '').trim().toLowerCase();
  return !_noStartingWeightEquipment.contains(normalized) &&
      !exerciseName.toLowerCase().contains('assisted');
}

/// What one working set asks for.
@immutable
class SetTarget {
  const SetTarget({
    required this.repsMin,
    required this.repsMax,
    required this.rir,
  });

  final int repsMin;
  final int repsMax;
  final double rir;

  double get middleReps => (repsMin + repsMax) / 2;
}

/// The reps the Player should be able to do with a good first weight: the
/// middle of the range plus the reps to leave. A half rounds up, which gives
/// a lighter weight.
int startingWeightReps(SetTarget target) =>
    (target.middleReps + target.rir + 0.5).floor();

enum StartingWeightNoteKind { hint, up, stay, down, moreReps, fewerReps }

/// The one note a card shows: [reps] for the hint, [weightKg] for the rest.
@immutable
class StartingWeightNote {
  const StartingWeightNote.hint(int this.reps)
      : kind = StartingWeightNoteKind.hint,
        weightKg = null;

  const StartingWeightNote.nextSet(this.kind, double this.weightKg)
      : reps = null;

  final StartingWeightNoteKind kind;
  final int? reps;
  final double? weightKg;
}

/// The next set's weight after [weightKg] × [reps] with [rir] left (null when
/// not rated), for the next set's [target].
StartingWeightNote nextSetWeight({
  required double weightKg,
  required int reps,
  required double? rir,
  required SetTarget target,
  required String? equipment,
}) {
  final double step = equipmentStepKg(equipment);
  final double lightest = _lightestWeightKg(weightKg, step, equipment);
  if (rir == null) {
    return _nextSetUnrated(weightKg, reps, target, step, lightest);
  }
  // Same formula and the same RIR ceiling as the e1RM the app already uses.
  final double couldDo = reps + (rir > 4 ? 4 : rir);
  final double e1rm = weightKg * (1 + couldDo / 30);
  double repsAt(double weight) => (e1rm / weight - 1) * 30;
  double weightAt(int steps) => weightKg + steps * step;

  final double ideal = e1rm / (1 + (target.middleReps + target.rir) / 30);
  final int nearest = ((ideal - weightKg) / step + 0.5).floor();
  const double tolerance = 1e-9;

  if (couldDo > target.repsMax + target.rir) {
    int steps = nearest < 1 ? 1 : nearest;
    final double fewestReps = target.repsMin + target.rir - 1 - tolerance;
    while (steps > 0 && repsAt(weightAt(steps)) < fewestReps) {
      steps -= 1;
    }
    return _note(
      steps > 0 ? StartingWeightNoteKind.up : StartingWeightNoteKind.moreReps,
      weightAt(steps),
    );
  }
  final double fewestReps = target.repsMin + target.rir;
  // Nothing left when at least 1.5 was asked for: the same limit as the
  // server's RPE_OVERSHOOT_DELOAD.
  if (couldDo < fewestReps || (rir <= 0 && target.rir >= 1.5)) {
    int steps = nearest > -1 ? -1 : nearest;
    while (weightAt(steps) > lightest &&
        repsAt(weightAt(steps)) < fewestReps - tolerance) {
      steps -= 1;
    }
    while (steps < 0 && weightAt(steps) < lightest) {
      steps += 1;
    }
    return _note(
      steps < 0 ? StartingWeightNoteKind.down : StartingWeightNoteKind.fewerReps,
      weightAt(steps),
    );
  }
  return _note(StartingWeightNoteKind.stay, weightKg);
}

/// Without an effort only the reps can move the weight, one step at a time: a
/// blank is never guessed (#111).
StartingWeightNote _nextSetUnrated(
  double weightKg,
  int reps,
  SetTarget target,
  double step,
  double lightest,
) {
  if (reps >= target.repsMax) {
    return step / weightKg <= _largestUnratedStep
        ? _note(StartingWeightNoteKind.up, weightKg + step)
        : _note(StartingWeightNoteKind.moreReps, weightKg);
  }
  if (reps < target.repsMin) {
    return weightKg - step >= lightest
        ? _note(StartingWeightNoteKind.down, weightKg - step)
        : _note(StartingWeightNoteKind.fewerReps, weightKg);
  }
  return _note(StartingWeightNoteKind.stay, weightKg);
}

StartingWeightNote _note(StartingWeightNoteKind kind, double weightKg) =>
    StartingWeightNote.nextSet(kind, round2(weightKg));

double _lightestWeightKg(double weightKg, double step, String? equipment) {
  final String normalized = (equipment ?? '').toLowerCase();
  // An EZ bar weighs less than a straight one, so its floor is one step.
  final bool straightBar =
      normalized.contains('barbell') && !normalized.contains('ez');
  return straightBar && weightKg >= _emptyBarKg ? _emptyBarKg : step;
}

/// The Coach's load for the zero-based working set [setNumber], or null.
ProgramLoad? programLoadForSet(ProgramExercise exercise, int setNumber) {
  int groupEnd = 0;
  for (final Map<String, dynamic> group in exercise.setGroups) {
    groupEnd += (group['sets'] as num?)?.toInt() ?? 0;
    if (setNumber < groupEnd) {
      final dynamic rawLoad = group['load'];
      return rawLoad is Map<String, dynamic>
          ? ProgramLoad.fromJson(rawLoad)
          : exercise.setGroups.length > 1
              ? null
              : exercise.load;
    }
  }
  return exercise.load;
}

/// The target of the zero-based working set [setNumber], with the applied
/// deload's effort limit, as the row shows it. Null without a rep range.
SetTarget? _targetForSet(
  ActiveWorkout workout,
  ActiveWorkoutExercise exercise,
  int setNumber,
) {
  final Map<String, dynamic> payload = exercise.exercise;
  final Map<String, dynamic>? group = _groupForSet(payload, setNumber);
  final Map<String, dynamic> range = group ?? payload;
  final String prefix = group == null ? 'target_' : '';
  final int repsMin = (range['${prefix}reps_min'] as num?)?.toInt() ?? 0;
  final int repsMax = (range['${prefix}reps_max'] as num?)?.toInt() ?? repsMin;
  if (repsMin <= 0 || repsMax < repsMin) return null;
  final double fallbackRir = exercise.prescriptionHint?.rir ??
      10 - clampRpe((payload['target_rpe'] as num?)?.toDouble() ?? 8.5);
  final double? deloadRpe =
      workout.deload?.isApplied == true ? workout.deload?.intensityCapRpe : null;
  final double rir = group == null
      ? fallbackRir
      : deloadRpe != null
          ? 10 - deloadRpe
          : (group['target_rir'] as num?)?.toDouble() ?? fallbackRir;
  return SetTarget(repsMin: repsMin, repsMax: repsMax, rir: rir);
}

/// The set group of a working set; sets added past the plan use the last one.
Map<String, dynamic>? _groupForSet(Map<String, dynamic> payload, int setNumber) {
  Map<String, dynamic>? last;
  int groupEnd = 0;
  for (final dynamic group
      in payload['set_groups'] as List<dynamic>? ?? const <dynamic>[]) {
    if (group is! Map<String, dynamic>) continue;
    last = group;
    groupEnd += (group['sets'] as num?)?.toInt() ?? 0;
    if (setNumber < groupEnd) break;
  }
  return last;
}

/// Whether the Player has never logged a working set of this exercise, here or
/// in another card of this workout. False when the history is unknown.
bool _isFirstTime(ActiveWorkout workout, int exerciseIndex) {
  final ActiveWorkoutExercise exercise = workout.exercises[exerciseIndex];
  if (!workout.historyKnown ||
      exercise.prescriptionHint?.weightKg != null ||
      (workout.baselines[exercise.exerciseId]?.sessionsLogged ?? 0) > 0) {
    return false;
  }
  for (int i = 0; i < workout.exercises.length; i++) {
    if (i != exerciseIndex &&
        workout.exercises[i].exerciseId == exercise.exerciseId &&
        workout.exercises[i].sets.any(_isLoggedWorkingSet)) {
      return false;
    }
  }
  return true;
}

bool _isLoggedWorkingSet(ActiveWorkoutSet set) =>
    set.ticked && set.countsAsWorkingSet;

/// What one card shows: its [note], and the faded KG value of the working sets
/// still to do.
@immutable
class StartingWeightGuide {
  const StartingWeightGuide({
    this.note,
    this.fadedWeightsKg = const <String, double>{},
  });

  static const StartingWeightGuide none = StartingWeightGuide();

  final StartingWeightNote? note;

  /// Faded weights by set row id. A hint only: ticking an empty cell still
  /// opens the keypad.
  final Map<String, double> fadedWeightsKg;
}

StartingWeightGuide startingWeightGuide(
  ActiveWorkout workout,
  int exerciseIndex,
) {
  final ActiveWorkoutExercise exercise = workout.exercises[exerciseIndex];
  if (!isWeightBasedExercise(
    equipment: exercise.equipment,
    exerciseName: exercise.exerciseName,
  )) {
    return StartingWeightGuide.none;
  }
  final List<ActiveWorkoutSet> working = <ActiveWorkoutSet>[
    for (final ActiveWorkoutSet set in exercise.sets)
      if (set.isWorkingRow) set,
  ];
  final int nextNumber =
      working.indexWhere((ActiveWorkoutSet set) => !set.ticked);
  if (nextNumber < 0) return StartingWeightGuide.none;

  final Map<String, double> coachWeights =
      _coachWeights(workout, exercise, working);
  if (!_isFirstTime(workout, exerciseIndex)) {
    return StartingWeightGuide(fadedWeightsKg: coachWeights);
  }

  final List<ActiveWorkoutSet> logged =
      working.where(_isLoggedWorkingSet).toList(growable: false);
  final SetTarget? target = _targetForSet(workout, exercise, nextNumber);
  final bool coachSetNext = coachWeights.containsKey(working[nextNumber].id);
  StartingWeightNote? note;
  if (!coachSetNext && target != null) {
    if (logged.isEmpty) {
      note = StartingWeightNote.hint(startingWeightReps(target));
    } else if (logged.length == 1) {
      note = nextSetWeight(
        weightKg: logged.single.weightKg,
        reps: logged.single.reps,
        rir: logged.single.rir,
        target: target,
        equipment: exercise.equipment,
      );
    }
  }
  final double? followed =
      logged.length > 1 ? logged.last.weightKg : note?.weightKg;
  return StartingWeightGuide(
    note: note,
    fadedWeightsKg: <String, double>{
      if (followed != null)
        for (final ActiveWorkoutSet set in working)
          if (!set.ticked) set.id: followed,
      ...coachWeights,
    },
  );
}

/// The weights a Coach's load gives the sets still to do. A percentage of the
/// first group waits for the weight really lifted there.
Map<String, double> _coachWeights(
  ActiveWorkout workout,
  ActiveWorkoutExercise exercise,
  List<ActiveWorkoutSet> working,
) {
  final ProgramExercise program = ProgramExercise.fromJson(exercise.exercise);
  final BaselineExercise? baseline = workout.baselines[exercise.exerciseId];
  final double? firstLifted =
      _isLoggedWorkingSet(working.first) ? working.first.weightKg : null;
  final List<BaselineSet> previous =
      baseline?.lastSession.sets ?? const <BaselineSet>[];
  final Map<String, double> weights = <String, double>{};
  for (int number = 0; number < working.length; number++) {
    // Last time's weight stays first: ticking an empty cell logs it.
    if (working[number].ticked ||
        (number < previous.length && previous[number].weightKg > 0)) {
      continue;
    }
    final double? weight = programLoadForSet(program, number)
        ?.suggestedWeightKg(baseline?.bestE1rmKg,
            firstGroupResolvedKg: firstLifted);
    if (weight != null && weight > 0) weights[working[number].id] = weight;
  }
  return weights;
}
