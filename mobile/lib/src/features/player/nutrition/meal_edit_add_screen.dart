import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/meal_edit_copy.dart';
import '../../../core/food_log_models.dart';
import '../../../core/meal_edit_models.dart';
import '../../../core/planned_meals_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/ui/mayos_error_text.dart';
import '../../../providers.dart';

/// Finds a food the Player may eat and its grams (#1271). Pops with the food.
class MealEditAddScreen extends ConsumerStatefulWidget {
  const MealEditAddScreen({
    required this.meal,
    required this.alreadyIn,
    super.key,
  });

  final PlannedMeal meal;

  /// Foods the meal already has: their grams change on the meal itself.
  final Set<String> alreadyIn;

  @override
  ConsumerState<MealEditAddScreen> createState() => _MealEditAddScreenState();
}

class _MealEditAddScreenState extends ConsumerState<MealEditAddScreen> {
  final TextEditingController _query = TextEditingController();
  final TextEditingController _grams = TextEditingController(text: '100');
  Timer? _debounce;
  int _request = 0;
  List<MealEditOption>? _options;
  MealEditOption? _selected;
  String? _error;

  @override
  void initState() {
    super.initState();
    _search();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _query.dispose();
    _grams.dispose();
    super.dispose();
  }

  void _changed(String _) {
    _debounce?.cancel();
    _request++;
    setState(() {
      _options = null;
      _selected = null;
      _error = null;
    });
    _debounce = Timer(const Duration(milliseconds: 250), _search);
  }

  Future<void> _search() async {
    final int request = ++_request;
    try {
      final List<MealEditOption> found =
          await ref.read(apiClientProvider).mealEditFoods(_query.text.trim());
      if (!mounted || request != _request) return;
      setState(() => _options = found
          .where((MealEditOption option) =>
              !widget.alreadyIn.contains(option.food.id))
          .toList(growable: false));
    } on ApiException catch (error) {
      if (!mounted || request != _request) return;
      setState(() => _error =
          displayCopyOf(context).failureMessage(apiFailureMessage(error)));
    }
  }

  double? get _amount {
    final double? grams = MealEditCopy.parseGrams(_grams.text);
    return grams != null && grams >= 1 && grams <= 1000 ? grams : null;
  }

  void _add() {
    final FoodLibraryItem food = _selected!.food;
    Navigator.of(context).pop(MealEditFood(
      id: food.id,
      name: food.name,
      arabicName: food.arabicName,
      grams: _amount!,
      per100g: food.nutrients,
    ));
  }

  @override
  Widget build(BuildContext context) {
    final MealEditCopy copy = MealEditCopy(ref.watch(displayLanguageProvider));
    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: Scaffold(
        appBar: AppBar(title: Text(copy.addTo(widget.meal))),
        body: SafeArea(
          top: false,
          child: Column(
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.fromLTRB(MayosSpacing.md,
                    MayosSpacing.sm, MayosSpacing.md, MayosSpacing.xs),
                child: TextField(
                  key: const Key('meal_edit_search'),
                  controller: _query,
                  onChanged: _changed,
                  decoration: InputDecoration(
                    labelText: copy.searchFoods,
                    prefixIcon: const Icon(Icons.search),
                    border: const OutlineInputBorder(),
                  ),
                ),
              ),
              Expanded(child: _results(copy)),
              if (_selected != null) _footer(copy),
            ],
          ),
        ),
      ),
    );
  }

  Widget _results(MealEditCopy copy) {
    final TextTheme text = Theme.of(context).textTheme;
    if (_error != null) {
      return ListView(
        padding: const EdgeInsets.all(MayosSpacing.md),
        children: <Widget>[
          MayosErrorText(_error!),
          TextButton(
            onPressed: () {
              setState(() => _error = null);
              _search();
            },
            child: Text(copy.retry),
          ),
        ],
      );
    }
    final List<MealEditOption>? options = _options;
    if (options == null) {
      return const Center(child: CircularProgressIndicator());
    }
    return ListView(
      padding: const EdgeInsets.symmetric(horizontal: MayosSpacing.md),
      children: <Widget>[
        if (_query.text.trim().isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: MayosSpacing.xs),
            child: Text(copy.commonFoods, style: text.titleSmall),
          ),
        if (options.isEmpty) Text(copy.noFoods),
        for (final MealEditOption option in options) _option(option, copy),
        Padding(
          padding: const EdgeInsets.symmetric(vertical: MayosSpacing.sm),
          child: Text(copy.restrictedHidden, style: text.bodySmall),
        ),
      ],
    );
  }

  Widget _option(MealEditOption option, MealEditCopy copy) {
    final MayosThemeExtension colors = MayosTheme.of(context);
    final bool selected = option.food.id == _selected?.food.id;
    return Padding(
      padding: const EdgeInsets.only(bottom: MayosSpacing.xs),
      child: ListTile(
        key: Key('meal_edit_option_${option.food.id}'),
        selected: selected,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
          side: BorderSide(
            color: selected ? colors.accent : colors.border,
            width: selected ? 2 : 1,
          ),
        ),
        title: Text(
          copy.isArabic
              ? option.food.arabicName ?? option.food.name
              : option.food.name,
          style: TextStyle(color: colors.textPrimary),
        ),
        subtitle: Text(
          copy.kcalIn100(option.food.nutrients.kcal),
          style: TextStyle(color: colors.textSecondary),
        ),
        trailing: selected ? Icon(Icons.check, color: colors.accent) : null,
        onTap: () => setState(() => _selected = option),
      ),
    );
  }

  Widget _footer(MealEditCopy copy) {
    final double? grams = _amount;
    final double? cost = _selected!.costPer100g;
    final FoodNutrients? nutrients =
        grams == null ? null : _selected!.food.nutrients.forGrams(grams);
    return Container(
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        color: Theme.of(context).colorScheme.surface,
        border: Border(top: BorderSide(color: MayosTheme.of(context).border)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Text(copy.howMuch,
                    style: Theme.of(context).textTheme.titleSmall),
              ),
              SizedBox(
                width: 120,
                child: TextField(
                  key: const Key('meal_edit_add_grams'),
                  controller: _grams,
                  textAlign: TextAlign.center,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: InputDecoration(
                      isDense: true, suffixText: copy.gramsUnit),
                  onChanged: (_) => setState(() {}),
                ),
              ),
            ],
          ),
          const SizedBox(height: MayosSpacing.xs),
          Text(nutrients == null
              ? copy.wrongGrams
              : copy.optionLine(nutrients.kcal, nutrients.protein,
                  cost == null ? null : cost * grams! / 100)),
          const SizedBox(height: MayosSpacing.sm),
          FilledButton(
            key: const Key('meal_edit_add_confirm'),
            onPressed: grams == null ? null : _add,
            child: Text(copy.add(widget.meal)),
          ),
        ],
      ),
    );
  }
}
