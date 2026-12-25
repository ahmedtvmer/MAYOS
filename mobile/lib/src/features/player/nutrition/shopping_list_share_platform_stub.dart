import 'package:share_plus/share_plus.dart';

import 'shopping_list_share_platform.dart';

/// Invokes the native share sheet synchronously from the button tap.
Future<ShoppingListShareOutcome> shareShoppingListText(String text) {
  final Future<ShareResult> pending =
      SharePlus.instance.share(ShareParams(text: text));
  return pending.then(
    (ShareResult result) => switch (result.status) {
      ShareResultStatus.dismissed => ShoppingListShareOutcome.dismissed,
      ShareResultStatus.success => ShoppingListShareOutcome.shared,
      ShareResultStatus.unavailable => ShoppingListShareOutcome.unavailable,
    },
    onError: (Object _) => ShoppingListShareOutcome.unavailable,
  );
}
