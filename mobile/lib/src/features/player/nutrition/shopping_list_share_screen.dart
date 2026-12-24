import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/display_language/controller.dart';
import '../../../core/display_language/shopping_list_copy.dart';
import '../../../core/shopping_list_models.dart';
import '../../../core/theme/mayos_spacing.dart';
import '../../../core/theme/mayos_theme.dart';
import '../../../core/ui/mayos_scaffold.dart';
import 'shopping_list_share_platform.dart';

/// Share screen for the unticked items on the Shopping list (#1157).
class ShoppingListShareScreen extends ConsumerStatefulWidget {
  const ShoppingListShareScreen({
    required this.data,
    this.onShare,
    super.key,
  });

  final ShoppingListData data;
  final Future<ShoppingListShareOutcome> Function(String text)? onShare;

  @override
  ConsumerState<ShoppingListShareScreen> createState() =>
      _ShoppingListShareScreenState();
}

class _ShoppingListShareScreenState
    extends ConsumerState<ShoppingListShareScreen> {
  bool _sharing = false;
  String? _statusMessage;

  Future<void> _share(ShoppingListCopy copy, String text) async {
    if (_sharing) return;
    // Start system/web share synchronously inside the button tap (no `await`
    // before it), as Safari requires for `navigator.share`.
    Future<ShoppingListShareOutcome> pending;
    try {
      pending = widget.onShare != null
          ? widget.onShare!(text)
          : shareShoppingListText(text);
    } catch (_) {
      pending = Future<ShoppingListShareOutcome>.value(
        ShoppingListShareOutcome.unavailable,
      );
    }
    setState(() {
      _sharing = true;
      _statusMessage = null;
    });

    ShoppingListShareOutcome outcome;
    try {
      outcome = await pending;
    } catch (_) {
      outcome = ShoppingListShareOutcome.unavailable;
    }

    if (outcome == ShoppingListShareOutcome.unavailable) {
      bool copied = false;
      try {
        await Clipboard.setData(ClipboardData(text: text));
        copied = true;
      } catch (_) {
        copied = false;
      }
      if (!mounted) return;
      setState(() {
        _sharing = false;
        if (copied) _statusMessage = copy.copied;
      });
      if (copied) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(copy.copied)),
        );
      }
      return;
    }

    // Dismissed or shared: do nothing (no copy, no message).
    if (!mounted) return;
    setState(() => _sharing = false);
  }

  @override
  Widget build(BuildContext context) {
    final String language = ref.watch(displayLanguageProvider);
    final ShoppingListCopy copy = ShoppingListCopy(language);
    final MayosThemeExtension c = MayosTheme.of(context);
    final TextTheme textTheme = Theme.of(context).textTheme;
    final bool allBought = widget.data.allTicked || widget.data.items.isEmpty;
    final String shareText = allBought ? '' : copy.buildShareText(widget.data);

    return Directionality(
      textDirection: copy.isArabic ? TextDirection.rtl : TextDirection.ltr,
      child: MayosScaffold(
        title: copy.shareTitle,
        showBack: true,
        body: ListView(
          padding: const EdgeInsets.all(MayosSpacing.md),
          children: <Widget>[
            Text(
              copy.shareSubtitle,
              style: textTheme.bodyMedium?.copyWith(color: c.textSecondary),
            ),
            const SizedBox(height: MayosSpacing.md),
            if (allBought)
              Container(
                key: const Key('shopping_list_share_all_bought'),
                padding: const EdgeInsets.all(MayosSpacing.lg),
                decoration: BoxDecoration(
                  color: c.surface,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: c.border),
                ),
                child: Text(
                  copy.everythingBought,
                  style: textTheme.titleMedium,
                  textAlign: TextAlign.center,
                ),
              )
            else ...<Widget>[
              Container(
                key: const Key('shopping_list_share_card'),
                padding: const EdgeInsets.all(MayosSpacing.md),
                decoration: BoxDecoration(
                  color: c.surface,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(color: c.border),
                ),
                child: SelectableText(
                  shareText,
                  key: const Key('shopping_list_share_text'),
                  style: textTheme.bodyMedium,
                ),
              ),
              const SizedBox(height: MayosSpacing.md),
              FilledButton.icon(
                key: const Key('shopping_list_share_button'),
                onPressed: _sharing ? null : () => _share(copy, shareText),
                style: FilledButton.styleFrom(minimumSize: const Size(44, 48)),
                icon: const Icon(Icons.share_outlined),
                label: Text(copy.shareButton),
              ),
              if (_statusMessage != null) ...<Widget>[
                const SizedBox(height: MayosSpacing.sm),
                Text(
                  _statusMessage!,
                  style: textTheme.bodySmall?.copyWith(color: c.textSecondary),
                  textAlign: TextAlign.center,
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }
}
