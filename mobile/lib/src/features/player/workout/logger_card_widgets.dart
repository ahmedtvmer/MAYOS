import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/active_workout.dart';
import '../../../core/baselines.dart';
import '../../../core/config.dart';
import '../../../core/display_language/feature_copy_context.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/effort.dart';
import '../../../core/external_url_launcher.dart';
import '../../../core/models.dart';
import '../../../core/personal_records.dart';
import '../../../core/rest_length.dart';
import '../../../core/starting_weight.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/theme/mayos_typography.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_card.dart';
import '../../../core/workout_equipment.dart';
import '../program/focus_extra_tag.dart';
import 'logger_keypad.dart';
import 'personal_record_badge.dart';

// Presentation only (#158, plan §13): one compact card per exercise, a
// leaner SET · KG · REPS · RIR · ✓ table with no PREVIOUS column, the
// "Last:" line that replaces it, and the row states (pending / Current set /
// ticked). Every value, decision and mutation comes from the Active workout,
// its controller and the logger screen above, so the later slices (#159
// header, #160 bottom bar, #161 pictures, #162 card menu) extend this file
// without touching the logging rules.

/// The two narrow tap columns of the leaner table — the SET number and the
/// tick — hold a **fixed 48dp** each, so both stay full-size tap targets
/// whatever the screen is (#158 review): at the 360dp minimum the row has
/// about 286dp, and a flex share would have squeezed them under 48.
const double kLoggerFixedColumnWidth = kMayosMinTapTarget;

/// The value columns KG · REPS · RIR share whatever width the two fixed
/// columns leave, in the plan's priority order (weight, reps, effort).
const List<int> kLoggerValueColumnFlex = <int>[4, 3, 3];

/// The spec's tick: a 40dp square inside the row's 48dp tap area (#107).
const double kLoggerTickSize = 40;

/// The set and equipment facts needed to display one logger cell.
class LoggerCellState {
  const LoggerCellState({
    required this.set,
    required this.previous,
    required this.prescriptionHint,
    required this.equipment,
    this.fadedWeightKg,
  });

  final ActiveWorkoutSet set;
  final BaselineSet? previous;
  final PrescriptionHint? prescriptionHint;
  final String? equipment;

  /// The weight to hint when last time's performance has none (#1290).
  final double? fadedWeightKg;
}

/// The one mapping from a field to what its cell shows (#123 item 12): the
/// typed [value] when there is one, else the faded [hint].
///
/// The hint is the previous set first (#107/#123 item 1), falling back to
/// the prescription target — projected weight, target reps, target RIR — when
/// there is no previous value to take (#108: prescription `last_perf` stays
/// for the progression projection alone, so it never appears here).
///
/// The PREVIOUS column is gone (#158), so these hints are now the only place
/// last time's values appear while the player is entering a set.
({String? value, String? hint}) cellTexts(
  LoggerCellState row,
  LoggerField field,
  WorkoutCopy copy,
) {
  String? fromPrevious;
  String? fromPrescription;
  switch (field) {
    case LoggerField.kg:
      final bool autofillsPreviousWeight = shouldAutofillPreviousWeight(
        set: row.set,
        previousWeightKg: row.previous?.weightKg,
        equipment: row.equipment,
      );
      final double weightThatWillBeLogged = autofillsPreviousWeight
          ? row.previous!.weightKg
          : row.set.weightKg;
      final WorkoutEquipmentKind? labelKind =
          zeroLoadLabelKind(weightThatWillBeLogged, row.equipment);
      fromPrevious =
          row.previous == null
              ? null
              : formatExerciseWeight(
                  row.previous!.weightKg,
                  equipment: row.equipment,
                  languageCode: copy.languageCode,
                );
      final double? projected = row.prescriptionHint?.weightKg;
      fromPrescription = projected == null || projected <= 0
          ? null
          : formatCellWeight(projected);
      return (
        value: row.set.weightKg > 0
            ? formatCellWeight(row.set.weightKg)
            : labelKind == null
                ? null
                : copy.zeroLoadWeightLabel(labelKind),
        hint: row.fadedWeightKg != null
            ? formatCellWeight(row.fadedWeightKg!)
            : fromPrevious ?? fromPrescription,
      );
    case LoggerField.reps:
      fromPrevious =
          row.previous == null ? null : '${row.previous!.reps}';
      final int? targetReps = row.prescriptionHint?.reps;
      fromPrescription =
          targetReps == null || targetReps <= 0 ? null : '$targetReps';
      return (
        value: row.set.reps > 0 ? '${row.set.reps}' : null,
        hint: fromPrevious ?? fromPrescription,
      );
    case LoggerField.rir:
      // A recorded RIR reads as itself (5 → 5+); the prescription fallback is
      // a *target*, so it reads as the equivalent minimum RIR (≥ n) (#111).
      final double? previousRir = row.previous?.rir;
      fromPrevious = previousRir == null ? null : formatRir(previousRir);
      final double? targetRir = row.prescriptionHint?.rir;
      fromPrescription = targetRir == null ? null : formatMinRir(targetRir);
      return (
        value: row.set.rir == null ? null : formatRir(row.set.rir!),
        hint: fromPrescription ?? fromPrevious,
      );
  }
}

/// The `Last:` line under the prescription, replacing the PREVIOUS column
/// (#158, plan §7). Not editable, not per set: one line for the exercise,
/// formatted by [lastSessionLabel] next to the model.
class PreviousPerformanceSummary extends StatelessWidget {
  const PreviousPerformanceSummary({
    super.key,
    required this.sets,
    required this.equipment,
  });

  /// The baseline's previous-performance sets, in logged order.
  final List<BaselineSet> sets;
  final String? equipment;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    final String modelLabel = lastSessionLabel(
      sets,
      equipment: equipment,
      languageCode: copy.languageCode,
    );
    final String values = modelLabel.startsWith('Last: ')
        ? modelLabel.substring('Last: '.length)
        : modelLabel;
    return Text(
      copy.previousPerformance(values),
      textAlign: copy.isArabic ? TextAlign.end : null,
      style: MayosTypography.of(context).caption.copyWith(color: c.textSecondary),
    );
  }
}

/// The first-time weight note above the table (#1290): a hint before the first
/// set, then what to do with the weight. Neutral colours whatever it says.
class StartingWeightNoteLine extends StatelessWidget {
  const StartingWeightNoteLine({super.key, required this.note});

  static const double _iconSize = 18;

  final StartingWeightNote note;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      margin: const EdgeInsets.only(top: MayosSpacing.xs),
      padding: const EdgeInsets.symmetric(
        vertical: MayosSpacing.xs,
        horizontal: MayosSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        border: Border.all(color: c.border),
        borderRadius: MayosRadii.mediumRadius,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Icon(
            switch (note.kind) {
              StartingWeightNoteKind.hint => Icons.info_outline,
              StartingWeightNoteKind.up => Icons.arrow_upward,
              StartingWeightNoteKind.down => Icons.arrow_downward,
              StartingWeightNoteKind.stay ||
              StartingWeightNoteKind.moreReps ||
              StartingWeightNoteKind.fewerReps =>
                Icons.check,
            },
            size: _iconSize,
            color: c.textSecondary,
          ),
          const SizedBox(width: MayosSpacing.xs),
          Expanded(
            child: Text(
              _text(workoutCopyOf(context)),
              style: MayosTypography.of(context)
                  .bodySecondary
                  .copyWith(color: c.textPrimary),
            ),
          ),
        ],
      ),
    );
  }

  String _text(WorkoutCopy copy) {
    if (note.kind == StartingWeightNoteKind.hint) {
      return copy.startingWeightHint(note.reps!);
    }
    final String weight = formatCellWeight(note.weightKg!);
    return switch (note.kind) {
      StartingWeightNoteKind.up => copy.startingWeightUp(weight),
      StartingWeightNoteKind.down => copy.startingWeightDown(weight),
      StartingWeightNoteKind.moreReps => copy.startingWeightMoreReps(weight),
      StartingWeightNoteKind.fewerReps => copy.startingWeightFewerReps(weight),
      _ => copy.startingWeightStay(weight),
    };
  }
}

/// The table's column labels, over the same shares as every row.
class LoggerTableHeader extends StatelessWidget {
  const LoggerTableHeader({super.key});

  static const List<String> labels = <String>[
    'SET',
    'KG',
    'REPS',
    'RIR',
    '✓',
  ];

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    return Padding(
      padding: const EdgeInsets.only(top: MayosSpacing.xs),
      child: Row(
        children: <Widget>[
          SizedBox(
            width: kLoggerFixedColumnWidth,
            child: Text(
              copy.setShort,
              textAlign: TextAlign.center,
              style: MayosTypography.of(context).captionStrong.copyWith(color: c.textMuted),
            ),
          ),
          for (int i = 1; i < labels.length - 1; i++)
            Expanded(
              flex: kLoggerValueColumnFlex[i - 1],
              child: Text(
                switch (i) {
                  1 => copy.kilogramsShort,
                  2 => copy.repsShort,
                  _ => labels[i],
                },
                textAlign: TextAlign.center,
                style:
                    MayosTypography.of(context).captionStrong.copyWith(color: c.textMuted),
              ),
            ),
          SizedBox(
            width: kLoggerFixedColumnWidth,
            child: Text(
              labels[labels.length - 1],
              textAlign: TextAlign.center,
              style: MayosTypography.of(context).captionStrong.copyWith(color: c.textMuted),
            ),
          ),
        ],
      ),
    );
  }
}

/// The exercise's catalog picture (#161), a fixed rounded thumbnail.
///
/// The box is a constant [size] square whatever the picture does: while it
/// loads it shows a placeholder on the sunken surface, a catalog row without
/// an image path shows the missing-picture fallback, and a picture the API
/// answers 404 (or fails to decode) shows the failed-picture fallback — the
/// three states occupy identical space, so the card never shifts.
///
/// The bytes come from the public `GET /media/<image_path>` route built from
/// the configured API base ([mediaUrlFor]); no token is sent and no picture
/// is bundled. Flutter's own image cache holds the decoded result, so a
/// rebuild paints from memory instead of refetching, and `gaplessPlayback`
/// keeps the last frame across rebuilds.
///
/// The build-time media flag gates it (#53): when [mayosExerciseMediaEnabled]
/// is off (`--dart-define=MAYOS_EXERCISE_MEDIA=false`) the box shows the
/// missing-picture fallback and no request is ever made.
class ExerciseCatalogThumbnail extends StatelessWidget {
  const ExerciseCatalogThumbnail({
    super.key,
    required this.imagePath,
    this.enabled = mayosExerciseMediaEnabled,
  });

  /// Fixed 48dp: a full-size tap-adjacent block that still leaves the title,
  /// the Unplanned pill and the rest chip their room at 360dp (#161).
  static const double size = kMayosMinTapTarget;

  /// The catalog's relative image path (`images/0001-2gPfomN.jpg`), null
  /// when the exercise has no picture.
  final String? imagePath;

  /// The media flag this card renders under (#53): with [mayosExerciseMediaEnabled]
  /// as its default the widget follows the build-time kill switch, while a
  /// test can pin either state.
  final bool enabled;

  /// The served `/media` URL for the catalog path, or null when there is
  /// nothing to load (no path, media switched off, or a payload pointing at
  /// another host — [mediaUrlFor] refuses those).
  String? get _url => enabled ? mediaUrlFor(imagePath) : null;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final String? url = _url;
    return ClipRRect(
      borderRadius: MayosRadii.mediumRadius,
      child: SizedBox(
        width: size,
        height: size,
        child: ColoredBox(
          color: c.surfaceSunken,
          child: url == null
              ? _fallback(context, c, failed: false)
              : Image.network(
                  url,
                  width: size,
                  height: size,
                  fit: BoxFit.cover,
                  // No flash of an empty box while the cached frame resolves.
                  gaplessPlayback: true,
                  // Decode at display size: the picture never needs more
                  // pixels than the thumbnail shows.
                  cacheWidth:
                      (size * MediaQuery.devicePixelRatioOf(context)).round(),
                  loadingBuilder:
                      (_, Widget child, ImageChunkEvent? progress) =>
                          progress == null ? child : _placeholder(c),
                  errorBuilder: (_, __, ___) =>
                      _fallback(context, c, failed: true),
                ),
        ),
      ),
    );
  }

  /// The loading state (#161): a static glyph, never a spinner, so a picture
  /// that takes a moment cannot keep the screen animating.
  Widget _placeholder(MayosThemeExtension c) => ColoredBox(
        color: c.surfaceSunken,
        child: Center(
          child: Icon(
            Icons.image_outlined,
            size: MayosIconSizes.medium,
            color: c.textDisabled,
          ),
        ),
      );

  /// The missing- and failed-picture states: an exercise glyph on a surface
  /// tint, in the same fixed box (#161). Both look alike on purpose — only
  /// the semantic label tells a screen reader which one it is.
  Widget _fallback(BuildContext context, MayosThemeExtension c,
          {required bool failed}) =>
      ColoredBox(
        color: c.secondarySurface,
        child: Center(
          child: Icon(
            Icons.fitness_center,
            size: MayosIconSizes.medium,
            color: c.textMuted,
            semanticLabel: failed
                ? workoutCopyOf(context).pictureUnavailable
                : workoutCopyOf(context).noPicture,
          ),
        ),
      );
}

/// Exercise name control shared by logger cards with a library link.
class LoggerExerciseName extends StatelessWidget {
  const LoggerExerciseName({
    super.key,
    required this.name,
    required this.style,
    this.onTap,
  });

  final String name;
  final TextStyle style;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final WorkoutCopy copy = workoutCopyOf(context);
    final Text title = Text(name, style: style);
    if (onTap == null) {
      return title;
    }
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: Semantics(
        button: true,
        container: true,
        label: copy.exerciseDetails(name),
        onTap: onTap,
        excludeSemantics: true,
        child: InkWell(
          onTap: onTap,
          // The title row already holds a 48dp menu button, so the taller
          // hit area doesn't change the card's height.
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: kMayosMinTapTarget),
            child: Align(
                alignment: AlignmentDirectional.centerStart,
                widthFactor: 1,
                child: title),
          ),
        ),
      ),
    );
  }
}

/// One compact exercise card (#158, plan §2): the name in primary text
/// colour, the catalog picture (#161), the prescription line, the `Last:`
/// line when there is history, the leaner table, a full-width "+ Add set"
/// and the card's ⋮ menu (#162) — **Reorder exercises**, **Replace
/// exercise**, **Rest time…**, and **Remove exercise** for a plain unplanned
/// exercise or **Undo replace** for a replacement. The rest length is no
/// longer a chip beside the title: it stays visible at the end of the
/// prescription line, and the picker opens from the menu (#125). Nothing here
/// decides anything — rows and callbacks arrive from the logger.
class ExerciseLoggingCard extends StatelessWidget {
  const ExerciseLoggingCard({
    super.key,
    required this.exercise,
    required this.restSeconds,
    required this.lastSession,
    required this.rows,
    required this.onPickRest,
    required this.onAddSet,
    required this.onReorder,
    required this.onReplace,
    this.onOpenDetail,
    this.onRemove,
    this.onUndoReplace,
    this.unplanned = false,
    this.startingWeightNote,
    this.menuKey,
    this.reorderKey,
    this.replaceKey,
    this.restKey,
    this.removeKey,
    this.undoReplaceKey,
    this.addSetKey,
  });

  final ActiveWorkoutExercise exercise;

  /// The rest length this card is using right now (#125), for the
  /// prescription line and the picker's starting value alike.
  final int restSeconds;

  /// The frozen baseline's last session; empty hides the `Last:` line.
  final List<BaselineSet> lastSession;

  /// The exercise's rows, built by the logger so focus, records and the
  /// Current set stay its own decisions.
  final List<Widget> rows;

  final VoidCallback onPickRest;
  final VoidCallback onAddSet;
  final VoidCallback onReorder;

  /// Opens the exercise's library entry, carrying a day only for planned work.
  final VoidCallback? onOpenDetail;

  /// **Replace exercise** (#162), offered on every card.
  final VoidCallback onReplace;

  /// **Remove exercise** (#162): non-null only for an unplanned exercise that
  /// is not a replacement, so the menu offers it exactly where a player may
  /// undo an accidental add.
  final VoidCallback? onRemove;

  /// **Undo replace** (#162): non-null only on a replacement, where the menu
  /// says this instead of Remove — taking it out brings the hidden planned
  /// exercise back rather than leaving the workout short.
  final VoidCallback? onUndoReplace;

  final bool unplanned;

  /// Help with the weight on a first-time exercise (#1290), or null.
  final StartingWeightNote? startingWeightNote;

  /// Keys for the menu and its entries, so tests open what a player opens.
  final Key? menuKey;
  final Key? reorderKey;
  final Key? replaceKey;
  final Key? restKey;
  final Key? removeKey;
  final Key? undoReplaceKey;
  final Key? addSetKey;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        padding: const EdgeInsetsDirectional.fromSTEB(MayosSpacing.md,
            MayosSpacing.xxs, MayosSpacing.md, MayosSpacing.xxs),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            if (exercise.exercise['movement_restriction'] is String)
              Padding(
                padding: const EdgeInsets.only(bottom: MayosSpacing.xs),
                child: Text(
                  copy.movementRestrictionWarning(exercise.exercise['movement_restriction'] as String),
                  key: const Key('logger_movement_restriction_warning'),
                  style: MayosTypography.of(context).bodySecondary.copyWith(color: c.danger),
                ),
              ),
            Row(
              children: <Widget>[
                Expanded(
                  // Primary text colour: the accent blue is reserved for
                  // what the player must act on (#157).
                  child: LoggerExerciseName(
                    name: exercise.exerciseName,
                    onTap: onOpenDetail,
                    style: MayosTypography.of(context).exerciseTitle
                        .copyWith(color: c.textPrimary),
                  ),
                ),
                if (unplanned) const _UnplannedTag(),
                // The ⋮ menu (#162), the same PopupMenu pattern the logger's
                // top bar uses (#159): 48dp target, entries in the body role.
                PopupMenuButton<String>(
                  key: menuKey,
                  tooltip: copy.exerciseMenu,
                  onSelected: (String value) {
                    switch (value) {
                      case 'reorder':
                        onReorder();
                      case 'replace':
                        onReplace();
                      case 'rest':
                        onPickRest();
                      case 'remove':
                        onRemove?.call();
                      case 'undo':
                        onUndoReplace?.call();
                    }
                  },
                  itemBuilder: (BuildContext context) =>
                      <PopupMenuItem<String>>[
                    PopupMenuItem<String>(
                      key: reorderKey,
                      value: 'reorder',
                      child: Text(
                        copy.reorderExercises,
                        style: MayosTypography.of(context).body,
                      ),
                    ),
                    PopupMenuItem<String>(
                      key: replaceKey,
                      value: 'replace',
                      child: Text(
                        copy.replaceExercise,
                        style: MayosTypography.of(context).body,
                      ),
                    ),
                    PopupMenuItem<String>(
                      key: restKey,
                      value: 'rest',
                      child: Text(copy.restTime, style: MayosTypography.of(context).body),
                    ),
                    // Exactly one of the two: a replacement is undone (which
                    // brings its planned exercise back), any other unplanned
                    // exercise is removed (#162).
                    if (onUndoReplace != null)
                      PopupMenuItem<String>(
                        key: undoReplaceKey,
                        value: 'undo',
                        child: Text(
                          copy.undoReplace,
                          style: MayosTypography.of(context).body,
                        ),
                      )
                    else if (onRemove != null)
                      PopupMenuItem<String>(
                        key: removeKey,
                        value: 'remove',
                        child: Text(
                          copy.removeExercise,
                          style: MayosTypography.of(context).body,
                        ),
                      ),
                  ],
                ),
              ],
            ),
            if (FocusExtra.fromJson(exercise.exercise['focus_extra'])
                case final FocusExtra extra)
              FocusExtraTag(extra: extra),
            if (exercise.isCoachExercise)
              _CoachExerciseLoggerDetails(exercise: exercise),
            // The picture sits beside the caption lines rather than the title
            // row (#161): the pill and the menu already fill that row at 2.0
            // text scale, and the caption text wraps into the room the fixed
            // thumbnail leaves.
            Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.xxs),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  // A fixed box, so a card with, without, or waiting for a
                  // picture is laid out the same way and never shifts.
                  ExerciseCatalogThumbnail(imagePath: exercise.imagePath),
                  const SizedBox(width: MayosSpacing.xs),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        Text(
                          _prescriptionLine(copy),
                          style: MayosTypography.of(context).caption
                              .copyWith(color: c.textMuted),
                          textAlign: copy.isArabic ? TextAlign.end : null,
                        ),
                        if (exercise.exercise['tempo'] case final String tempo
                            when tempo.isNotEmpty)
                          Padding(
                            padding:
                                const EdgeInsets.only(top: MayosSpacing.xxs),
                            child: Text(
                              copy.tempoCue(tempo),
                              textAlign: copy.isArabic ? TextAlign.end : null,
                              style: MayosTypography.of(context).caption
                                  .copyWith(color: c.textMuted),
                            ),
                          ),
                        if (exercise.exercise['notes'] case final String notes
                            when notes.trim().isNotEmpty &&
                                exercise.exercise['notes_are_technique'] != true)
                          Padding(
                            padding:
                                const EdgeInsets.only(top: MayosSpacing.xxs),
                            child: _ExpandableLoggerNote(
                              key: ValueKey<String>(
                                  'logger.note.${exercise.rowId}'),
                              text: '${copy.exerciseNotes}: $notes',
                            ),
                          ),
                        if (lastSession.isNotEmpty)
                          Padding(
                            padding:
                                const EdgeInsets.only(top: MayosSpacing.xxs),
                            child:
                                PreviousPerformanceSummary(
                                  sets: lastSession,
                                  equipment: exercise.equipment,
                                ),
                          ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            if (startingWeightNote case final StartingWeightNote note)
              StartingWeightNoteLine(note: note),
            const LoggerTableHeader(),
            ...rows,
            MayosButton(
              key: addSetKey,
              label: copy.addSet,
              variant: MayosButtonVariant.secondary,
              onPressed: onAddSet,
            ),
          ],
        ),
      ),
    );
  }

  String _prescriptionLine(WorkoutCopy copy) {
    final List<dynamic> groups =
        exercise.exercise['set_groups'] as List<dynamic>? ?? <dynamic>[];
    final Map<String, dynamic>? amrapGroup = groups
        .whereType<Map<String, dynamic>>()
        .cast<Map<String, dynamic>?>()
        .firstWhere((Map<String, dynamic>? group) => group?['amrap_last_set'] == true,
            orElse: () => null);
    if (amrapGroup != null) {
      final int minimum = (amrapGroup['reps_min'] as num?)?.toInt() ?? 0;
      final ProgramExercise planned = ProgramExercise.fromJson(exercise.exercise);
      final String label = planned.prescriptionFor(
        amrapLabel: copy.amrapAsManyRepsAsPossible,
      );
      return '$label · ${copy.amrapAsManyRepsAsPossible}${minimum > 0 ? ' · ${copy.amrapMinimumReps(minimum)}' : ''}';
    }
    if (groups.length > 1) {
      return ProgramExercise.fromJson(exercise.exercise).prescriptionFor(
        amrapLabel: copy.amrapAsManyRepsAsPossible,
      );
    }
    final int warmupSets =
        (exercise.exercise['warmup_sets'] as num?)?.toInt() ?? 0;
    if (!copy.isArabic) {
      final String line = exercisePrescriptionLine(
        exercise,
        restSeconds: restSeconds,
      );
      return warmupSets > 0
          ? '${copy.warmupSetCount(warmupSets)} · $line'
          : line;
    }
    final ExercisePrescriptionProjection projection =
        projectExercisePrescription(exercise, restSeconds: restSeconds);
    final List<String> parts = <String>[
      if (warmupSets > 0) copy.warmupSetCount(warmupSets),
      copy.prescriptionSetCount(projection.setCount),
      if (projection.minimumReps > 0 && projection.maximumReps > 0)
        copy.prescriptionReps(
          projection.minimumReps,
          projection.maximumReps,
        ),
      if (projection.projectedWeightKg case final double weight when weight > 0)
        copy.prescriptionWeight(formatCellWeight(weight)),
      if (projection.rir != null)
        copy.prescriptionRir(formatMinRir(projection.rir!)),
      copy.prescriptionRest(
        projection.restSeconds <= 0
            ? copy.restOff
            : restMmSs(projection.restSeconds),
        numericTime: projection.restSeconds > 0,
      ),
    ];
    return parts.join(' · ');
  }
}

class _ExpandableLoggerNote extends StatefulWidget {
  const _ExpandableLoggerNote({super.key, required this.text});

  final String text;

  @override
  State<_ExpandableLoggerNote> createState() => _ExpandableLoggerNoteState();
}

class _ExpandableLoggerNoteState extends State<_ExpandableLoggerNote> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final WorkoutCopy copy = workoutCopyOf(context);
    return Row(
      crossAxisAlignment:
          _expanded ? CrossAxisAlignment.start : CrossAxisAlignment.center,
      children: <Widget>[
        Expanded(
          child: Text(
            widget.text,
            maxLines: _expanded ? null : 1,
            overflow: _expanded ? null : TextOverflow.ellipsis,
            textAlign: copy.isArabic ? TextAlign.end : null,
            style: MayosTypography.of(context).caption.copyWith(
              color: MayosTheme.of(context).textSecondary,
            ),
          ),
        ),
        TextButton(
          onPressed: () => setState(() => _expanded = !_expanded),
          child: Text(_expanded ? copy.less : copy.more),
        ),
      ],
    );
  }
}

class _CoachExerciseLoggerDetails extends StatelessWidget {
  const _CoachExerciseLoggerDetails({required this.exercise});

  final ActiveWorkoutExercise exercise;

  @override
  Widget build(BuildContext context) {
    final String? note =
        (exercise.exercise['note'] ?? exercise.exercise['exercise_note'])
            as String?;
    final String? videoUrl = exercise.exercise['video_url'] as String?;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        if (note?.trim().isNotEmpty == true) ...<Widget>[
          const SizedBox(height: MayosSpacing.xxs),
          _ExpandableLoggerNote(
            key: ValueKey<String>('logger.coachNote.${exercise.rowId}'),
            text: note!,
          ),
        ],
        if (videoUrl?.trim().isNotEmpty == true)
          _CoachExerciseLoggerVideoLink(
            exerciseId: exercise.exerciseId,
            videoUrl: videoUrl!,
          ),
      ],
    );
  }
}

class _CoachExerciseLoggerVideoLink extends ConsumerWidget {
  const _CoachExerciseLoggerVideoLink({
    required this.exerciseId,
    required this.videoUrl,
  });

  final String exerciseId;
  final String videoUrl;

  @override
  Widget build(BuildContext context, WidgetRef ref) => TextButton.icon(
        key: Key('logger_coach_exercise_video_$exerciseId'),
        onPressed: () async {
          final bool opened =
              await ref.read(externalUrlLauncherProvider)(videoUrl);
          if (!opened && context.mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text(displayCopyOf(context).unavailableLink)),
            );
          }
        },
        icon: const Icon(Icons.open_in_new, size: 16),
        label: Text(displayCopyOf(context).watchExerciseVideo),
      );
}

/// A prescribed preparation movement with independently tickable set rows.
class WarmupMovementLoggingCard extends StatelessWidget {
  const WarmupMovementLoggingCard({
    super.key,
    required this.movement,
    required this.movementIndex,
    required this.onSetChanged,
    this.onOpenDetail,
  });

  final ActiveWarmupMovement movement;
  final int movementIndex;
  final ValueChanged<(int, ActiveWarmupSet)> onSetChanged;
  final VoidCallback? onOpenDetail;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        padding: const EdgeInsets.all(MayosSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            _heading(context),
            Text(
              displayCopyOf(context).warmupPrescription(
                movement.prescribedSets ?? movement.sets.length,
                movement.prescribedReps ??
                    (movement.sets.isEmpty ? 10 : movement.sets.first.reps),
                movement.restSeconds ?? 45,
              ),
              style: MayosTypography.of(context).caption.copyWith(
                color: MayosTheme.of(context).textMuted,
              ),
            ),
            if (movement.notes != null && movement.notes!.isNotEmpty)
              Text(
                '${workoutCopyOf(context).exerciseNotes}: ${movement.notes}',
                style: MayosTypography.of(context).caption.copyWith(
                  color: MayosTheme.of(context).textSecondary,
                ),
              ),
            const SizedBox(height: MayosSpacing.xs),
            _columnHeadings(context),
            for (int setIndex = 0; setIndex < movement.sets.length; setIndex++)
              _warmupSetRow(context, setIndex, movement.sets[setIndex]),
          ],
        ),
      ),
    );
  }

  Widget _warmupSetRow(
    BuildContext context,
    int setIndex,
    ActiveWarmupSet set,
  ) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Row(
      children: <Widget>[
        SizedBox(
          width: 40,
          child: Text('${setIndex + 1}',
              textAlign: TextAlign.center, textDirection: TextDirection.ltr),
        ),
        _weightField(context, setIndex, set),
        const SizedBox(width: MayosSpacing.xs),
        _repsField(setIndex, set),
        _tickButton(context, setIndex, set, c),
      ],
    );
  }

  Widget _heading(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Row(
      children: <Widget>[
        Expanded(
          child: LoggerExerciseName(
            name: movement.exerciseName,
            onTap: onOpenDetail,
            style: MayosTypography.of(context).exerciseTitle.copyWith(color: c.textPrimary),
          ),
        ),
        const _WarmupTag(),
      ],
    );
  }

  Widget _columnHeadings(BuildContext context) => Row(
        children: <Widget>[
          SizedBox(width: 40, child: Text(workoutCopyOf(context).setShort)),
          Expanded(
              child:
                  Center(child: Text(workoutCopyOf(context).kilogramsShort))),
          Expanded(
              child: Center(child: Text(workoutCopyOf(context).repsShort))),
          const SizedBox(width: kLoggerFixedColumnWidth),
        ],
      );

  Widget _weightField(
    BuildContext context,
    int setIndex,
    ActiveWarmupSet set,
  ) {
    return Expanded(
      child: _WarmupMovementWeightField(
        set: set,
        equipment: movement.equipment,
        fieldKey: ValueKey<String>('logger.warmup.$movementIndex.$setIndex.kg'),
        onWeightChanged: (double? weightKg) => onSetChanged((
          setIndex,
          set.copyWith(
            weightKg: weightKg,
            clearWeight: weightKg == null,
          )
        )),
      ),
    );
  }

  Widget _repsField(int setIndex, ActiveWarmupSet set) => Expanded(
        child: TextFormField(
          key: ValueKey<String>('logger.warmup.$movementIndex.$setIndex.reps'),
          initialValue: '${set.reps}',
          textDirection: TextDirection.ltr,
          keyboardType: TextInputType.number,
          textAlign: TextAlign.center,
          decoration: const InputDecoration(isDense: true),
          onChanged: (String text) {
            final int? reps = int.tryParse(text);
            if (reps != null) {
              onSetChanged((setIndex, set.copyWith(reps: reps)));
            }
          },
        ),
      );

  Widget _tickButton(BuildContext context, int setIndex, ActiveWarmupSet set,
          MayosThemeExtension c) =>
      SizedBox(
        width: kLoggerFixedColumnWidth,
        child: IconButton(
          key: ValueKey<String>('logger.warmup.$movementIndex.$setIndex.tick'),
          tooltip: set.ticked
              ? workoutCopyOf(context).markSetNotDone
              : workoutCopyOf(context).markSetDone,
          onPressed: () {
            FocusScope.of(context).unfocus();
            onSetChanged((setIndex, set.copyWith(ticked: !set.ticked)));
          },
          icon: Icon(
            set.ticked ? Icons.check_box : Icons.check_box_outline_blank,
            color: set.ticked ? c.accent : c.textMuted,
          ),
        ),
      );
}

class _WarmupMovementWeightField extends StatefulWidget {
  const _WarmupMovementWeightField({
    required this.set,
    required this.equipment,
    required this.fieldKey,
    required this.onWeightChanged,
  });

  final ActiveWarmupSet set;
  final String? equipment;
  final Key fieldKey;
  final ValueChanged<double?> onWeightChanged;

  @override
  State<_WarmupMovementWeightField> createState() =>
      _WarmupMovementWeightFieldState();
}

class _WarmupMovementWeightFieldState
    extends State<_WarmupMovementWeightField> {
  late final TextEditingController _controller;
  late final FocusNode _focusNode;

  WorkoutEquipmentKind? get _zeroLabelKind =>
      zeroLoadLabelKind(0, widget.equipment);

  String get _inputText {
    final double? weightKg = widget.set.weightKg;
    if (weightKg == null || (weightKg == 0 && _zeroLabelKind != null)) {
      return '';
    }
    return formatCellWeight(weightKg);
  }

  @override
  void initState() {
    super.initState();
    _controller = TextEditingController(text: _inputText);
    _focusNode = FocusNode()..addListener(_onFocusChanged);
  }

  @override
  void didUpdateWidget(covariant _WarmupMovementWeightField oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!_focusNode.hasFocus && oldWidget.set.weightKg != widget.set.weightKg) {
      _controller.text = _inputText;
    }
  }

  @override
  void dispose() {
    _focusNode
      ..removeListener(_onFocusChanged)
      ..dispose();
    _controller.dispose();
    super.dispose();
  }

  void _onFocusChanged() {
    if (!_focusNode.hasFocus &&
        widget.set.weightKg == 0 &&
        _zeroLabelKind != null &&
        double.tryParse(_controller.text) == 0) {
      _controller.clear();
    }
  }

  @override
  Widget build(BuildContext context) => TextFormField(
        key: widget.fieldKey,
        controller: _controller,
        focusNode: _focusNode,
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        textAlign: TextAlign.center,
        textDirection: TextDirection.ltr,
        decoration: InputDecoration(
          hintText: _zeroLabelKind == null
              ? '—'
              : workoutCopyOf(context).zeroLoadWeightLabel(_zeroLabelKind!),
          isDense: true,
        ),
        onChanged: (String text) =>
            widget.onWeightChanged(double.tryParse(text)),
      );
}

/// The day's prescribed Cardio, kept outside set progress and exercise detail.
class CardioLoggingCard extends StatelessWidget {
  const CardioLoggingCard({
    super.key,
    required this.cardio,
    required this.onChanged,
    required this.onAdd,
    required this.onRemove,
  });

  final List<WorkoutCardio> cardio;
  final void Function(int, WorkoutCardio) onChanged;
  final VoidCallback onAdd;
  final ValueChanged<int> onRemove;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.md),
      child: MayosCard(
        padding: const EdgeInsets.all(MayosSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(
              copy.cardio,
              style: MayosTypography.of(context).exerciseTitle.copyWith(
                color: colors.textPrimary,
              ),
            ),
            for (int i = 0; i < cardio.length; i++) ...<Widget>[
              const SizedBox(height: MayosSpacing.sm),
              _entry(context, colors, i, cardio[i]),
            ],
            TextButton.icon(
              key: const ValueKey<String>('logger.cardio.add'),
              onPressed: cardio.length >= 20 ? null : onAdd,
              icon: const Icon(Icons.add),
              label: Text(copy.addCardioEntry),
            ),
          ],
        ),
      ),
    );
  }

  Widget _feel(BuildContext context, MayosThemeExtension colors, int index,
      WorkoutCardio entry, WorkoutCopy copy) => Padding(
        key: ValueKey<String>('logger.cardio.feel.$index'),
        padding: const EdgeInsets.only(top: MayosSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(
              copy.cardioFeelQuestion,
              style: MayosTypography.of(context).sectionHeading.copyWith(
                color: colors.textPrimary,
              ),
            ),
            const SizedBox(height: MayosSpacing.sm),
            Wrap(
              spacing: MayosSpacing.xs,
              runSpacing: MayosSpacing.xs,
              children: <Widget>[
                for (final String feel in const <String>['easy', 'right', 'too_hard'])
                  Semantics(
                    selected: entry.feel == feel,
                    child: MayosButton(
                      key: ValueKey<String>('logger.cardio.feel.$index.$feel'),
                      label: copy.cardioFeel(feel),
                      expand: false,
                      variant: entry.feel == feel
                          ? MayosButtonVariant.primary
                          : MayosButtonVariant.secondary,
                      onPressed: () => onChanged(index, entry.withFeel(feel)),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: MayosSpacing.xs),
            Text(
              copy.cardioFeelOptional,
              style: MayosTypography.of(context).bodySecondary.copyWith(
                color: colors.textSecondary,
              ),
            ),
          ],
        ),
      );

  Widget _entry(BuildContext context, MayosThemeExtension colors, int index,
      WorkoutCardio entry) {
    final WorkoutCopy copy = workoutCopyOf(context);
    final List<String> machines = <String>[
      'treadmill', 'stairmaster', 'bike', 'elliptical', 'rower',
      'outdoor_walk_run', 'other',
    ];
    return Column(key: ValueKey<String>(entry.entryId ?? 'cardio-$index'), crossAxisAlignment: CrossAxisAlignment.stretch, children: <Widget>[
      DropdownButtonFormField<String>(
        key: ValueKey<String>('logger.cardio.machine.$index'),
        initialValue: entry.machine,
        isExpanded: true,
        decoration: InputDecoration(labelText: copy.cardioMachineLabel, isDense: true),
        items: <DropdownMenuItem<String>>[
          for (final String machine in machines)
            DropdownMenuItem<String>(value: machine, child: Text(copy.cardioMachine(machine))),
        ],
        onChanged: (String? value) {
          if (value != null) onChanged(index, entry.copyWith(machine: value));
        },
      ),
      const SizedBox(height: MayosSpacing.xs),
      Row(children: <Widget>[
        Expanded(child: _minutesField(context, index, entry, copy)),
        IconButton(
          key: ValueKey<String>(index == 0 ? 'logger.cardio.tick' : 'logger.cardio.tick.$index'),
          tooltip: entry.ticked ? copy.markCardioNotDone : copy.markCardioDone,
          onPressed: entry.hasValidMinutes && entry.hasValidSettings
              ? () => onChanged(index, entry.copyWith(ticked: !entry.ticked))
              : null,
          icon: Icon(entry.ticked ? Icons.check_box : Icons.check_box_outline_blank,
            color: entry.ticked ? colors.accent : colors.textMuted),
        ),
        if (cardio.length > 1)
          IconButton(
            key: ValueKey<String>('logger.cardio.remove.$index'),
            tooltip: copy.removeCardioEntry,
            onPressed: () => onRemove(index),
            icon: const Icon(Icons.close),
          ),
      ]),
      if (entry.machine == 'treadmill') ...<Widget>[
        _setting(context, index, 'speed', copy.cardioSpeed, entry.speedKmh,
          (double? n) => onChanged(index, entry.copyWith(speedKmh: n, clearSpeed: n == null))),
        _setting(context, index, 'incline', copy.cardioIncline, entry.inclinePct,
          (double? n) => onChanged(index, entry.copyWith(inclinePct: n, clearIncline: n == null))),
      ] else if (entry.machine == 'outdoor_walk_run') ...<Widget>[
        _setting(context, index, 'speed', copy.cardioSpeed, entry.speedKmh,
          (double? n) => onChanged(index, entry.copyWith(speedKmh: n, clearSpeed: n == null))),
        _setting(context, index, 'distance', copy.cardioDistance, entry.distanceM,
          (double? n) => onChanged(index, entry.copyWith(distanceM: n, clearDistance: n == null))),
      ] else if (entry.machine == 'bike' || entry.machine == 'stairmaster' ||
          entry.machine == 'elliptical' || entry.machine == 'rower' || entry.machine == 'other') ...<Widget>[
        _setting(context, index, 'level', copy.cardioLevel, entry.level,
          (double? n) => onChanged(index, entry.copyWith(level: n, clearLevel: n == null))),
        _setting(context, index, 'watts', copy.cardioWatts, entry.watts,
          (double? n) => onChanged(index, entry.copyWith(watts: n, clearWatts: n == null))),
        _setting(context, index, 'distance', copy.cardioDistance, entry.distanceM,
          (double? n) => onChanged(index, entry.copyWith(distanceM: n, clearDistance: n == null))),
      ],
      if (entry.showsFeel) _feel(context, colors, index, entry, copy),
    ]);
  }

  Widget _minutesField(BuildContext context, int index, WorkoutCardio entry,
      WorkoutCopy copy) => TextFormField(
        key: ValueKey<String>(index == 0 ? 'logger.cardio.minutes' : 'logger.cardio.minutes.$index'),
        initialValue: entry.minutes?.toString() ?? '',
        keyboardType: TextInputType.number,
        inputFormatters: <TextInputFormatter>[
          FilteringTextInputFormatter.digitsOnly,
          LengthLimitingTextInputFormatter(3),
          _CardioMinutesInputFormatter(),
        ],
        textDirection: TextDirection.ltr,
        decoration: InputDecoration(labelText: copy.minutes, isDense: true),
        onChanged: (String text) {
          final int? minutes = int.tryParse(text);
          final bool valid = minutes != null && minutes >= 1 && minutes <= 600;
          onChanged(index, entry.withMinutes(minutes, ticked: valid ? entry.ticked : false));
        },
      );

  Widget _setting(BuildContext context, int index, String name, String label,
      num? value, ValueChanged<double?> onChanged) => TextFormField(
        key: ValueKey<String>('logger.cardio.$name.$index'),
        initialValue: value?.toString() ?? '',
        keyboardType: const TextInputType.numberWithOptions(decimal: true),
        textDirection: TextDirection.ltr,
        decoration: InputDecoration(labelText: label, isDense: true,
          errorText: value != null && !_validSetting(name, value)
              ? workoutCopyOf(context).cardioRangeError
              : null),
        onChanged: (String text) => onChanged(text.isEmpty ? null : double.tryParse(text)),
      );

  bool _validSetting(String name, num value) => switch (name) {
    'speed' => value >= 0.1 && value <= 40,
    'incline' => value >= -10 && value <= 40,
    'level' => value >= 1 && value <= 100,
    'watts' => value >= 1 && value <= 2500,
    'distance' => value >= 1 && value <= 100000,
    _ => true,
  };
}

class _CardioMinutesInputFormatter extends TextInputFormatter {
  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) {
    final int? minutes = int.tryParse(newValue.text);
    return newValue.text.isEmpty || (minutes != null && minutes <= 600)
        ? newValue
        : oldValue;
  }
}

class _WarmupTag extends StatelessWidget {
  const _WarmupTag();

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: MayosSpacing.xs,
        vertical: MayosSpacing.xxs,
      ),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.pillRadius,
      ),
      child: Text(workoutCopyOf(context).warmupMovementTag,
          style: MayosTypography.of(context).caption),
    );
  }
}

/// The Unplanned pill, only where it applies (#123).
class _UnplannedTag extends StatelessWidget {
  const _UnplannedTag();

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.xs, vertical: MayosSpacing.xxs),
      decoration: BoxDecoration(
        color: c.secondarySurface,
        borderRadius: MayosRadii.pillRadius,
      ),
      child: Text(workoutCopyOf(context).unplanned,
          style: MayosTypography.of(context).caption),
    );
  }
}

/// One set row of the leaner table (#158, plan §5/§6): the set number
/// (tap to toggle N ↔ W), KG, REPS, the compact RIR selector and the tick —
/// in the three states: pending (neutral, outlined check), **Current set**
/// (blue tint) and ticked (filled check, subtle tint, still editable).
/// Personal-record badges keep sitting under their row (#124).
class SetLoggingRow extends StatelessWidget {
  const SetLoggingRow({
    super.key,
    required this.exerciseIndex,
    required this.setIndex,
    required this.set,
    required this.equipment,
    required this.previous,
    required this.prescriptionHint,
    this.fadedWeightKg,
    required this.badges,
    required this.focus,
    required this.isCurrent,
    this.groupPrescription,
    required this.onSelectCell,
    required this.onToggleWarmup,
    required this.onToggleTick,
    this.onDismissed,
  });

  final int exerciseIndex;
  final int setIndex;
  final ActiveWorkoutSet set;
  final String? equipment;

  /// This row's frozen previous working set, for hints and tick-to-fill.
  final BaselineSet? previous;
  final PrescriptionHint? prescriptionHint;
  final double? fadedWeightKg;
  final SetRecordBadges badges;
  final LoggerCellFocus? focus;

  /// The derived Current set points here (#158): blue tint, no other change.
  final bool isCurrent;
  final String? groupPrescription;

  final ValueChanged<LoggerField> onSelectCell;
  final VoidCallback onToggleWarmup;
  final VoidCallback onToggleTick;
  final VoidCallback? onDismissed;

  ({String? value, String? hint}) _texts(
    LoggerField field,
    WorkoutCopy copy,
  ) => cellTexts(
        LoggerCellState(
          set: set,
          previous: previous,
          prescriptionHint: prescriptionHint,
          equipment: equipment,
          fadedWeightKg: fadedWeightKg,
        ),
        field,
        copy,
      );

  bool _focused(LoggerField field) =>
      focus == LoggerCellFocus(exerciseIndex, setIndex, field);

  /// The cell's surface: focused wins, then the row's own tint shows through
  /// (a ticked or Current row), else the sunken input well.
  Color _surface(MayosThemeExtension c, LoggerField field) {
    if (_focused(field)) {
      return c.selectedSurface;
    }
    if (set.ticked || isCurrent) {
      return Colors.transparent;
    }
    return c.surfaceSunken;
  }

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    final bool muted = set.isWarmup;

    Widget row = Container(
      key: ValueKey<String>('logger.row.$exerciseIndex.$setIndex'),
      margin: const EdgeInsets.symmetric(vertical: MayosSpacing.xxs),
      decoration: BoxDecoration(
        color: isCurrent
            ? c.accentSubtle
            : set.ticked
                ? c.successTint
                : null,
        borderRadius: MayosRadii.smallRadius,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          if (groupPrescription != null)
            Padding(
              padding: const EdgeInsetsDirectional.only(
                start: MayosSpacing.xs,
                end: MayosSpacing.xs,
                top: MayosSpacing.xxs,
              ),
              child: Text(
                groupPrescription!,
                style: MayosTypography.of(context).caption.copyWith(
                  color: c.textMuted,
                ),
                textAlign: copy.isArabic ? TextAlign.end : null,
              ),
            ),
          Row(
            children: <Widget>[
              SizedBox(
                width: kLoggerFixedColumnWidth,
                child: InkWell(
                  key: ValueKey<String>(
                      'logger.setlabel.$exerciseIndex.$setIndex'),
                  borderRadius: MayosRadii.smallRadius,
                  onTap: onToggleWarmup,
                  child: SizedBox(
                    height: kMayosMinTapTarget,
                    child: Center(
                      child: Text(
                        set.isWarmup ? 'W' : '${setIndex + 1}',
                        textDirection: TextDirection.ltr,
                        style: MayosTypography.of(context).numericSmall.copyWith(
                          color: muted ? c.textMuted : c.textPrimary,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              _cell(context, LoggerField.kg, kLoggerValueColumnFlex[0]),
              _cell(context, LoggerField.reps, kLoggerValueColumnFlex[1]),
              Expanded(
                flex: kLoggerValueColumnFlex[2],
                child: RirSelector(
                  cellKey: ValueKey<String>(
                      'logger.cell.$exerciseIndex.$setIndex.rir'),
                  value: _texts(LoggerField.rir, copy).value,
                  hint: _texts(LoggerField.rir, copy).hint,
                  muted: muted,
                  surface: _surface(c, LoggerField.rir),
                  focused: _focused(LoggerField.rir),
                  onTap: () => onSelectCell(LoggerField.rir),
                ),
              ),
              SizedBox(
                // Fixed 48dp for the tick too (#158 review): the tap target
                // never shrinks with a flex share at any screen width.
                width: kLoggerFixedColumnWidth,
                height: kMayosMinTapTarget,
                child: InkWell(
                  key: ValueKey<String>('logger.tick.$exerciseIndex.$setIndex'),
                  borderRadius: MayosRadii.smallRadius,
                  onTap: onToggleTick,
                  child: Center(
                    child: SizedBox(
                      width: kLoggerTickSize,
                      height: kLoggerTickSize,
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          color: set.ticked ? c.accent : null,
                          border: set.ticked
                              ? null
                              : Border.all(color: c.borderStrong),
                          borderRadius: MayosRadii.smallRadius,
                        ),
                        child: Icon(
                          Icons.check,
                          size: MayosIconSizes.medium,
                          color: set.ticked ? c.onAccent : c.textMuted,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
          // The PR badges sit under the row they belong to (#107/#124).
          if (!badges.isEmpty) _badges(context),
        ],
      ),
    );

    if (onDismissed != null) {
      // Keyed by the row's own stable id, so removing an earlier row never
      // re-identifies the one being swiped (#123 item 3).
      row = Dismissible(
        key: ValueKey<String>(set.id),
        direction: DismissDirection.endToStart,
        onDismissed: (_) => onDismissed!(),
        background: Container(
          color: c.danger,
          alignment: AlignmentDirectional.centerEnd,
          padding: const EdgeInsetsDirectional.only(end: MayosSpacing.md),
          child: Icon(Icons.delete, color: c.onDanger),
        ),
        child: row,
      );
    }
    return row;
  }

  /// KG and REPS: the typed value or the faded hint, one tap to edit.
  Widget _cell(BuildContext context, LoggerField field, int flex) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final WorkoutCopy copy = workoutCopyOf(context);
    final ({String? value, String? hint}) texts = _texts(field, copy);
    final Color color =
        texts.value == null || set.isWarmup ? c.textDisabled : c.textPrimary;
    return Expanded(
      flex: flex,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: MayosSpacing.xxs),
        child: Material(
          color: _surface(c, field),
          shape: RoundedRectangleBorder(
            borderRadius: MayosRadii.smallRadius,
            side: BorderSide(
                color: _focused(field) ? c.selectedBorder : Colors.transparent),
          ),
          child: InkWell(
            key: ValueKey<String>(
                'logger.cell.$exerciseIndex.$setIndex.${field.name}'),
            borderRadius: MayosRadii.smallRadius,
            onTap: () => onSelectCell(field),
            child: SizedBox(
              height: kMayosMinTapTarget,
              child: Center(
                child: Text(
                  texts.value ?? texts.hint ?? '–',
                  textDirection: TextDirection.ltr,
                  style: MayosTypography.of(context).numericSmall.copyWith(color: color),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  /// The badges under one set row: the records it still holds solidly first,
  /// then the ones a later set took over — struck through and muted (#107
  /// resolution, #124).
  Widget _badges(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: MayosSpacing.xxs),
        child: Wrap(
          spacing: MayosSpacing.xs,
          runSpacing: MayosSpacing.xxs,
          alignment: WrapAlignment.center,
          children: <Widget>[
            for (final PrRecordKind kind in badges.current)
              PersonalRecordBadge(
                key: ValueKey<String>(
                    'logger.pr.$exerciseIndex.$setIndex.${kind.name}'),
                kind: kind,
              ),
            for (final PrRecordKind kind in badges.beaten)
              PersonalRecordBadge(
                key: ValueKey<String>(
                    'logger.pr.$exerciseIndex.$setIndex.${kind.name}'),
                kind: kind,
                beaten: true,
              ),
          ],
        ),
      );
}

/// The row's RIR cell as a compact selector (#158): the recorded effort
/// (0–4, 5+) or the faded hint, with a chevron saying it opens. Tapping it
/// opens the keypad's existing one-tap chips — 0, 1, 2, 3, 4, 5+ and
/// Unrated (#107/#111) — so the custom keypad and its Next order are
/// untouched, and effort entry stays optional and chip-only.
class RirSelector extends StatelessWidget {
  const RirSelector({
    super.key,
    required this.cellKey,
    required this.value,
    required this.hint,
    required this.muted,
    required this.surface,
    required this.focused,
    required this.onTap,
  });

  /// The cell's stable identity, the same `logger.cell.*` key the kg and
  /// reps cells carry.
  final Key cellKey;

  /// The typed RIR, already formatted (`2`, `5+`), or null when unrated.
  final String? value;

  /// The faded previous/prescription hint shown while there is no value.
  final String? hint;
  final bool muted;
  final Color surface;
  final bool focused;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final Color color = value == null || muted ? c.textDisabled : c.textPrimary;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: MayosSpacing.xxs),
      child: Material(
        color: surface,
        shape: RoundedRectangleBorder(
          borderRadius: MayosRadii.smallRadius,
          side: BorderSide(
              color: focused ? c.selectedBorder : Colors.transparent),
        ),
        child: InkWell(
          key: cellKey,
          borderRadius: MayosRadii.smallRadius,
          onTap: onTap,
          child: SizedBox(
            height: kMayosMinTapTarget,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: <Widget>[
                Flexible(
                  child: Text(
                    value ?? hint ?? '–',
                    textDirection: TextDirection.ltr,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    textAlign: TextAlign.center,
                    style: MayosTypography.of(context).numericSmall.copyWith(color: color),
                  ),
                ),
                Icon(
                  Icons.expand_more,
                  size: MayosIconSizes.small,
                  color: c.textMuted,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
