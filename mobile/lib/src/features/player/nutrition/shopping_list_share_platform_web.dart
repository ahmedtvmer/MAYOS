import 'dart:js_interop';

import 'package:web/web.dart' as web;

import 'shopping_list_share_platform.dart';

/// Invokes `navigator.share` synchronously inside the user tap gesture (Safari
/// requires no `await` before calling `navigator.share`).
Future<ShoppingListShareOutcome> shareShoppingListText(String text) {
  final JSPromise<JSAny?> pendingShare;
  try {
    pendingShare = web.window.navigator.share(web.ShareData(text: text));
  } catch (_) {
    return Future<ShoppingListShareOutcome>.value(
      ShoppingListShareOutcome.unavailable,
    );
  }
  return _awaitWebShare(pendingShare);
}

Future<ShoppingListShareOutcome> _awaitWebShare(
  JSPromise<JSAny?> pendingShare,
) async {
  try {
    await pendingShare.toDart;
    return ShoppingListShareOutcome.shared;
  } on web.DOMException catch (error) {
    if (error.name == 'AbortError') {
      return ShoppingListShareOutcome.dismissed;
    }
    return ShoppingListShareOutcome.unavailable;
  } catch (_) {
    return ShoppingListShareOutcome.unavailable;
  }
}
