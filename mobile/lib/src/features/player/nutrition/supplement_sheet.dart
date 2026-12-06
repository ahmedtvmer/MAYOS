import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/display_language/controller.dart';
import '../../../core/display_language/supplements_copy.dart';
import '../../../core/supplement_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../providers.dart';

/// Opens the add/edit sheet; true when something was saved or removed (#975).
Future<bool?> showSupplementSheet(BuildContext context, Supplement? supplement) =>
    showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => SupplementSheet(supplement: supplement),
    );

class SupplementSheet extends ConsumerStatefulWidget {
  const SupplementSheet({super.key, this.supplement});
  final Supplement? supplement;

  @override
  ConsumerState<SupplementSheet> createState() => _SupplementSheetState();
}

class _SupplementSheetState extends ConsumerState<SupplementSheet> {
  static const List<String> _units = <String>['capsule', 'tablet', 'g', 'scoop', 'ml'];
  static const List<String> _foodKeys = <String>[
    'energy_kcal',
    'protein_g',
    'carbohydrate_g',
    'fat_g',
  ];

  late final TextEditingController _name =
      TextEditingController(text: widget.supplement?.name ?? '');
  late final TextEditingController _amount = TextEditingController(
      text: widget.supplement == null ? '1' : _number(widget.supplement!.amount));
  late String _unit = widget.supplement?.unit ?? 'capsule';
  late List<String> _times = <String>[...?widget.supplement?.times];
  late String? _cue = widget.supplement?.cue;
  late String _days = widget.supplement?.days ?? 'every_day';
  late bool _remind = widget.supplement?.remind ?? true;
  late bool _countFood = widget.supplement?.food != null;
  late final Map<String, TextEditingController> _food =
      <String, TextEditingController>{
    for (final String key in _foodKeys)
      key: TextEditingController(
          text: widget.supplement?.food == null
              ? ''
              : _number((widget.supplement!.food![key] as num).toDouble())),
  };
  bool _saving = false;
  String? _error;

  static String _number(double value) =>
      value == value.roundToDouble() ? value.toInt().toString() : value.toString();

  @override
  void dispose() {
    _name.dispose();
    _amount.dispose();
    for (final TextEditingController controller in _food.values) {
      controller.dispose();
    }
    super.dispose();
  }

  void _pick(String name, String unit) => setState(() {
        _name.text = name;
        _unit = unit;
        // Whey usually counts in the Food log; the Player enters the label values.
        if (name == 'Whey protein') _countFood = true;
      });

  Future<void> _addTime() async {
    final TimeOfDay? time = await showTimePicker(
        context: context, initialTime: const TimeOfDay(hour: 9, minute: 0));
    if (time == null || !mounted) return;
    final String clock =
        '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';
    setState(() => _times = <String>{..._times, clock}.toList()..sort());
  }

  Future<void> _save(SupplementsCopy copy) async {
    final double? amount = double.tryParse(_amount.text.trim());
    if (_name.text.trim().isEmpty || amount == null || amount <= 0) {
      setState(() => _error = copy.saveFailed);
      return;
    }
    if (_times.isEmpty && _cue == null) {
      setState(() => _error = copy.needWhen);
      return;
    }
    Map<String, dynamic>? food;
    if (_countFood) {
      food = <String, dynamic>{
        for (final String key in _foodKeys)
          key: double.tryParse(_food[key]!.text.trim()) ?? 0,
      };
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      await ref.read(apiClientProvider).saveSupplement(<String, dynamic>{
        'name': _name.text.trim(),
        'amount': amount,
        'unit': _unit,
        'times': _times,
        'cue': _cue,
        'days': _days,
        'remind': _remind,
        'food': food,
      }, id: widget.supplement?.id);
      if (mounted) Navigator.of(context).pop(true);
    } on Object {
      if (mounted) setState(() => _error = copy.saveFailed);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  Future<void> _remove(SupplementsCopy copy) async {
    setState(() => _saving = true);
    try {
      await ref.read(apiClientProvider).archiveSupplement(widget.supplement!.id);
      if (mounted) Navigator.of(context).pop(true);
    } on Object {
      if (mounted) setState(() => _error = copy.saveFailed);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final SupplementsCopy copy =
        SupplementsCopy(ref.watch(displayLanguageProvider));
    final TextTheme text = Theme.of(context).textTheme;
    final List<TextInputFormatter> decimal = <TextInputFormatter>[
      FilteringTextInputFormatter.allow(RegExp(r'[0-9.]')),
    ];
    return Directionality(
      textDirection: copy.arabic ? TextDirection.rtl : TextDirection.ltr,
      child: Padding(
        padding: EdgeInsets.only(bottom: MediaQuery.viewInsetsOf(context).bottom),
        child: ListView(
          key: const Key('supplement_sheet'),
          shrinkWrap: true,
          padding: const EdgeInsets.all(MayosSpacing.md),
          children: <Widget>[
            Text(widget.supplement == null ? copy.addTitle : copy.editTitle,
                style: text.titleLarge),
            const SizedBox(height: MayosSpacing.sm),
            TextField(
              key: const Key('supplement_name'),
              controller: _name,
              maxLength: 60,
              decoration: InputDecoration(labelText: copy.name),
            ),
            if (widget.supplement == null)
              Wrap(
                spacing: MayosSpacing.xs,
                runSpacing: MayosSpacing.xs,
                children: <Widget>[
                  for (final (String name, String unit) in supplementQuickPicks)
                    ActionChip(
                      key: Key('supplement_pick_$name'),
                      label: Text(name),
                      onPressed: () => _pick(name, unit),
                    ),
                ],
              ),
            const SizedBox(height: MayosSpacing.sm),
            Row(
              children: <Widget>[
                Expanded(
                  child: TextField(
                    key: const Key('supplement_amount'),
                    controller: _amount,
                    keyboardType:
                        const TextInputType.numberWithOptions(decimal: true),
                    inputFormatters: decimal,
                    decoration: InputDecoration(labelText: copy.amount),
                  ),
                ),
                const SizedBox(width: MayosSpacing.sm),
                Expanded(
                  child: DropdownButtonFormField<String>(
                    key: const Key('supplement_unit'),
                    initialValue: _unit,
                    decoration: InputDecoration(labelText: copy.unitLabel),
                    items: <DropdownMenuItem<String>>[
                      for (final String unit in _units)
                        DropdownMenuItem<String>(
                            value: unit, child: Text(copy.unit(unit))),
                    ],
                    onChanged: (String? unit) =>
                        setState(() => _unit = unit ?? _unit),
                  ),
                ),
              ],
            ),
            const SizedBox(height: MayosSpacing.md),
            Text(copy.timesLabel, style: text.labelLarge),
            Wrap(
              spacing: MayosSpacing.xs,
              runSpacing: MayosSpacing.xs,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                for (final String time in _times)
                  InputChip(
                    key: Key('supplement_time_$time'),
                    label: Text(time),
                    deleteButtonTooltipMessage: copy.removeTime(time),
                    onDeleted: () => setState(() => _times.remove(time)),
                  ),
                if (_times.length < 6)
                  ActionChip(
                    key: const Key('supplement_add_time'),
                    label: Text(copy.addTime),
                    onPressed: _addTime,
                  ),
              ],
            ),
            Wrap(
              spacing: MayosSpacing.xs,
              children: <Widget>[
                for (final String cue in <String>['after_training', 'with_meal'])
                  ChoiceChip(
                    key: Key('supplement_cue_$cue'),
                    label: Text(copy.cue(cue)),
                    selected: _cue == cue,
                    onSelected: (bool on) => setState(() => _cue = on ? cue : null),
                  ),
              ],
            ),
            const SizedBox(height: MayosSpacing.md),
            Text(copy.daysLabel, style: text.labelLarge),
            SegmentedButton<String>(
              key: const Key('supplement_days'),
              segments: <ButtonSegment<String>>[
                ButtonSegment<String>(value: 'every_day', label: Text(copy.everyDay)),
                ButtonSegment<String>(
                    value: 'training_days', label: Text(copy.trainingDays)),
              ],
              selected: <String>{_days},
              onSelectionChanged: (Set<String> value) =>
                  setState(() => _days = value.single),
            ),
            SwitchListTile(
              key: const Key('supplement_remind'),
              contentPadding: EdgeInsets.zero,
              title: Text(copy.remind),
              subtitle: Text(copy.remindDetail),
              value: _remind,
              onChanged: (bool value) => setState(() => _remind = value),
            ),
            SwitchListTile(
              key: const Key('supplement_count_food'),
              contentPadding: EdgeInsets.zero,
              title: Text(copy.countInFoodLog),
              subtitle: Text(copy.countInFoodLogDetail),
              value: _countFood,
              onChanged: (bool value) => setState(() => _countFood = value),
            ),
            if (_countFood)
              Wrap(
                spacing: MayosSpacing.sm,
                runSpacing: MayosSpacing.xs,
                children: <Widget>[
                  for (final (String key, String label) in <(String, String)>[
                    ('energy_kcal', copy.kcal),
                    ('protein_g', copy.protein),
                    ('carbohydrate_g', copy.carbs),
                    ('fat_g', copy.fat),
                  ])
                    SizedBox(
                      width: 140,
                      child: TextField(
                        key: Key('supplement_food_$key'),
                        controller: _food[key],
                        keyboardType:
                            const TextInputType.numberWithOptions(decimal: true),
                        inputFormatters: decimal,
                        decoration: InputDecoration(labelText: label),
                      ),
                    ),
                ],
              ),
            const SizedBox(height: MayosSpacing.sm),
            Text(copy.noDoses, style: text.bodySmall),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: MayosSpacing.xs),
                child: Text(_error!,
                    style: TextStyle(color: Theme.of(context).colorScheme.error)),
              ),
            const SizedBox(height: MayosSpacing.md),
            FilledButton(
              key: const Key('save_supplement'),
              onPressed: _saving ? null : () => _save(copy),
              child: Text(copy.save),
            ),
            if (widget.supplement != null)
              TextButton(
                key: const Key('remove_supplement'),
                onPressed: _saving ? null : () => _remove(copy),
                child: Text(copy.remove),
              ),
            TextButton(
              onPressed: _saving ? null : () => Navigator.of(context).pop(false),
              child: Text(copy.cancel),
            ),
          ],
        ),
      ),
    );
  }
}
