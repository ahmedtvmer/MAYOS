import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../providers.dart';
import '../exercise_picker_dialog.dart';

/// What the Player did with one photo card (#901 §3).
enum ChatPhotoProposalOutcome { saved, declined }

final RegExp _cardConfirmationWord = RegExp(
  r'^(?:yes|yeah|yep|yup|ok|okay|sure|confirm|confirmed|i|save|it|log|done|please|pls|'
  r'aywa|aiwa|ah|tamam|tmam|mashy|mashi|sagelo|sagel|'
  r'ايوه|ايوة|أيوه|أيوة|اه|آه|تمام|ماشي|اكيد|أكيد|اوكي|أوكي|سجل|سجله|سجلها|احفظ|احفظه|احفظها|اكد|أكد|موافق)$',
);

/// A short "yes" to an open food card («تمام سجله», "i confirm", #1053): the
/// app saves the card as shown, as if the Player tapped Save.
bool isFoodCardConfirmation(String text) {
  final List<String> words = text
      .toLowerCase()
      .replaceAll(RegExp(r'[^\p{L}\p{N}\s]', unicode: true), ' ')
      .split(RegExp(r'\s+'))
      .where((String word) => word.isNotEmpty)
      .toList();
  return words.isNotEmpty &&
      words.length <= 4 &&
      words.every(_cardConfirmationWord.hasMatch) &&
      !words.every((String word) => const <String>{'i', 'it', 'please', 'pls'}.contains(word));
}

/// A confirm-before-save card from a chat photo (#901 §3).
///
/// The values are what the assistant read; the Player edits them, then saves
/// or declines. Nothing is written until **Save**: food and body composition
/// go to the service, sets and cardio join the workout in progress (they are
/// committed with it, like sets logged by hand). Declining writes nothing.
class ChatPhotoProposalCard extends ConsumerStatefulWidget {
  const ChatPhotoProposalCard({
    super.key,
    required this.proposal,
    required this.arabic,
    required this.outcome,
    required this.onResolved,
    this.onQuickSave,
    this.now,
  });

  final Map<String, dynamic> proposal;
  final bool arabic;
  final ChatPhotoProposalOutcome? outcome;
  final void Function(ChatPhotoProposalOutcome outcome, {String? chatMessage})
      onResolved;

  /// Hands the chat a way to save an unedited food card when the Player types
  /// a short "yes" (#1053); called with null when the card goes away.
  final ValueChanged<Future<bool> Function()?>? onQuickSave;

  /// The clock for the default meal and test date; tests pin it.
  final DateTime Function()? now;

  @override
  ConsumerState<ChatPhotoProposalCard> createState() =>
      _ChatPhotoProposalCardState();
}

/// One editable number or text cell; `null` text means the value is blank.
class _Field {
  _Field(this.key, Object? value, {required this.testKey})
      : controller = TextEditingController(
          text: value == null ? '' : _format(value),
        ) {
    initial = controller.text.trim();
  }

  final String key;

  /// The value the card first showed; a typed "yes" saves only an unedited card.
  late final String initial;

  /// A stable widget key suffix, so tests can find this cell.
  final String testKey;
  final TextEditingController controller;

  String get text => controller.text.trim();

  double? get number => double.tryParse(text.replaceAll(',', '.'));

  static String _format(Object value) {
    if (value is num) {
      return value == value.roundToDouble()
          ? value.toInt().toString()
          : value.toString();
    }
    return value.toString();
  }
}

class _FoodRow {
  _FoodRow(Map<String, dynamic> item, int index)
      : name = _Field('name', item['name'], testKey: 'food_${index}_name'),
        grams = _Field('grams', item['grams'], testKey: 'food_${index}_grams'),
        kcal = _Field('energy_kcal', item['energy_kcal'], testKey: 'food_${index}_energy_kcal'),
        protein = _Field('protein_g', item['protein_g'], testKey: 'food_${index}_protein_g'),
        carbs = _Field('carbohydrate_g', item['carbohydrate_g'], testKey: 'food_${index}_carbohydrate_g'),
        fat = _Field('fat_g', item['fat_g'], testKey: 'food_${index}_fat_g'),
        source = item['source'] is String ? item['source'] as String : 'estimate',
        portionLabel = item['portion_label'] is String && (item['portion_label'] as String).trim().isNotEmpty
            ? (item['portion_label'] as String).trim()
            : null,
        nutrientsPer100g = _per100g(item['nutrients_per_100g']);

  static Map<String, double>? _per100g(dynamic value) {
    if (value is! Map<String, dynamic>) return null;
    final Map<String, double> parsed = <String, double>{};
    for (final String key in <String>['energy_kcal', 'protein_g', 'carbohydrate_g', 'fat_g']) {
      final dynamic raw = value[key];
      if (raw is num && raw.isFinite && raw >= 0) {
        parsed[key] = raw.toDouble();
      }
    }
    return parsed.containsKey('energy_kcal') ? parsed : null;
  }

  final _Field name;
  final _Field grams;
  final _Field kcal;
  final _Field protein;
  final _Field carbs;
  final _Field fat;
  final String source;
  final String? portionLabel;
  final Map<String, double>? nutrientsPer100g;

  bool get isMayosData => source == 'library' || source == 'personal';

  List<_Field> get allFields => <_Field>[name, grams, kcal, protein, carbs, fat];
  List<_Field> get macroFields => <_Field>[protein, carbs, fat];
}

class _ExerciseRow {
  _ExerciseRow(Map<String, dynamic> exercise, int index)
      : readName = exercise['read_name']?.toString() ?? '',
        exerciseId = exercise['exercise_id'] as String?,
        exerciseName = exercise['exercise_name'] as String?,
        sets = _sets(exercise['sets'], index);

  static List<(_Field, _Field)> _sets(dynamic value, int index) {
    final List<Map<String, dynamic>> rows = <Map<String, dynamic>>[
      for (final dynamic set in (value is List<dynamic> ? value : <dynamic>[]))
        if (set is Map<String, dynamic>) set,
    ];
    return <(_Field, _Field)>[
      for (int i = 0; i < rows.length; i++)
        (
          _Field('weight_kg', rows[i]['weight_kg'], testKey: 'set_${index}_${i}_weight_kg'),
          _Field('reps', rows[i]['reps'], testKey: 'set_${index}_${i}_reps'),
        ),
    ];
  }

  final String readName;
  String? exerciseId;
  String? exerciseName;
  final List<(_Field, _Field)> sets;
}

const List<String> _mealLabels = <String>['breakfast', 'lunch', 'dinner', 'snack'];
const List<String> _machines = <String>[
  'treadmill', 'stairmaster', 'bike', 'elliptical', 'rower', 'outdoor_walk_run', 'other',
];

class _ChatPhotoProposalCardState extends ConsumerState<ChatPhotoProposalCard> {
  bool _busy = false;
  String? _error;
  late String _mealLabel;
  late String _machine;
  final List<_FoodRow> _foods = <_FoodRow>[];
  final List<_ExerciseRow> _exercises = <_ExerciseRow>[];
  final Map<String, _Field> _fields = <String, _Field>{};

  String get _kind => widget.proposal['kind'] as String;
  bool get _ar => widget.arabic;
  DateTime _now() => (widget.now ?? DateTime.now)();

  @override
  void initState() {
    super.initState();
    final Map<String, dynamic> p = widget.proposal;
    final int hour = _now().hour;
    _mealLabel = hour < 11 ? 'breakfast' : hour < 16 ? 'lunch' : hour < 22 ? 'dinner' : 'snack';
    _machine = _machines.contains(p['machine']) ? p['machine'] as String : 'other';
    switch (_kind) {
      case 'food':
        for (final dynamic item in (p['items'] as List<dynamic>? ?? <dynamic>[])) {
          if (item is Map<String, dynamic>) {
            _foods.add(_FoodRow(item, _foods.length));
          }
        }
      case 'sets':
        for (final dynamic exercise in (p['exercises'] as List<dynamic>? ?? <dynamic>[])) {
          if (exercise is Map<String, dynamic>) {
            _exercises.add(_ExerciseRow(exercise, _exercises.length));
          }
        }
      case 'cardio':
        for (final String key in <String>['minutes', 'distance_m', 'speed_kmh', 'incline_pct', 'level', 'watts', 'calories_kcal']) {
          final Object? value = key == 'distance_m' && p[key] is num
              ? (p[key] as num) / 1000
              : p[key];
          _fields[key] = _Field(key, value, testKey: key);
        }
      case 'body_composition':
        _fields['test_date'] = _Field('test_date', p['test_date'] ?? _isoDate(_now()), testKey: 'test_date');
        for (final String key in <String>[
          'weight_kg', 'skeletal_muscle_kg', 'body_fat_kg', 'body_fat_pct',
          'fat_free_mass_kg', 'bmr_kcal', 'visceral_fat_level',
        ]) {
          _fields[key] = _Field(key, p[key], testKey: key);
        }
    }
    _initialFoodRows = _foods.length;
    if (_kind == 'food') widget.onQuickSave?.call(_quickSave);
  }

  int _initialFoodRows = 0;

  bool get _foodEdited =>
      _foods.length != _initialFoodRows ||
      _foods.any((_FoodRow row) => row.allFields.any((_Field field) => field.text != field.initial));

  /// Saves the card as shown; false when it was edited, is busy or is already resolved.
  Future<bool> _quickSave() async {
    if (!mounted || widget.outcome != null || _busy || _foodEdited) return false;
    await _save(cardTap: false);
    return mounted && _error == null;
  }

  @override
  void dispose() {
    if (_kind == 'food') widget.onQuickSave?.call(null);
    for (final _FoodRow row in _foods) {
      for (final _Field field in row.allFields) {
        field.controller.dispose();
      }
    }
    for (final _ExerciseRow row in _exercises) {
      for (final (_Field weight, _Field reps) in row.sets) {
        weight.controller.dispose();
        reps.controller.dispose();
      }
    }
    for (final _Field field in _fields.values) {
      field.controller.dispose();
    }
    super.dispose();
  }

  static String _isoDate(DateTime day) =>
      '${day.year.toString().padLeft(4, '0')}-${day.month.toString().padLeft(2, '0')}-${day.day.toString().padLeft(2, '0')}';

  String get _title => switch (_kind) {
        'food' => _ar ? 'أضيف الأكل ده لسجل الأكل؟' : 'Add these foods to your Food log?',
        'sets' => _ar ? 'أضيف المجموعات دي لتمرينك؟' : 'Add these sets to your workout?',
        'cardio' => _ar ? 'أضيف الكارديو ده لتمرينك؟' : 'Add this cardio to your workout?',
        _ => _ar ? 'أحفظ نتيجة قياس الجسم دي؟' : 'Save this body composition test?',
      };

  String _label(String key) => switch (key) {
        'name' => _ar ? 'الأكلة' : 'Food',
        'grams' => _ar ? 'جرام' : 'Grams',
        'energy_kcal' => 'kcal',
        'protein_g' => _ar ? 'بروتين g' : 'Protein g',
        'carbohydrate_g' => _ar ? 'كارب g' : 'Carbs g',
        'fat_g' => _ar ? 'دهون g' : 'Fat g',
        'weight_kg' => _ar ? 'الوزن kg' : 'Weight kg',
        'reps' => _ar ? 'عدات' : 'Reps',
        'minutes' => _ar ? 'دقايق' : 'Minutes',
        'distance_m' => _ar ? 'المسافة km' : 'Distance km',
        'speed_kmh' => _ar ? 'السرعة km/h' : 'Speed km/h',
        'incline_pct' => _ar ? 'الميل %' : 'Incline %',
        'level' => _ar ? 'المستوى' : 'Level',
        'watts' => 'W',
        'calories_kcal' => 'kcal',
        'test_date' => _ar ? 'تاريخ القياس (YYYY-MM-DD)' : 'Test date (YYYY-MM-DD)',
        'skeletal_muscle_kg' => _ar ? 'العضل kg' : 'Muscle kg',
        'body_fat_kg' => _ar ? 'الدهون kg' : 'Body fat kg',
        'body_fat_pct' => _ar ? 'الدهون %' : 'Body fat %',
        'fat_free_mass_kg' => _ar ? 'الكتلة بدون دهون kg' : 'Fat-free mass kg',
        'bmr_kcal' => 'BMR kcal',
        'visceral_fat_level' => _ar ? 'دهون الأحشاء' : 'Visceral fat',
        _ => key,
      };

  String _mealName(String label) => switch (label) {
        'breakfast' => _ar ? 'فطار' : 'Breakfast',
        'lunch' => _ar ? 'غدا' : 'Lunch',
        'dinner' => _ar ? 'عشا' : 'Dinner',
        _ => _ar ? 'سناك' : 'Snack',
      };

  String _machineName(String machine) => switch (machine) {
        'treadmill' => _ar ? 'مشاية' : 'Treadmill',
        'stairmaster' => _ar ? 'سلم' : 'Stair climber',
        'bike' => _ar ? 'عجلة' : 'Bike',
        'elliptical' => _ar ? 'إليبتيكال' : 'Elliptical',
        'rower' => _ar ? 'تجديف' : 'Rower',
        'outdoor_walk_run' => _ar ? 'مشي أو جري برا' : 'Outdoor walk/run',
        _ => _ar ? 'تاني' : 'Other',
      };

  Widget _cell(
    _Field field, {
    bool text = false,
    double width = 84,
    ValueChanged<String>? onChanged,
  }) =>
      SizedBox(
        width: width,
        child: TextField(
          key: Key('photo_proposal_${field.testKey}'),
          controller: field.controller,
          enabled: !_busy && widget.outcome == null,
          onChanged: onChanged,
          keyboardType: text
              ? TextInputType.text
              : const TextInputType.numberWithOptions(decimal: true),
          inputFormatters: text
              ? null
              : <TextInputFormatter>[FilteringTextInputFormatter.allow(RegExp(r'[0-9.,\-]'))],
          decoration: InputDecoration(labelText: _label(field.key), isDense: true),
        ),
      );

  void _onGramsChanged(_FoodRow row) {
    final Map<String, double>? per100 = row.nutrientsPer100g;
    if (per100 == null) return;
    final double? grams = row.grams.number;
    if (grams == null || grams <= 0 || grams > 5000) return;
    void scale(_Field field, String key) {
      final double? base = per100[key];
      if (base == null) return;
      final double value = double.parse((base * grams / 100.0).toStringAsFixed(2));
      field.controller.text = _Field._format(value);
    }

    scale(row.kcal, 'energy_kcal');
    scale(row.protein, 'protein_g');
    scale(row.carbs, 'carbohydrate_g');
    scale(row.fat, 'fat_g');
  }

  String _foodSourceCaption(_FoodRow row) {
    final String base = switch (row.source) {
      'library' => _ar ? 'مكتبة أطعمة MAYOS' : 'MAYOS Food library',
      'personal' => _ar ? 'طعام خاص' : 'Personal food',
      _ => _ar ? 'تقدير' : 'Estimate',
    };
    if (row.portionLabel == null) return base;
    return _ar
        ? '$base · الحصة المعتادة: ${row.portionLabel}'
        : '$base · Usual portion: ${row.portionLabel}';
  }

  // ---------------------------------------------------------------------------
  // Saving
  // ---------------------------------------------------------------------------

  String? _invalid() => _ar ? 'راجع الأرقام وجرّب تاني.' : 'Check the values and try again.';

  Future<void> _save({bool cardTap = true}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    String? error;
    String? chatMessage;
    try {
      switch (_kind) {
        case 'food':
          (error, chatMessage) = await _saveFood(cardTap: cardTap);
        case 'sets':
          error = await _saveSets();
        case 'cardio':
          error = await _saveCardio();
        default:
          (error, chatMessage) = await _saveBodyComposition(cardTap: cardTap);
      }
    } on ApiException catch (failure) {
      error = mounted
          ? displayCopyOf(context).failureMessage(apiFailureMessage(failure))
          : null;
    } on Object {
      error = _ar ? 'مقدرتش أحفظ. جرّب تاني.' : 'Could not save. Try again.';
    }
    if (!mounted) return;
    setState(() {
      _busy = false;
      _error = error;
    });
    if (error == null) {
      widget.onResolved(ChatPhotoProposalOutcome.saved, chatMessage: chatMessage);
    }
  }

  Future<(String?, String?)> _saveFood({required bool cardTap}) async {
    final List<Map<String, dynamic>> items = <Map<String, dynamic>>[];
    for (final _FoodRow row in _foods) {
      final String name = row.name.text;
      final double? kcal = row.kcal.number;
      if (row.allFields.every((_Field field) => field.text.isEmpty)) continue;
      if (row.grams.text.isNotEmpty) {
        final double? grams = row.grams.number;
        if (grams == null || grams <= 0 || grams > 5000) return (_invalid(), null);
      }
      if (name.isEmpty || kcal == null || kcal < 0) return (_invalid(), null);
      final Map<String, dynamic> item = <String, dynamic>{'name': name, 'energy_kcal': kcal};
      for (final _Field macro in row.macroFields) {
        if (macro.text.isEmpty) continue;
        final double? grams = macro.number;
        if (grams == null || grams < 0) return (_invalid(), null);
        item[macro.key] = grams;
      }
      items.add(item);
    }
    if (items.isEmpty) return (_invalid(), null);
    final auth = ref.read(authControllerProvider.notifier);
    final String? accountId =
        ref.read(authControllerProvider).session?.account.accountId;
    final StateController<int> nutritionRevision =
        ref.read(playerNutritionRevisionProvider.notifier);
    final String? chatMessage = await ref.read(apiClientProvider).saveChatFoodItems(
          day: _isoDate(_now()),
          mealLabel: _mealLabel,
          items: items,
          cardTap: cardTap,
        );
    if (accountId != null &&
        auth.ownsAccount(accountId) &&
        nutritionRevision.mounted) {
      nutritionRevision.state++;
    }
    return (null, chatMessage);
  }

  String _noWorkout() => _ar
      ? 'ابدأ تمرين النهارده الأول، وبعدين دوس إضافة.'
      : "Start today's workout first, then tap Add.";

  Future<String?> _saveSets() async {
    final controller = ref.read(activeWorkoutControllerProvider.notifier);
    if (ref.read(activeWorkoutControllerProvider).workout == null) return _noWorkout();
    final List<(_ExerciseRow, List<({double weightKg, int reps})>)> ready =
        <(_ExerciseRow, List<({double weightKg, int reps})>)>[];
    for (final _ExerciseRow row in _exercises) {
      if (row.exerciseId == null) {
        return _ar ? 'اختار التمرين اللي مش متعرف الأول.' : 'Pick the exercise for each unmatched name first.';
      }
      final List<({double weightKg, int reps})> sets = <({double weightKg, int reps})>[];
      for (final (_Field weight, _Field reps) in row.sets) {
        final double? kg = weight.text.isEmpty ? 0 : weight.number;
        final int? count = int.tryParse(reps.text);
        if (kg == null || kg < 0 || kg > 1000 || count == null || count < 1 || count > 200) {
          return _invalid();
        }
        sets.add((weightKg: kg, reps: count));
      }
      if (sets.isNotEmpty) ready.add((row, sets));
    }
    if (ready.isEmpty) return _invalid();
    for (final (_ExerciseRow row, List<({double weightKg, int reps})> sets) in ready) {
      final bool added = await controller.addConfirmedExercise(
        exerciseId: row.exerciseId!,
        exerciseName: row.exerciseName ?? row.readName,
        sets: sets,
      );
      if (!added) return _noWorkout();
    }
    return null;
  }

  Future<String?> _saveCardio() async {
    final controller = ref.read(activeWorkoutControllerProvider.notifier);
    if (ref.read(activeWorkoutControllerProvider).workout == null) return _noWorkout();
    double? optional(String key, double low, double high) {
      final _Field field = _fields[key]!;
      if (field.text.isEmpty) return null;
      final double? value = field.number;
      return value != null && value >= low && value <= high ? value : double.nan;
    }

    final int? minutes = int.tryParse(_fields['minutes']!.text);
    final double? distanceKm = optional('distance_m', 0.001, 100);
    final double? speed = optional('speed_kmh', 0.1, 40);
    final double? incline = optional('incline_pct', -10, 40);
    final double? level = optional('level', 1, 100);
    final double? watts = optional('watts', 1, 2500);
    final double? calories = optional('calories_kcal', 1, 5000);
    if (minutes == null || minutes < 1 || minutes > 600 ||
        <double?>[distanceKm, speed, incline, level, watts, calories]
            .any((double? value) => value != null && value.isNaN)) {
      return _invalid();
    }
    final bool added = await controller.addConfirmedCardio(WorkoutCardio(
      entryId: 'cardio-${DateTime.now().microsecondsSinceEpoch}',
      machine: _machine,
      minutes: minutes,
      speedKmh: speed,
      inclinePct: incline,
      level: level,
      watts: watts,
      distanceM: distanceKm == null ? null : (distanceKm * 1000).roundToDouble(),
      caloriesKcal: calories?.round(),
      caloriesAreEstimate: false,
      ticked: true,
    ));
    return added ? null : _noWorkout();
  }

  Future<(String?, String?)> _saveBodyComposition({required bool cardTap}) async {
    final String date = _fields['test_date']!.text;
    if (!RegExp(r'^\d{4}-\d{2}-\d{2}$').hasMatch(date) || DateTime.tryParse(date) == null) {
      return (_invalid(), null);
    }
    final double? weight = _fields['weight_kg']!.number;
    if (weight == null || weight <= 0) return (_invalid(), null);
    final Map<String, dynamic> body = <String, dynamic>{'test_date': date, 'weight_kg': weight};
    for (final String key in <String>[
      'skeletal_muscle_kg', 'body_fat_kg', 'body_fat_pct', 'fat_free_mass_kg',
      'bmr_kcal', 'visceral_fat_level',
    ]) {
      final _Field field = _fields[key]!;
      if (field.text.isEmpty) continue;
      final double? value = field.number;
      if (value == null) return (_invalid(), null);
      body[key] = key == 'bmr_kcal' ? value.round() : value;
    }
    final auth = ref.read(authControllerProvider.notifier);
    final String? accountId =
        ref.read(authControllerProvider).session?.account.accountId;
    final StateController<int> bodyCompositionRevision =
        ref.read(bodyCompositionRevisionProvider.notifier);
    final String? chatMessage = await ref
        .read(apiClientProvider)
        .saveBodyCompositionTest(body, cardTap: cardTap);
    if (accountId != null &&
        auth.ownsAccount(accountId) &&
        bodyCompositionRevision.mounted) {
      bodyCompositionRevision.state++;
    }
    return (null, chatMessage);
  }

  Future<void> _pickExercise(_ExerciseRow row) async {
    final ExerciseCatalogEntry? entry = await showDialog<ExerciseCatalogEntry>(
      context: context,
      builder: (BuildContext context) => ExercisePickerDialog(
        title: _ar ? 'اختار التمرين' : 'Pick the exercise',
      ),
    );
    if (entry == null || !mounted) return;
    setState(() {
      row.exerciseId = entry.id;
      row.exerciseName = entry.name;
    });
  }

  // ---------------------------------------------------------------------------
  // Layout
  // ---------------------------------------------------------------------------

  List<Widget> _body() {
    final bool open = !_busy && widget.outcome == null;
    switch (_kind) {
      case 'food':
        final bool hasEstimate = _foods.any((_FoodRow row) => !row.isMayosData);
        return <Widget>[
          Wrap(spacing: MayosSpacing.xs, children: <Widget>[
            for (final String label in _mealLabels)
              ChoiceChip(
                key: Key('photo_proposal_meal_$label'),
                label: Text(_mealName(label)),
                selected: _mealLabel == label,
                onSelected: open ? (_) => setState(() => _mealLabel = label) : null,
              ),
          ]),
          for (int i = 0; i < _foods.length; i++) ...<Widget>[
            Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.xs),
              child: Text(
                _foodSourceCaption(_foods[i]),
                key: Key('photo_proposal_food_${i}_source'),
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
            Padding(
              padding: const EdgeInsets.only(top: MayosSpacing.xxs),
              child: Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
                _cell(_foods[i].name, text: true, width: 180),
                _cell(_foods[i].grams, width: 72, onChanged: (_) => _onGramsChanged(_foods[i])),
                _cell(_foods[i].kcal, width: 72),
                _cell(_foods[i].protein, width: 72),
                _cell(_foods[i].carbs, width: 72),
                _cell(_foods[i].fat, width: 72),
              ]),
            ),
          ],
          Padding(
            padding: const EdgeInsets.only(top: MayosSpacing.xs),
            child: Text(
              hasEstimate
                  ? (_ar
                      ? 'القيم التقديرية موضحة أعلاه؛ عدّلها إذا لزم.'
                      : 'Estimated values are marked above; edit them if needed.')
                  : (_ar
                      ? 'القيم من بيانات MAYOS؛ عدّل الجرامات أو القيم إذا لزم.'
                      : 'Values are from MAYOS data; edit grams or values if needed.'),
              key: const Key('photo_proposal_food_note'),
            ),
          ),
        ];
      case 'sets':
        return <Widget>[
          for (final _ExerciseRow row in _exercises) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Row(children: <Widget>[
              Expanded(
                child: Text(
                  row.exerciseName ??
                      (_ar ? '«${row.readName}» مش متعرف' : '"${row.readName}" not matched'),
                  style: Theme.of(context).textTheme.titleSmall,
                ),
              ),
              TextButton(
                key: Key('photo_proposal_pick_${_exercises.indexOf(row)}'),
                onPressed: open ? () => _pickExercise(row) : null,
                child: Text(row.exerciseId == null
                    ? (_ar ? 'اختار' : 'Pick')
                    : (_ar ? 'غيّر' : 'Change')),
              ),
            ]),
            for (final (_Field weight, _Field reps) in row.sets)
              Wrap(spacing: MayosSpacing.xs, children: <Widget>[_cell(weight), _cell(reps)]),
          ],
        ];
      case 'cardio':
        return <Widget>[
          DropdownButton<String>(
            key: const Key('photo_proposal_machine'),
            value: _machine,
            onChanged: open ? (String? value) => setState(() => _machine = value ?? _machine) : null,
            items: <DropdownMenuItem<String>>[
              for (final String machine in _machines)
                DropdownMenuItem<String>(value: machine, child: Text(_machineName(machine))),
            ],
          ),
          Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
            for (final _Field field in _fields.values) _cell(field),
          ]),
        ];
      default:
        return <Widget>[
          _cell(_fields['test_date']!, text: true, width: 220),
          const SizedBox(height: MayosSpacing.xs),
          Wrap(spacing: MayosSpacing.xs, runSpacing: MayosSpacing.xs, children: <Widget>[
            for (final _Field field in _fields.values.skip(1)) _cell(field, width: 110),
          ]),
        ];
    }
  }

  @override
  Widget build(BuildContext context) {
    final ChatPhotoProposalOutcome? outcome = widget.outcome;
    final bool workoutNeeded = _kind == 'sets' || _kind == 'cardio';
    final bool noWorkout = workoutNeeded &&
        ref.watch(activeWorkoutControllerProvider).workout == null;
    return Card(
      key: Key('chat_photo_proposal_${widget.proposal['id']}'),
      child: Padding(
        padding: const EdgeInsets.all(MayosSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(_title, style: Theme.of(context).textTheme.titleSmall),
            ..._body(),
            if (noWorkout && outcome == null) ...<Widget>[
              const SizedBox(height: MayosSpacing.xs),
              Text(_noWorkout(), key: const Key('photo_proposal_no_workout')),
            ],
            if (_error != null) ...<Widget>[
              const SizedBox(height: MayosSpacing.xs),
              Text(_error!,
                  key: const Key('photo_proposal_error'),
                  style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ],
            const SizedBox(height: MayosSpacing.sm),
            if (outcome == ChatPhotoProposalOutcome.saved)
              Text(
                workoutNeeded
                    ? (_ar ? 'اتضافت لتمرينك. هتتحفظ لما تخلّص التمرين.' : 'Added to your workout. It saves when you finish.')
                    : (_ar ? 'اتحفظ.' : 'Saved.'),
                key: const Key('photo_proposal_saved'),
              )
            else if (outcome == ChatPhotoProposalOutcome.declined)
              Text(_ar ? 'متحفظش حاجة.' : 'Nothing was saved.',
                  key: const Key('photo_proposal_declined'))
            else
              Wrap(spacing: MayosSpacing.xs, children: <Widget>[
                FilledButton(
                  key: const Key('photo_proposal_save'),
                  onPressed: _busy || noWorkout ? null : () => _save(cardTap: true),
                  child: Text(workoutNeeded ? (_ar ? 'إضافة' : 'Add') : (_ar ? 'حفظ' : 'Save')),
                ),
                TextButton(
                  key: const Key('photo_proposal_decline'),
                  onPressed: _busy ? null : () => widget.onResolved(ChatPhotoProposalOutcome.declined),
                  child: Text(_ar ? 'لأ، شكرًا' : 'No thanks'),
                ),
              ]),
          ],
        ),
      ),
    );
  }
}
