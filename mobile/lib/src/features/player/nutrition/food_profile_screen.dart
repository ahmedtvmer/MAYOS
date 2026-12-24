import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/food_profile_copy.dart';
import '../../../core/display_language/nutrition_copy.dart';
import '../../../core/display_language/planned_meals_copy.dart';
import '../../../core/food_log_models.dart';
import '../../../core/food_profile_models.dart';
import '../../../core/food_swap_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/ui/mayos_button.dart';
import '../../../core/ui/mayos_scaffold.dart';
import '../../../providers.dart';
import 'food_price_sheet.dart';
import 'food_swap_sheet.dart';
import 'meal_part_tag.dart';

/// Opens the food profile; returns the saved swap scope when the Player
/// swapped the food, or null otherwise.
Future<FoodSwapScope?> openFoodProfile(
  BuildContext context, {
  required String foodId,
  double? plannedGrams,
  FoodSwapTarget? swapTarget,
}) async {
  return Navigator.of(context).push<FoodSwapScope>(
    MaterialPageRoute<FoodSwapScope>(
      builder: (_) => FoodProfileScreen(
        foodId: foodId,
        plannedGrams: plannedGrams,
        swapTarget: swapTarget,
      ),
    ),
  );
}

/// One food's profile, built like the exercise profile (#999): the whole name,
/// its parts and allergens, nutrition per 100 g and per planned portion, the
/// usual portions, the price with its source, and — from the Player's own
/// plan — the alternatives and "Swap this food".
class FoodProfileScreen extends ConsumerStatefulWidget {
  const FoodProfileScreen({
    required this.foodId,
    this.plannedGrams,
    this.swapTarget,
    super.key,
  });

  final String foodId;
  final double? plannedGrams;

  /// Set only when opened from the Player's own plan, where a swap is allowed.
  final FoodSwapTarget? swapTarget;

  @override
  ConsumerState<FoodProfileScreen> createState() => _FoodProfileScreenState();
}

class _FoodProfileScreenState extends ConsumerState<FoodProfileScreen> {
  FoodProfile? _profile;
  FoodSwapCandidates? _alternatives;
  String? _error;
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final FoodProfile profile = await api.foodProfile(widget.foodId);
      FoodSwapCandidates? alternatives;
      if (widget.swapTarget != null) {
        try {
          alternatives = await api.foodSwapCandidates(widget.swapTarget!, '');
        } on ApiException {
          alternatives = null; // The profile still shows without them.
        }
      }
      if (!mounted) return;
      setState(() {
        _profile = profile;
        _alternatives = alternatives;
      });
    } on ApiException catch (error) {
      if (mounted) {
        setState(() => _error =
            displayCopyOf(context).failureMessage(apiFailureMessage(error)));
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _setPrice(String name) async {
    final bool changed = await showFoodPriceSheet(
      context,
      foodId: widget.foodId,
      fallbackName: name,
    );
    if (changed && mounted) await _load();
  }

  Future<void> _swap() async {
    final FoodSwapScope? scope = await showModalBottomSheet<FoodSwapScope>(
      context: context,
      isScrollControlled: true,
      isDismissible: false,
      enableDrag: false,
      builder: (_) => FoodSwapSheet(target: widget.swapTarget!),
    );
    if (scope != null && mounted) Navigator.of(context).pop<FoodSwapScope>(scope);
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final FoodProfileCopy copy = FoodProfileCopy(language);
    final FoodProfile? profile = _profile;
    final Widget body;
    if (_loading && profile == null) {
      body = const Center(child: CircularProgressIndicator());
    } else if (profile == null) {
      body = Center(
        child: Padding(
          padding: const EdgeInsets.all(MayosSpacing.lg),
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            Text(_error ?? copy.loadFailed, textAlign: TextAlign.center),
            TextButton(onPressed: _load, child: Text(copy.retry)),
          ]),
        ),
      );
    } else {
      body = _ProfileBody(
        profile: profile,
        copy: copy,
        plannedGrams: widget.plannedGrams,
        alternatives: widget.swapTarget == null ? null : _alternatives,
        showAlternatives: widget.swapTarget != null,
        onSetPrice: () => _setPrice(profile.food.displayName(copy.isArabic)),
      );
    }
    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: MayosScaffold(
        title: copy.title,
        showBack: true,
        body: Column(children: <Widget>[
          Expanded(child: body),
          if (widget.swapTarget != null && profile != null)
            SafeArea(
              top: false,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(MayosSpacing.lg,
                    MayosSpacing.sm, MayosSpacing.lg, MayosSpacing.md),
                child: MayosButton(
                  key: const Key('food_profile_swap'),
                  label: copy.swapThisFood,
                  icon: Icons.swap_horiz,
                  onPressed: _swap,
                ),
              ),
            ),
        ]),
      ),
    );
  }
}

/// The name, its labels and the price stay on top; nutrition, the usual
/// portions and the alternatives are tabs under them (Thomas, 2026-12-07).
class _ProfileBody extends StatefulWidget {
  const _ProfileBody({
    required this.profile,
    required this.copy,
    required this.plannedGrams,
    required this.alternatives,
    required this.showAlternatives,
    required this.onSetPrice,
  });

  final FoodProfile profile;
  final FoodProfileCopy copy;
  final double? plannedGrams;
  final FoodSwapCandidates? alternatives;
  final bool showAlternatives;
  final VoidCallback onSetPrice;

  @override
  State<_ProfileBody> createState() => _ProfileBodyState();
}

enum _ProfileTab { nutrition, portions, alternatives }

class _ProfileBodyState extends State<_ProfileBody> {
  _ProfileTab _tab = _ProfileTab.nutrition;

  List<_ProfileTab> get _tabs => <_ProfileTab>[
        _ProfileTab.nutrition,
        if (widget.profile.portions.isNotEmpty) _ProfileTab.portions,
        if (widget.showAlternatives) _ProfileTab.alternatives,
      ];

  String _tabLabel(_ProfileTab tab) => switch (tab) {
        _ProfileTab.nutrition => widget.copy.nutritionTab,
        _ProfileTab.portions => widget.copy.portionsTab,
        _ProfileTab.alternatives => widget.copy.alternativesTab,
      };

  @override
  Widget build(BuildContext context) {
    final FoodProfile profile = widget.profile;
    final FoodProfileCopy copy = widget.copy;
    final TextTheme text = Theme.of(context).textTheme;
    final FoodLibraryItem food = profile.food;
    final String name = food.displayName(copy.isArabic);
    final String? otherName = copy.isArabic
        ? (food.arabicName != null ? food.name : null)
        : food.arabicName;
    final PlannedMealsCopy parts = PlannedMealsCopy(copy.languageCode);
    final List<_ProfileTab> tabs = _tabs;
    final _ProfileTab tab = tabs.contains(_tab) ? _tab : _ProfileTab.nutrition;
    return ListView(
      key: const Key('food_profile_body'),
      padding: const EdgeInsets.fromLTRB(
          MayosSpacing.lg, MayosSpacing.sm, MayosSpacing.lg, MayosSpacing.xxl),
      children: <Widget>[
        // Whole words only: the name wraps between words, never inside one.
        Text(name,
            key: const Key('food_profile_name'),
            style: text.headlineSmall),
        if (otherName != null && otherName != name)
          Text(otherName,
              key: const Key('food_profile_other_name'),
              style: text.titleMedium),
        const SizedBox(height: MayosSpacing.sm),
        Wrap(
          spacing: MayosSpacing.xs,
          runSpacing: MayosSpacing.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: <Widget>[
            for (final String part in profile.parts)
              if (parts.partLabel(part).isNotEmpty)
                MealPartTag(part: part, label: parts.partLabel(part)),
            for (final String allergen in profile.allergens)
              Chip(
                key: Key('food_profile_allergen_$allergen'),
                avatar: const Icon(Icons.warning_amber_rounded, size: 16),
                label: Text(copy.reason(allergen)),
                visualDensity: VisualDensity.compact,
              ),
          ],
        ),
        const SizedBox(height: MayosSpacing.md),
        _PriceView(price: profile.price, copy: copy, onSetPrice: widget.onSetPrice),
        const SizedBox(height: MayosSpacing.md),
        if (tabs.length > 1)
          SegmentedButton<_ProfileTab>(
            key: const Key('food_profile_tabs'),
            showSelectedIcon: false,
            segments: <ButtonSegment<_ProfileTab>>[
              for (final _ProfileTab item in tabs)
                ButtonSegment<_ProfileTab>(
                  value: item,
                  label: Text(
                    _tabLabel(item),
                    key: Key('food_profile_tab_${item.name}'),
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.fade,
                  ),
                ),
            ],
            selected: <_ProfileTab>{tab},
            onSelectionChanged: (Set<_ProfileTab> next) =>
                setState(() => _tab = next.single),
          )
        else
          Text(copy.nutrition, style: text.titleMedium),
        const SizedBox(height: MayosSpacing.sm),
        ...switch (tab) {
          _ProfileTab.nutrition => <Widget>[
              _NutritionTable(
                  food: food, copy: copy, plannedGrams: widget.plannedGrams),
            ],
          _ProfileTab.portions => <Widget>[
              for (final FoodPortion portion in profile.portions)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: Text(portion.label),
                  trailing: Text(copy.gramsValue(portion.grams)),
                ),
            ],
          _ProfileTab.alternatives => _alternativeTiles(context),
        },
      ],
    );
  }

  List<Widget> _alternativeTiles(BuildContext context) {
    final FoodProfileCopy copy = widget.copy;
    final List<FoodSwapCandidate> options = <FoodSwapCandidate>[
      for (final FoodSwapCandidate option
          in widget.alternatives?.staples ?? const <FoodSwapCandidate>[])
        if (option.allowed && option.food.id != widget.profile.food.id) option,
    ];
    if (options.isEmpty) return <Widget>[Text(copy.noAlternatives)];
    return <Widget>[
      Text(copy.alternatives, style: Theme.of(context).textTheme.titleSmall),
      for (final FoodSwapCandidate option in options.take(6))
        ListTile(
          key: Key('food_profile_alternative_${option.food.id}'),
          contentPadding: EdgeInsets.zero,
          title: Text(option.food.displayName(copy.isArabic)),
          subtitle: Text(<String>[
            copy.alternativeLine(
                option.grams!, option.calories!, option.protein!),
            if (option.price != null) _priceLine(option.price!, copy),
          ].join('\n')),
        ),
    ];
  }
}

String _priceLine(FoodPrice price, FoodProfileCopy copy) {
  final NutritionCopy nutrition = NutritionCopy(copy.languageCode);
  return '${copy.priceValue(price.priceEgp, price.unit)} · '
      '${_priceOrigin(price, nutrition)}';
}

String _priceOrigin(FoodPrice price, NutritionCopy nutrition) {
  final String origin = nutrition.priceOrigin(
    source: price.priceSource,
    label: price.label,
    playersCount: price.playersCount,
    checkedOn: price.checkedOn,
  );
  return price.stale && !price.isOwn
      ? '$origin (${nutrition.stalePriceNote})'
      : origin;
}

class _PriceView extends StatelessWidget {
  const _PriceView(
      {required this.price, required this.copy, required this.onSetPrice});

  final FoodPrice? price;
  final FoodProfileCopy copy;
  final VoidCallback onSetPrice;

  @override
  Widget build(BuildContext context) {
    final NutritionCopy nutrition = NutritionCopy(copy.languageCode);
    final FoodPrice? value = price;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        if (value == null)
          Text(copy.noPrice, key: const Key('food_profile_no_price'))
        else ...<Widget>[
          Text(copy.priceValue(value.priceEgp, value.unit),
              key: const Key('food_profile_price'),
              style: Theme.of(context).textTheme.titleMedium),
          if (value.basis == 'bought' &&
              value.displayBuyName(copy.isArabic) != null)
            Text(
              copy.priceAsBought(value.displayBuyName(copy.isArabic)!),
              key: const Key('food_profile_price_as_bought'),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          Text(
            _priceOrigin(value, nutrition),
            key: const Key('food_profile_price_label'),
          ),
          if (!value.isOwn &&
              !value.isPlayers &&
              (value.source ?? '').isNotEmpty)
            Text(copy.source(value.source!),
                key: const Key('food_profile_price_source'),
                style: Theme.of(context).textTheme.bodySmall),
        ],
        const SizedBox(height: MayosSpacing.xs),
        OutlinedButton.icon(
          key: const Key('food_profile_set_price'),
          onPressed: onSetPrice,
          icon: const Icon(Icons.sell_outlined, size: 18),
          label: Text(nutrition.setYourPrice),
        ),
      ],
    );
  }
}

class _NutritionTable extends StatelessWidget {
  const _NutritionTable(
      {required this.food, required this.copy, required this.plannedGrams});

  final FoodLibraryItem food;
  final FoodProfileCopy copy;
  final double? plannedGrams;

  @override
  Widget build(BuildContext context) {
    final FoodNutrients per100 = food.nutrients;
    final FoodNutrients? portion = plannedGrams == null
        ? null
        : food.nutrients.forGrams(plannedGrams!);
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextStyle? head = Theme.of(context).textTheme.labelLarge;
    TableRow row(String label, String a, String? b, {bool header = false}) =>
        TableRow(children: <Widget>[
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Text(label, maxLines: 1, softWrap: false,
                overflow: TextOverflow.fade, style: header ? head : null),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 6),
            child: Text(a, textAlign: TextAlign.end, style: header ? head : null),
          ),
          if (portion != null)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 6),
              child: Text(b ?? '', textAlign: TextAlign.end,
                  style: header ? head : null),
            ),
        ]);
    return Table(
      key: const Key('food_profile_nutrition'),
      border: TableBorder(horizontalInside: BorderSide(color: c.border)),
      columnWidths: <int, TableColumnWidth>{
        0: const FlexColumnWidth(1.2),
        1: const FlexColumnWidth(),
        if (portion != null) 2: const FlexColumnWidth(1.3),
      },
      children: <TableRow>[
        row('', copy.per100gHeading,
            portion == null ? null : copy.yourPortion(plannedGrams!),
            header: true),
        row(copy.kcal, copy.kcalValue(per100.kcal),
            portion == null ? null : copy.kcalValue(portion.kcal)),
        row(copy.protein, copy.gramsValue(per100.protein),
            portion == null ? null : copy.gramsValue(portion.protein)),
        row(copy.carbs, copy.gramsValue(per100.carbs),
            portion == null ? null : copy.gramsValue(portion.carbs)),
        row(copy.fat, copy.gramsValue(per100.fat),
            portion == null ? null : copy.gramsValue(portion.fat)),
      ],
    );
  }
}
