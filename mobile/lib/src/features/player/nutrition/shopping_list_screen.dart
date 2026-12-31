import 'dart:async';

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
import '../../../core/ui/mayos_scaffold.dart';
import '../../../providers.dart';
import 'food_price_sheet.dart';
import 'shopping_list_share_platform.dart';
import 'shopping_list_share_screen.dart';

/// Card on the Nutrition tab that opens the 7-day Shopping list (#1157).
class ShoppingListCard extends StatelessWidget {
  const ShoppingListCard({
    required this.data,
    required this.copy,
    required this.onTap,
    super.key,
  });

  final ShoppingListData data;
  final ShoppingListCopy copy;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    final int ticked = data.tickedCount;
    final int total = data.totalItemCount;
    final String subtitle = copy.cardSubtitle(data.days, data.totalEgp);
    final String? progress =
        ticked > 0 && total > 0 ? copy.boughtProgress(ticked, total) : null;

    return Card(
      margin: EdgeInsets.zero,
      child: InkWell(
        key: const Key('nutrition_shopping_list_card'),
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 44),
          child: Padding(
            padding: const EdgeInsets.all(MayosSpacing.md),
            child: Row(
              children: <Widget>[
                Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(
                    color: c.accentSubtle,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(
                    Icons.shopping_cart_outlined,
                    color: c.accent,
                  ),
                ),
                const SizedBox(width: MayosSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(copy.title, style: text.titleMedium),
                      const SizedBox(height: 2),
                      Text(
                        subtitle,
                        style: text.bodySmall?.copyWith(color: c.textSecondary),
                      ),
                    ],
                  ),
                ),
                if (progress != null) ...<Widget>[
                  const SizedBox(width: MayosSpacing.sm),
                  Flexible(
                    flex: 0,
                    child: Text(
                      progress,
                      key: const Key('shopping_list_card_progress'),
                      style: text.labelMedium?.copyWith(color: c.textSecondary),
                    ),
                  ),
                ],
                const SizedBox(width: MayosSpacing.xs),
                Icon(
                  Icons.chevron_right,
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

/// 7-day Shopping list screen pushed from the Nutrition tab (#1157).
class ShoppingListScreen extends ConsumerStatefulWidget {
  const ShoppingListScreen({
    this.onShare,
    this.onPendingTicksChanged,
    super.key,
  });

  final Future<ShoppingListShareOutcome> Function(String text)? onShare;
  final void Function(Future<void> pendingTicks)? onPendingTicksChanged;

  @override
  ConsumerState<ShoppingListScreen> createState() => _ShoppingListScreenState();
}

class _ShoppingListScreenState extends ConsumerState<ShoppingListScreen> {
  ShoppingListData? _data;
  bool _loading = true;
  bool _startingNew = false;
  String? _error;

  int _tickSeq = 0;
  final Map<String, int> _latestIntentSeq = <String, int>{};
  final Map<String, bool> _latestIntentValue = <String, bool>{};
  Future<void> _tickQueue = Future<void>.value();

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = _data == null;
      _error = null;
    });
    // Wait for any queued tick sends so a reload never shows stale ticks.
    await _tickQueue;
    if (!mounted) return;
    final int seqBeforeLoad = _tickSeq;
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final ShoppingListData fresh = await api.shoppingList();
      if (!mounted) return;
      setState(() {
        _data = _applyNewerIntents(fresh, seqBeforeLoad);
        _loading = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      final String message =
          displayCopyOf(context).failureMessage(apiFailureMessage(error));
      if (_data != null) {
        setState(() => _loading = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(message)),
        );
      } else {
        setState(() {
          _error = message;
          _loading = false;
        });
      }
    }
  }

  ShoppingListData _applyNewerIntents(ShoppingListData serverData, int answeredSeq) {
    final Map<String, bool> overrides = <String, bool>{};
    _latestIntentSeq.forEach((String key, int seq) {
      if (seq > answeredSeq && _latestIntentValue.containsKey(key)) {
        overrides[key] = _latestIntentValue[key]!;
      }
    });
    return serverData.withTickOverrides(overrides);
  }

  void _toggleTick(ShoppingListItem item) {
    final ShoppingListData? current = _data;
    if (current == null || current.state != 'ready') return;
    final bool previousTicked = item.ticked;
    final bool nextTicked = !previousTicked;
    final int seq = ++_tickSeq;
    _latestIntentSeq[item.key] = seq;
    _latestIntentValue[item.key] = nextTicked;
    setState(() {
      _data = current.withTickOverrides(<String, bool>{item.key: nextTicked});
    });
    final ApiClient api = ref.read(apiClientProvider);
    _tickQueue = _tickQueue.then(
      (_) => _sendTick(api, item.key, nextTicked, previousTicked, seq),
    );
    widget.onPendingTicksChanged?.call(_tickQueue);
  }

  Future<void> _sendTick(
    ApiClient api,
    String key,
    bool nextTicked,
    bool previousTicked,
    int seq,
  ) async {
    try {
      final ShoppingListData updated =
          await api.setShoppingListItemTick(key, nextTicked);
      if (!mounted) return;
      setState(() {
        _data = _applyNewerIntents(updated, seq);
      });
    } catch (error) {
      if (!mounted) return;
      final ShoppingListCopy copy =
          ShoppingListCopy(ref.read(displayLanguageProvider));
      final String message = error is ApiException
          ? displayCopyOf(context).failureMessage(apiFailureMessage(error))
          : copy.loadFailed;
      if (_latestIntentSeq[key] == seq) {
        _latestIntentValue[key] = previousTicked;
        setState(() {
          _data = _data?.withTickOverrides(<String, bool>{key: previousTicked});
        });
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(message)),
      );
    }
  }

  Future<void> _openPriceSheet(ShoppingListItem item, ShoppingListCopy copy) async {
    final String? foodId = item.primaryFoodId;
    if (foodId == null) return;
    final bool changed = await showFoodPriceSheet(
      context,
      foodId: foodId,
      fallbackName: item.displayName(copy.isArabic),
    );
    if (changed && mounted) {
      await _load();
    }
  }

  Future<void> _startNewList(ShoppingListCopy copy) async {
    final ShoppingListData? current = _data;
    if (current == null || _startingNew) return;
    if (current.tickedCount > 0) {
      final bool? confirmed = await showDialog<bool>(
        context: context,
        builder: (BuildContext dialogContext) => Directionality(
          textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
          child: AlertDialog(
            title: Text(copy.startNewConfirmTitle),
            content: Text(copy.startNewConfirmBody),
            actions: <Widget>[
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(false),
                child: Text(copy.cancel),
              ),
              FilledButton(
                key: const Key('shopping_list_confirm_start_new'),
                onPressed: () => Navigator.of(dialogContext).pop(true),
                child: Text(copy.startNewList),
              ),
            ],
          ),
        ),
      );
      if (confirmed != true || !mounted) return;
    }

    setState(() => _startingNew = true);
    final ApiClient api = ref.read(apiClientProvider);
    try {
      final ShoppingListData restarted = await api.startNewShoppingList();
      if (!mounted) return;
      _latestIntentSeq.clear();
      _latestIntentValue.clear();
      setState(() {
        _data = restarted;
        _startingNew = false;
      });
    } on ApiException catch (error) {
      if (!mounted) return;
      final String message =
          displayCopyOf(context).failureMessage(apiFailureMessage(error));
      setState(() => _startingNew = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(message)),
      );
    }
  }

  void _openShare() {
    final ShoppingListData? current = _data;
    if (current == null || current.state != 'ready') return;
    Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => ShoppingListShareScreen(
          data: current,
          onShare: widget.onShare,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final ShoppingListCopy copy = ShoppingListCopy(language);
    final ShoppingListData? data = _data;
    final bool isReady = data?.state == 'ready';

    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: MayosScaffold(
        title: copy.title,
        showBack: true,
        actions: <Widget>[
          if (isReady)
            IconButton(
              key: const Key('shopping_list_share_icon'),
              constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
              icon: const Icon(Icons.share_outlined),
              tooltip: copy.shareTitle,
              onPressed: _openShare,
            ),
        ],
        body: _buildBody(context, copy, data),
      ),
    );
  }

  Widget _buildBody(
    BuildContext context,
    ShoppingListCopy copy,
    ShoppingListData? data,
  ) {
    if (_loading && data == null) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null && data == null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(MayosSpacing.lg),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(_error!, textAlign: TextAlign.center),
              const SizedBox(height: MayosSpacing.md),
              OutlinedButton(
                onPressed: _load,
                style: OutlinedButton.styleFrom(minimumSize: const Size(44, 44)),
                child: Text(copy.retry),
              ),
            ],
          ),
        ),
      );
    }
    if (data == null || data.state != 'ready') {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(MayosSpacing.lg),
          child: Text(
            copy.stateMessage(data?.state ?? 'no_plan'),
            key: const Key('shopping_list_state_message'),
            textAlign: TextAlign.center,
            style: Theme.of(context).textTheme.bodyLarge,
          ),
        ),
      );
    }

    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme text = Theme.of(context).textTheme;
    final int ticked = data.tickedCount;
    final int total = data.totalItemCount;
    final double progress = total > 0 ? ticked / total : 0.0;
    final ShoppingListTodayChanges? changes = data.todayChanges;

    return RefreshIndicator(
      onRefresh: _load,
      child: ListView(
        padding: const EdgeInsets.all(MayosSpacing.md),
        children: <Widget>[
          if (data.startDate != null && data.endDate != null)
            Text(
              copy.formatDateRange(data.startDate!, data.endDate!),
              key: const Key('shopping_list_date_range'),
              style: text.titleSmall?.copyWith(color: c.textSecondary),
            ),
          const SizedBox(height: MayosSpacing.xs),
          if (data.totalEgp != null)
            Text.rich(
              TextSpan(
                children: <InlineSpan>[
                  TextSpan(
                    text: ShoppingListCopy.formatIntWithCommas(
                      data.totalEgp!.round(),
                    ),
                    style: text.displaySmall,
                  ),
                  TextSpan(
                    text: ' ${copy.egp}',
                    style: text.titleMedium?.copyWith(color: c.textSecondary),
                  ),
                ],
              ),
              key: const Key('shopping_list_total'),
            ),
          if (data.unpricedCount > 0) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              copy.withoutUnpricedNote(data.unpricedCount),
              key: const Key('shopping_list_unpriced_note'),
              style: text.bodySmall?.copyWith(color: c.textSecondary),
            ),
          ],
          if (data.missingDays > 0) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              copy.missingPastDaysNote(data.missingDays),
              key: const Key('shopping_list_missing_days_note'),
              style: text.bodySmall?.copyWith(color: c.textSecondary),
            ),
          ],
          if (data.earlierPlanDays > 0) ...<Widget>[
            const SizedBox(height: MayosSpacing.xs),
            Text(
              copy.earlierPlanNote(data.earlierPlanDays, data.earlierPlanEgp),
              key: const Key('shopping_list_earlier_plan_note'),
              style: text.bodySmall?.copyWith(color: c.textSecondary),
            ),
          ],
          const SizedBox(height: MayosSpacing.md),
          ClipRRect(
            borderRadius: BorderRadius.circular(6),
            child: LinearProgressIndicator(
              key: const Key('shopping_list_progress_bar'),
              value: progress,
              minHeight: 8,
              backgroundColor: c.secondarySurface,
              valueColor: AlwaysStoppedAnimation<Color>(c.success),
            ),
          ),
          const SizedBox(height: MayosSpacing.xs),
          Text(
            copy.boughtProgress(ticked, total),
            key: const Key('shopping_list_progress_label'),
            style: text.bodySmall?.copyWith(color: c.textSecondary),
          ),
          if (changes != null && changes.hasChanges) ...<Widget>[
            const SizedBox(height: MayosSpacing.md),
            Container(
              key: const Key('shopping_list_today_changes'),
              padding: const EdgeInsets.all(MayosSpacing.md),
              decoration: BoxDecoration(
                color: c.accentSubtle,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: c.accent.withValues(alpha: 0.35)),
              ),
              child: Text(
                copy.todayChangesNote(changes),
                style: text.bodySmall?.copyWith(color: c.textPrimary),
              ),
            ),
          ],
          const SizedBox(height: MayosSpacing.md),
          for (final ShoppingListCategoryGroup group in data.categories) ...<Widget>[
            _buildCategorySection(context, copy, c, text, copy.categoryName(group.category), group.items, isUnpricedGroup: false),
            const SizedBox(height: MayosSpacing.md),
          ],
          if (data.unpricedItems.isNotEmpty) ...<Widget>[
            _buildCategorySection(context, copy, c, text, copy.noPriceGroup, data.unpricedItems, isUnpricedGroup: true),
            const SizedBox(height: MayosSpacing.md),
          ],
          OutlinedButton(
            key: const Key('shopping_list_start_new'),
            onPressed: _startingNew ? null : () => _startNewList(copy),
            style: OutlinedButton.styleFrom(minimumSize: const Size(44, 48)),
            child: Text(copy.startNewList),
          ),
          const SizedBox(height: MayosSpacing.lg),
        ],
      ),
    );
  }

  Widget _buildCategorySection(
    BuildContext context,
    ShoppingListCopy copy,
    MayosThemeExtension c,
    TextTheme text,
    String heading,
    List<ShoppingListItem> items, {
    required bool isUnpricedGroup,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(bottom: MayosSpacing.xs),
          child: Text(
            heading,
            style: text.titleSmall?.copyWith(color: c.textSecondary),
          ),
        ),
        Card(
          margin: EdgeInsets.zero,
          child: Column(
            children: <Widget>[
              for (int i = 0; i < items.length; i++) ...<Widget>[
                _buildItemRow(
                  context,
                  copy,
                  c,
                  text,
                  items[i],
                  isUnpricedGroup: isUnpricedGroup,
                ),
                if (i < items.length - 1)
                  const Divider(height: 1, indent: 12, endIndent: 12),
              ],
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildItemRow(
    BuildContext context,
    ShoppingListCopy copy,
    MayosThemeExtension c,
    TextTheme text,
    ShoppingListItem item, {
    required bool isUnpricedGroup,
  }) {
    final String name = item.displayName(copy.isArabic);
    final String amountText = copy.formatItemAmount(item);
    final String costText =
        item.costEgp != null ? copy.formatEgp(item.costEgp!) : copy.noPriceShort;
    final String? subtitle = _rowSubtitle(copy, item);
    final bool ticked = item.ticked;
    final Color primaryColor = ticked ? c.textMuted : c.textPrimary;
    final Color secondaryColor = ticked ? c.textDisabled : c.textSecondary;
    final TextDecoration? decoration =
        ticked ? TextDecoration.lineThrough : null;

    final Widget priceTile = ConstrainedBox(
      constraints: const BoxConstraints(
        minWidth: 44,
        minHeight: 44,
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.xs,
          vertical: MayosSpacing.xs,
        ),
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          crossAxisAlignment: CrossAxisAlignment.end,
          children: <Widget>[
            Text(
              amountText,
              style: text.titleSmall?.copyWith(
                color: primaryColor,
                decoration: decoration,
              ),
            ),
            Text(
              costText,
              style: text.bodySmall?.copyWith(
                color: item.costEgp == null ? c.accent : secondaryColor,
                decoration: decoration,
              ),
            ),
          ],
        ),
      ),
    );

    return Opacity(
      opacity: ticked ? 0.65 : 1.0,
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: MayosSpacing.sm,
          vertical: MayosSpacing.xs,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Row(
              crossAxisAlignment: CrossAxisAlignment.center,
              children: <Widget>[
                Expanded(
                  child: Semantics(
                    checked: ticked,
                    label: '$name, $amountText',
                    onTap: () => _toggleTick(item),
                    excludeSemantics: true,
                    child: InkWell(
                      key: Key('shopping_item_toggle_${item.key}'),
                      borderRadius: BorderRadius.circular(8),
                      onTap: () => _toggleTick(item),
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(minHeight: 44),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.center,
                          children: <Widget>[
                            SizedBox(
                              width: 44,
                              height: 44,
                              child: Checkbox(
                                value: ticked,
                                onChanged: (_) => _toggleTick(item),
                              ),
                            ),
                            Expanded(
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical: MayosSpacing.xs,
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: <Widget>[
                                    Text(
                                      name,
                                      style: text.bodyMedium?.copyWith(
                                        color: primaryColor,
                                        decoration: decoration,
                                      ),
                                    ),
                                    if (subtitle != null)
                                      Text(
                                        subtitle,
                                        style: text.bodySmall?.copyWith(
                                          color: secondaryColor,
                                          decoration: decoration,
                                        ),
                                      ),
                                  ],
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: MayosSpacing.xs),
                if (item.primaryFoodId != null)
                  Semantics(
                    button: true,
                    label: copy.priceButtonLabel(name, costText),
                    onTap: () => _openPriceSheet(item, copy),
                    excludeSemantics: true,
                    child: InkWell(
                      key: Key('shopping_item_price_${item.key}'),
                      borderRadius: BorderRadius.circular(8),
                      onTap: () => _openPriceSheet(item, copy),
                      child: priceTile,
                    ),
                  )
                else
                  ExcludeSemantics(child: priceTile),
              ],
            ),
            if (item.needsBasisCheck && item.primaryFoodId != null)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Padding(
                  padding: const EdgeInsetsDirectional.only(start: 44),
                  child: TextButton(
                    key: Key('shopping_item_check_price_${item.key}'),
                    onPressed: () => _openPriceSheet(item, copy),
                    style: TextButton.styleFrom(
                      minimumSize: const Size(44, 44),
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                    ),
                    child: Text(copy.checkYourPrice),
                  ),
                ),
              ),
            if (isUnpricedGroup && item.primaryFoodId != null)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Padding(
                  padding: const EdgeInsetsDirectional.only(start: 44),
                  child: TextButton(
                    key: Key('shopping_item_set_price_${item.key}'),
                    onPressed: () => _openPriceSheet(item, copy),
                    style: TextButton.styleFrom(
                      minimumSize: const Size(44, 44),
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                    ),
                    child: Text(copy.setPriceForFood(name)),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  String? _rowSubtitle(ShoppingListCopy copy, ShoppingListItem item) {
    if (copy.showsLoaves(item)) {
      return copy.formatGrams(item.amount);
    }
    if (item.amountBasis == 'plan') {
      return item.key.startsWith('buy:') ? copy.weightAfterCooking : null;
    }
    if (item.amountBasis == 'bought') {
      final bool differs =
          item.unit == 'egg' || (item.amount - item.planGrams).abs() >= 1.0;
      if (differs) {
        final bool cooked =
            item.category == 'meat' || item.category == 'grains';
        return copy.inYourPlan(item.planGrams, cooked: cooked);
      }
    }
    return null;
  }
}
