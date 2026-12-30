import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:mayos_mobile/src/core/active_workout.dart';
import 'package:mayos_mobile/src/core/baselines.dart';
import 'package:mayos_mobile/src/core/models.dart';
import 'package:mayos_mobile/src/core/starting_weight.dart';

// The first-time weight help (#1290): the hint's reps, the next-set rule, and
// when a card shows them.

const StartingWeightNoteKind _up = StartingWeightNoteKind.up;
const StartingWeightNoteKind _stay = StartingWeightNoteKind.stay;
const StartingWeightNoteKind _down = StartingWeightNoteKind.down;
const StartingWeightNoteKind _more = StartingWeightNoteKind.moreReps;
const StartingWeightNoteKind _fewer = StartingWeightNoteKind.fewerReps;

ActiveWorkoutSet _done(double kg, int reps, {double? rir, bool warmup = false}) =>
    ActiveWorkoutSet(
      weightKg: kg,
      reps: reps,
      rir: rir,
      isWarmup: warmup,
      ticked: true,
    );

ActiveWorkoutExercise _exercise(
  List<ActiveWorkoutSet> sets, {
  String id = 'press',
  String name = 'Chest Press',
  String? equipment = 'leverage machine',
  int repsMin = 6,
  int repsMax = 8,
  double rir = 2,
  double? hintKg,
  List<Map<String, dynamic>>? groups,
  Map<String, dynamic>? load,
}) =>
    ActiveWorkoutExercise(
      exercise: <String, dynamic>{
        'exercise_id': id,
        'exercise_name': name,
        'target_sets': sets.length,
        'target_reps_min': repsMin,
        'target_reps_max': repsMax,
        'target_rpe': 10 - rir,
        if (equipment != null) 'equipment': equipment,
        if (groups != null) 'set_groups': groups,
        if (load != null) 'load': load,
      },
      sets: sets,
      prescriptionHint:
          PrescriptionHint(weightKg: hintKg, reps: repsMin, rir: rir),
    );

BaselineExercise _baseline({
  String id = 'press',
  int sessions = 1,
  double lastKg = 40,
}) =>
    BaselineExercise(
      exerciseId: id,
      sessionsLogged: sessions,
      maxWeightKg: null,
      bestE1rmKg: null,
      lastSession: BaselineLastSession(
        performedDate: '2026-09-20',
        sets: <BaselineSet>[BaselineSet(weightKg: lastKg, reps: 8)],
      ),
    );

ActiveWorkout _workout(
  List<ActiveWorkoutExercise> exercises, {
  List<BaselineExercise> baselines = const <BaselineExercise>[],
  bool historyKnown = true,
  DeloadDecision? deload,
}) =>
    ActiveWorkout(
      id: 'workout',
      accountId: 'account',
      startedAt: '2026-09-28T10:00:00Z',
      dayOrder: 1,
      dayName: 'Upper',
      programVersion: 1,
      exercises: exercises,
      baselines: <String, BaselineExercise>{
        for (final BaselineExercise row in baselines) row.exerciseId: row,
      },
      historyKnown: historyKnown,
      deload: deload,
    );

StartingWeightGuide _guide(
  ActiveWorkoutExercise exercise, {
  List<BaselineExercise> baselines = const <BaselineExercise>[],
  bool historyKnown = true,
  DeloadDecision? deload,
}) =>
    startingWeightGuide(
      _workout(
        <ActiveWorkoutExercise>[exercise],
        baselines: baselines,
        historyKnown: historyKnown,
        deload: deload,
      ),
      0,
    );

void _expectHint(StartingWeightGuide guide, int reps) {
  expect(guide.note?.kind, StartingWeightNoteKind.hint);
  expect(guide.note?.reps, reps);
  expect(guide.fadedWeightsKg, isEmpty);
}

void main() {
  test('every library equipment value has its step and shows or hides the help',
      () {
    // tests/test_progression_engine.py keeps this list equal to the library.
    final Map<String, dynamic> library = jsonDecode(
      File('../tests/fixtures/equipment_steps.json').readAsStringSync(),
    ) as Map<String, dynamic>;
    expect(library, isNotEmpty);
    for (final MapEntry<String, dynamic> entry in library.entries) {
      final Map<String, dynamic> expected = entry.value as Map<String, dynamic>;
      expect(equipmentStepKg(entry.key),
          (expected['step_kg'] as num).toDouble(),
          reason: entry.key);
      final StartingWeightGuide guide = _guide(_exercise(
        <ActiveWorkoutSet>[ActiveWorkoutSet(), ActiveWorkoutSet()],
        equipment: entry.key,
      ));
      expect(guide.note != null, expected['starting_weight'],
          reason: entry.key);
    }
    expect(equipmentStepKg(null), 2.5);
    expect(equipmentStepKg('Dumbbell'), 2);
  });

  test('the hint asks for the middle of the range plus the reps to leave', () {
    const List<(int, int, double, int)> cases = <(int, int, double, int)>[
      (5, 7, 2, 8),
      (5, 7, 1, 7),
      (6, 8, 2, 9),
      (6, 8, 1, 8),
      (6, 8, 3, 10),
      (6, 10, 1, 9),
      (6, 10, 0, 8),
      (8, 10, 0, 9),
      (8, 12, 2, 12),
      (8, 10, 2, 11),
      (5, 8, 2, 9),
      (15, 20, 1, 19),
    ];
    for (final (int low, int high, double rir, int reps) in cases) {
      expect(
        startingWeightReps(SetTarget(repsMin: low, repsMax: high, rir: rir)),
        reps,
        reason: '$low-$high RIR $rir',
      );
    }
  });

  test('the next set goes up, stays or goes down in equipment steps', () {
    const String machine = 'leverage machine';
    const List<
        (double, int, double?, int, int, double, String?,
            StartingWeightNoteKind, double)> cases = <
        (double, int, double?, int, int, double, String?,
            StartingWeightNoteKind, double)>[
      (30, 8, 4, 6, 8, 2, machine, _up, 32.5),
      (30, 7, 2, 6, 8, 2, machine, _stay, 30),
      (30, 5, 0, 6, 8, 2, machine, _down, 27.5),
      (30, 8, 0, 6, 8, 2, machine, _down, 27.5),
      (40, 3, 0, 6, 8, 2, machine, _down, 32.5),
      (30, 15, 5, 6, 8, 2, machine, _up, 37.5),
      (60, 8, 4, 6, 8, 2, 'smith machine', _up, 65),
      (20, 12, 4, 8, 12, 2, 'cable', _up, 22.5),
      (20, 6, 1, 8, 12, 2, 'cable', _down, 17.5),
      (12, 9, 4, 5, 7, 2, 'dumbbell', _up, 14),
      (12, 7, 2, 5, 7, 2, 'dumbbell', _stay, 12),
      (12, 3, 0, 5, 7, 2, 'dumbbell', _down, 10),
      (4, 12, 4, 8, 12, 2, 'dumbbell', _more, 4),
      (4, 15, 5, 8, 12, 2, 'dumbbell', _more, 4),
      (2, 4, 0, 8, 12, 2, 'dumbbell', _fewer, 2),
      (16, 10, 4, 8, 10, 1, 'kettlebell', _more, 16),
      // An empty bar can't get lighter; an EZ bar loaded the same can.
      (20, 3, 0, 5, 8, 2, 'barbell', _fewer, 20),
      (20, 3, 0, 5, 8, 2, 'ez barbell', _down, 17.5),
      // Effort left blank: only the reps move the weight, by one step.
      (30, 8, null, 6, 8, 2, machine, _up, 32.5),
      (30, 7, null, 6, 8, 2, machine, _stay, 30),
      (30, 5, null, 6, 8, 2, machine, _down, 27.5),
      (10, 8, null, 6, 8, 2, machine, _more, 10),
      (20, 4, null, 6, 8, 2, 'barbell', _fewer, 20),
      (30, 8, 4, 6, 8, 2, null, _up, 32.5),
    ];
    for (final (
          double kg,
          int reps,
          double? rir,
          int low,
          int high,
          double target,
          String? equipment,
          StartingWeightNoteKind kind,
          double next
        ) in cases) {
      final StartingWeightNote note = nextSetWeight(
        weightKg: kg,
        reps: reps,
        rir: rir,
        target: SetTarget(repsMin: low, repsMax: high, rir: target),
        equipment: equipment,
      );
      final String reason = '$kg x $reps RIR $rir on $equipment';
      expect(note.kind, kind, reason: reason);
      expect(note.weightKg, next, reason: reason);
    }
  });

  group('when a card shows it', () {
    List<ActiveWorkoutSet> empty([int count = 3]) =>
        <ActiveWorkoutSet>[for (int i = 0; i < count; i++) ActiveWorkoutSet()];

    test('the hint shows until the first working set is ticked', () {
      _expectHint(_guide(_exercise(empty())), 9);
      _expectHint(
        _guide(_exercise(<ActiveWorkoutSet>[
          _done(15, 10, warmup: true),
          ...empty(2),
        ])),
        9,
      );
      // A typed weight that is not ticked yet changes nothing.
      _expectHint(
        _guide(_exercise(<ActiveWorkoutSet>[
          ActiveWorkoutSet(weightKg: 30),
          ...empty(2),
        ])),
        9,
      );
    });

    test('no hint with history, an unknown history or a projected weight', () {
      expect(
        _guide(_exercise(empty()),
                baselines: <BaselineExercise>[_baseline()])
            .note,
        isNull,
      );
      expect(_guide(_exercise(empty()), historyKnown: false).note, isNull);
      expect(_guide(_exercise(empty(), hintKg: 60)).note, isNull);
      // Logged only at 0 kg: still no working set to go by.
      _expectHint(
        _guide(_exercise(empty()), baselines: <BaselineExercise>[
          _baseline(sessions: 0, lastKg: 0),
        ]),
        9,
      );
    });

    test('a set of the same exercise in another card counts as history', () {
      final ActiveWorkout before = _workout(<ActiveWorkoutExercise>[
        _exercise(empty()),
        _exercise(empty()),
      ]);
      _expectHint(startingWeightGuide(before, 1), 9);
      final ActiveWorkout after = _workout(<ActiveWorkoutExercise>[
        _exercise(<ActiveWorkoutSet>[_done(30, 7, rir: 2), ...empty(2)]),
        _exercise(empty()),
      ]);
      expect(startingWeightGuide(after, 1).note, isNull);
      expect(startingWeightGuide(after, 0).note?.kind, _stay);
    });

    test('never for exercises where kg is not the load', () {
      for (final String equipment in <String>[
        'body weight',
        'band',
        'resistance band',
        'weighted',
        'assisted',
        'Stability Ball',
        'rope',
      ]) {
        final StartingWeightGuide guide =
            _guide(_exercise(empty(), equipment: equipment));
        expect(guide.note, isNull, reason: equipment);
        expect(guide.fadedWeightsKg, isEmpty, reason: equipment);
      }
      expect(
        _guide(_exercise(empty(), name: 'Assisted Pull-Up (Machine)')).note,
        isNull,
      );
      _expectHint(_guide(_exercise(empty(), equipment: null)), 9);
    });

    test('set 1 gives one suggestion, then the own weight is followed', () {
      final List<ActiveWorkoutSet> rows = <ActiveWorkoutSet>[
        _done(30, 8, rir: 4),
        ...empty(2),
      ];
      final StartingWeightGuide first = _guide(_exercise(rows));
      expect(first.note?.kind, _up);
      expect(first.fadedWeightsKg,
          <String, double>{rows[1].id: 32.5, rows[2].id: 32.5});

      final StartingWeightGuide second = _guide(_exercise(<ActiveWorkoutSet>[
        rows[0],
        _done(35, 7, rir: 2),
        rows[2],
      ]));
      expect(second.note, isNull);
      expect(second.fadedWeightsKg, <String, double>{rows[2].id: 35});

      final StartingWeightGuide done = _guide(_exercise(<ActiveWorkoutSet>[
        _done(30, 8, rir: 4),
      ]));
      expect(done.note, isNull);
      expect(done.fadedWeightsKg, isEmpty);
    });

    test('a deload uses the effort the rows show', () {
      final ActiveWorkoutExercise exercise = _exercise(
        empty(),
        groups: <Map<String, dynamic>>[
          <String, dynamic>{
            'sets': 3, 'reps_min': 6, 'reps_max': 8, 'target_rir': 2,
          },
        ],
      );
      _expectHint(_guide(exercise), 9);
      _expectHint(
        _guide(
          exercise,
          deload: const DeloadDecision(
            state: DeloadState.applied,
            intensityCapRpe: 7,
          ),
        ),
        10,
      );
    });

    test('an older program with a stored Test set uses each set\'s own target',
        () {
      final List<Map<String, dynamic>> groups = <Map<String, dynamic>>[
        <String, dynamic>{
          'sets': 1, 'reps_min': 6, 'reps_max': 8, 'target_rir': 3,
        },
        <String, dynamic>{
          'sets': 2, 'reps_min': 6, 'reps_max': 8, 'target_rir': 1,
        },
      ];
      _expectHint(_guide(_exercise(empty(), groups: groups)), 10);
      // 30 x 8 with 3 left is right for the first set and light for the next.
      final StartingWeightGuide guide = _guide(_exercise(
        <ActiveWorkoutSet>[_done(30, 8, rir: 3), ...empty(2)],
        groups: groups,
      ));
      expect(guide.note?.kind, _up);
    });

    test('a weight the Coach set is never replaced by a suggestion', () {
      expect(
        _guide(_exercise(
          empty(),
          load: <String, dynamic>{'kind': 'kg', 'value': 50},
        )).note,
        isNull,
      );
      // A percentage of e1RM has nothing to go by yet, so the hint helps.
      _expectHint(
        _guide(_exercise(
          empty(),
          load: <String, dynamic>{'kind': 'pct_e1rm', 'value': 75},
        )),
        9,
      );
    });

    test('a percentage of the first group waits for the weight really lifted',
        () {
      final List<Map<String, dynamic>> groups = <Map<String, dynamic>>[
        <String, dynamic>{
          'sets': 1, 'reps_min': 6, 'reps_max': 8, 'target_rir': 2,
        },
        <String, dynamic>{
          'sets': 2, 'reps_min': 8, 'reps_max': 10, 'target_rir': 2,
          'load': <String, dynamic>{
            'kind': 'pct_of_first_group', 'value': 80,
          },
        },
      ];
      _expectHint(_guide(_exercise(empty(), groups: groups)), 9);

      final List<ActiveWorkoutSet> rows = <ActiveWorkoutSet>[
        _done(50, 7, rir: 2),
        ...empty(2),
      ];
      final StartingWeightGuide guide =
          _guide(_exercise(rows, groups: groups));
      expect(guide.note, isNull);
      expect(guide.fadedWeightsKg,
          <String, double>{rows[1].id: 40, rows[2].id: 40});
    });
  });

  test('history_known survives storage and is false for older workouts', () {
    final ActiveWorkout known = _workout(<ActiveWorkoutExercise>[]);
    expect(ActiveWorkout.fromJson(known.toJson()).historyKnown, isTrue);
    expect(
      known.copyWith(exercises: <ActiveWorkoutExercise>[]).historyKnown,
      isTrue,
    );
    final Map<String, dynamic> older =
        Map<String, dynamic>.of(known.toJson())..remove('history_known');
    expect(ActiveWorkout.fromJson(older).historyKnown, isFalse);
  });
}
