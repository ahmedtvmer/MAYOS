import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api_client.dart';
import '../../../core/connectivity_message.dart';
import '../../../core/display_language/controller.dart';
import '../../../core/display_language/copy_context.dart';
import '../../../core/display_language/shopping_list_copy.dart';
import '../../../core/shopping_list_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../providers.dart';

/// Opens the bottom sheet to set, confirm, or clear the Player's own food price (#1157).
///
/// Returns `true` when the Player saved or deleted a price so callers can reload.
Future<bool> showFoodPriceSheet(
  BuildContext context, {
  required String foodId,
  String? fallbackName,
}) async {
  final bool? changed = await showModalBottomSheet<bool>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (_) => FoodPriceSheet(
      foodId: foodId,
      fallbackName: fallbackName,
    ),
  );
  return changed ?? false;
}

class FoodPriceSheet extends ConsumerStatefulWidget {
  const FoodPriceSheet({
    required this.foodId,
    this.fallbackName,
    super.key,
  });

  final String foodId;
  final String? fallbackName;

  @override
  ConsumerState<FoodPriceSheet> createState() => _FoodPriceSheetState();
}

class _FoodPriceSheetState extends ConsumerState<FoodPriceSheet> {
  final TextEditingController _controller = TextEditingController();
  FoodPriceDetail? _detail;
  bool _loading = true;
  bool _saving = false;
  String? _loadError;
  String? _validationError;
  double? _parsedInput;

  @override
  void initState() {
    super.initState();
    _controller.addListener(_onTextChanged);
    _load();
  }

  @override
  void dispose() {
    _controller.removeListener(_onTextChanged);
    _controller.dispose();
    super.dispose();
  }

  void _onTextChanged() {
    final double? next = ShoppingListCopy.parsePriceInput(_controller.text);
    if (next != _parsedInput || _validationError != null) {
      setState(() {
        _parsedInput = next;
        _validationError = null;
      });
    }
  }

  bool _shouldPrefill(FoodPriceDetail detail, FoodPriceYourPrice yourPrice) {
    if (detail.isEgg) {
      return yourPrice.unit == 'unit';
    }
    return yourPrice.unit == 'kg' &&
        (yourPrice.basis == 'bought' ||
            !detail.hasFactor ||
            detail.boughtPerPlanGram == 1.0);
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _loadError = null;
    });
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final FoodPriceDetail detail = await api.foodPriceDetail(widget.foodId);
      if (!mounted) return;
      final FoodPriceYourPrice? yourPrice = detail.yourPrice;
      if (yourPrice != null &&
          !yourPrice.needsBasisCheck &&
          _shouldPrefill(detail, yourPrice)) {
        _controller.text = ShoppingListCopy.formatPriceForInput(yourPrice.priceEgp);
        _parsedInput = yourPrice.priceEgp;
      } else {
        _controller.clear();
        _parsedInput = null;
      }
      setState(() {
        _detail = detail;
        _loading = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _loadError =
            displayCopyOf(context).failureMessage(apiFailureMessage(error));
        _loading = false;
      });
    }
  }

  Future<void> _savePrice(double price, String unit, {required String basis}) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _validationError = null;
    });
    final ApiClient api = ref.read(apiClientProvider);
    try {
      await api.setFoodPrice(widget.foodId, price, unit, basis: basis);
      if (!mounted) return;
      Navigator.of(context).pop<bool>(true);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _validationError =
            displayCopyOf(context).failureMessage(apiFailureMessage(error));
        _saving = false;
      });
    }
  }

  Future<void> _submitField(ShoppingListCopy copy, FoodPriceDetail detail) async {
    final double? value = ShoppingListCopy.parsePriceInput(_controller.text);
    if (value == null) {
      setState(() => _validationError = copy.invalidPriceError);
      return;
    }
    if (detail.hasFactor) {
      final String unit = detail.isEgg ? 'unit' : 'kg';
      await _savePrice(value, unit, basis: 'bought');
    } else {
      await _savePrice(value, 'kg', basis: 'plan');
    }
  }

  Future<void> _answerBasisCheck(FoodPriceDetail detail, {required bool asBought}) async {
    final FoodPriceYourPrice? yourPrice = detail.yourPrice;
    final double? factor = detail.boughtPerPlanGram;
    if (yourPrice == null || factor == null || factor <= 0) return;
    final String unit = detail.isEgg ? 'unit' : 'kg';
    final double nextPrice = asBought
        ? yourPrice.priceEgp
        : double.parse((yourPrice.priceEgp / factor).toStringAsFixed(2));
    await _savePrice(nextPrice, unit, basis: 'bought');
  }

  Future<void> _deletePrice() async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _validationError = null;
    });
    final ApiClient api = ref.read(apiClientProvider);
    try {
      await api.deleteFoodPrice(widget.foodId);
      if (!mounted) return;
      Navigator.of(context).pop<bool>(true);
    } on ApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _validationError =
            displayCopyOf(context).failureMessage(apiFailureMessage(error));
        _saving = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final ShoppingListCopy copy = ShoppingListCopy(language);
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    final FoodPriceDetail? detail = _detail;
    final FoodPricePlayersPrice? players = detail?.playersPrice;
    final FoodPriceMayosPrice? mayos = detail?.mayosPrice;
    final String displayName = detail != null
        ? detail.displayBuyName(copy.isArabic)
        : (widget.fallbackName ?? widget.foodId);

    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: SafeArea(
        top: false,
        child: Padding(
          padding: EdgeInsets.only(
            left: MayosSpacing.lg,
            right: MayosSpacing.lg,
            top: MayosSpacing.md,
            bottom: MediaQuery.viewInsetsOf(context).bottom + MayosSpacing.lg,
          ),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                Row(
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        copy.priceSheetTitle(displayName),
                        style: text.titleLarge,
                        key: const Key('food_price_sheet_title'),
                      ),
                    ),
                    IconButton(
                      constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                      icon: const Icon(Icons.close),
                      tooltip: copy.cancel,
                      onPressed: _saving ? null : () => Navigator.of(context).pop<bool>(false),
                    ),
                  ],
                ),
                const SizedBox(height: MayosSpacing.sm),
                if (_loading)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: MayosSpacing.xl),
                    child: Center(child: CircularProgressIndicator()),
                  )
                else if (_loadError != null || detail == null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: MayosSpacing.md),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: <Widget>[
                        Text(_loadError ?? copy.priceLoadFailed, style: text.bodyMedium),
                        const SizedBox(height: MayosSpacing.sm),
                        OutlinedButton(
                          onPressed: _load,
                          style: OutlinedButton.styleFrom(
                            minimumSize: const Size(44, 44),
                          ),
                          child: Text(copy.retry),
                        ),
                      ],
                    ),
                  )
                else ...<Widget>[
                  if (detail.yourPrice?.needsBasisCheck == true && detail.hasFactor)
                    _buildBasisCheckCard(copy, c, text, detail, displayName)
                  else
                    _buildPriceEditor(copy, c, text, detail, displayName),
                  if (_validationError != null) ...<Widget>[
                    const SizedBox(height: MayosSpacing.xs),
                    Text(
                      _validationError!,
                      key: const Key('food_price_sheet_error'),
                      style: text.bodySmall?.copyWith(color: c.danger),
                    ),
                  ],
                  if (detail.yourPrice != null) ...<Widget>[
                    const SizedBox(height: MayosSpacing.sm),
                    TextButton(
                      key: const Key('food_price_sheet_delete'),
                      onPressed: _saving ? null : _deletePrice,
                      style: TextButton.styleFrom(
                        minimumSize: const Size(44, 44),
                      ),
                      child: Text(
                        detail.playersPrice != null
                            ? copy.usePlayersPrice
                            : copy.useMayosPrice,
                      ),
                    ),
                  ],
                  if (players != null || mayos != null) ...<Widget>[
                    const SizedBox(height: MayosSpacing.md),
                    const Divider(height: 1),
                    const SizedBox(height: MayosSpacing.md),
                    Text(
                      copy.otherPricesTitle,
                      style: text.titleSmall?.copyWith(color: c.textSecondary),
                    ),
                    const SizedBox(height: MayosSpacing.xs),
                    if (players != null)
                      _buildOtherPrice(
                        c,
                        text,
                        label: copy.playersPayLabel,
                        value: copy.playersPriceValue(players),
                        note: copy.playersPriceBasis(players.playersCount),
                        chip: copy.playersPriceChip,
                      ),
                    if (players != null && mayos != null)
                      const Divider(height: 1),
                    if (mayos != null)
                      _buildOtherPrice(
                        c,
                        text,
                        label: copy.mayosListLabel,
                        value: copy.mayosPriceValue(detail, mayos),
                        note: (mayos.checkedOn ?? '').isEmpty
                            ? null
                            : copy.checkedDate(mayos.checkedOn!),
                      ),
                    const Divider(height: 1),
                  ],
                  const SizedBox(height: MayosSpacing.md),
                  Text(
                    detail.sharesPlayersPrices
                        ? copy.sharedPriceFooter
                        : copy.egpOnlyFooter,
                    style: text.bodySmall?.copyWith(color: c.textMuted),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBasisCheckCard(
    ShoppingListCopy copy,
    MayosThemeExtension c,
    TextTheme text,
    FoodPriceDetail detail,
    String displayName,
  ) {
    final double oldPrice = detail.yourPrice!.priceEgp;
    final bool cooked = detail.isCookedCategory;
    return Container(
      key: const Key('food_price_basis_check_card'),
      padding: const EdgeInsets.all(MayosSpacing.md),
      decoration: BoxDecoration(
        color: c.accentSubtle,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: c.accent.withValues(alpha: 0.35)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Text(
            copy.basisCheckQuestion(oldPrice, displayName, cooked: cooked),
            style: text.bodyMedium?.copyWith(color: c.textPrimary),
          ),
          const SizedBox(height: MayosSpacing.md),
          Wrap(
            spacing: MayosSpacing.sm,
            runSpacing: MayosSpacing.sm,
            children: <Widget>[
              FilledButton(
                key: const Key('food_price_basis_bought'),
                onPressed: _saving
                    ? null
                    : () => _answerBasisCheck(detail, asBought: true),
                style: FilledButton.styleFrom(minimumSize: const Size(44, 44)),
                child: Text(copy.basisAsBought),
              ),
              OutlinedButton(
                key: const Key('food_price_basis_cooked'),
                onPressed: _saving
                    ? null
                    : () => _answerBasisCheck(detail, asBought: false),
                style: OutlinedButton.styleFrom(minimumSize: const Size(44, 44)),
                child: Text(copy.basisPlanLabel(cooked: cooked)),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildPriceEditor(
    ShoppingListCopy copy,
    MayosThemeExtension c,
    TextTheme text,
    FoodPriceDetail detail,
    String displayName,
  ) {
    final double? factor = detail.boughtPerPlanGram;
    final bool showPlanPreview =
        detail.hasFactor && factor != 1.0 && _parsedInput != null;
    final double? livePlanPrice = showPlanPreview
        ? (detail.isEgg
            ? _parsedInput! * factor! * 1000.0
            : _parsedInput! * factor!)
        : null;
    final FoodPriceYourPrice? yourPrice = detail.yourPrice;
    final bool showSavedPriceNote =
        yourPrice != null && !_shouldPrefill(detail, yourPrice);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Text(
          copy.priceQuestion(
            hasFactor: detail.hasFactor,
            isEgg: detail.isEgg,
            inBuyingData: detail.inBuyingData,
          ),
          style: text.titleSmall,
        ),
        if (showSavedPriceNote) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.savedPriceNote(yourPrice.priceEgp, yourPrice.unit),
            key: const Key('food_price_sheet_saved_note'),
            style: text.bodySmall?.copyWith(color: c.textSecondary),
          ),
        ],
        const SizedBox(height: MayosSpacing.sm),
        TextField(
          key: const Key('food_price_sheet_input'),
          controller: _controller,
          enabled: !_saving,
          autofocus: true,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          textInputAction: TextInputAction.done,
          onSubmitted: (_) => _submitField(copy, detail),
          decoration: InputDecoration(
            labelText: copy.priceFieldLabel(
              displayName,
              hasFactor: detail.hasFactor,
              isEgg: detail.isEgg,
              inBuyingData: detail.inBuyingData,
            ),
          ),
        ),
        if (livePlanPrice != null) ...<Widget>[
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.livePlanPricePreview(
              livePlanPrice,
              cooked: detail.isCookedCategory,
            ),
            key: const Key('food_price_sheet_plan_preview'),
            style: text.bodySmall?.copyWith(color: c.textSecondary),
          ),
        ],
        const SizedBox(height: MayosSpacing.md),
        FilledButton(
          key: const Key('food_price_sheet_save'),
          onPressed: _saving ? null : () => _submitField(copy, detail),
          style: FilledButton.styleFrom(minimumSize: const Size(44, 44)),
          child: Text(copy.savePrice),
        ),
      ],
    );
  }

  Widget _buildOtherPrice(
    MayosThemeExtension c,
    TextTheme text, {
    required String label,
    required String value,
    String? note,
    String? chip,
  }) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: MayosSpacing.sm),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(label, style: text.titleSmall),
                if (note != null)
                  Text(
                    note,
                    style: text.bodySmall?.copyWith(color: c.textSecondary),
                  ),
                if (chip != null) ...<Widget>[
                  const SizedBox(height: MayosSpacing.xs),
                  DecoratedBox(
                    decoration: BoxDecoration(
                      color: c.secondarySurface,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: MayosSpacing.sm,
                        vertical: 2,
                      ),
                      child: Text(chip, style: text.labelSmall),
                    ),
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(width: MayosSpacing.sm),
          Text(value, style: text.titleSmall),
        ],
      ),
    );
  }
}
